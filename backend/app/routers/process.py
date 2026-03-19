import json
import asyncio
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.routers.upload import get_job_path, set_job_fields, get_job_fields
from app.services import ocr_service, extraction_service, confidence_service, crm_service, file_service

router = APIRouter()


def _event(data: dict) -> str:
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    return f"data: {json.dumps(data)}\n\n"


async def _pipeline(job_id: str, pdf_path: Path):
    """Generator that yields SSE events for each pipeline step."""

    try:
        # Step 1: Received
        yield _event({"step": "received", "message": f"PDF received and queued for processing"})
        await asyncio.sleep(0.1)

        # Step 2: OCR
        yield _event({"step": "extracting", "message": "Running OCR on PDF pages..."})
        await asyncio.sleep(0.1)
        ocr_text = await asyncio.get_event_loop().run_in_executor(
            None, ocr_service.extract_text, pdf_path
        )
        if not ocr_text.strip():
            yield _event({"step": "error", "message": "Could not extract any text from the PDF. Is it a scanned image? Ensure Tesseract is installed."})
            return

        char_count = len(ocr_text)
        yield _event({"step": "ocr_done", "message": f"OCR complete — {char_count} characters extracted"})
        await asyncio.sleep(0.1)

        # Step 3: AI Field Extraction
        yield _event({"step": "parsing", "message": f"Sending text to {_get_provider()} for field extraction..."})
        await asyncio.sleep(0.1)
        fields = await asyncio.get_event_loop().run_in_executor(
            None, extraction_service.extract_fields, ocr_text
        )

        # Store fields for review endpoint
        set_job_fields(job_id, fields)

        fields_list = [
            {"name": k, "value": v.get("value")}
            for k, v in fields.items()
        ]
        yield _event({
            "step": "extracted",
            "message": "Fields extracted successfully",
            "fields": fields_list,
        })
        await asyncio.sleep(0.1)

        # Step 4: Evaluate missing fields
        evaluation = confidence_service.evaluate(fields)
        route = evaluation["route"]
        missing_fields = evaluation["missing_fields"]

        if route == "auto":
            yield _event({
                "step": "confidence",
                "message": "All fields found — routing to AUTO-PROCESS",
                "route": "auto",
                "missing_fields": [],
            })
        else:
            missing_str = ", ".join(missing_fields)
            yield _event({
                "step": "confidence",
                "message": f"Missing fields: {missing_str} — review required",
                "route": "review",
                "missing_fields": missing_fields,
            })
        await asyncio.sleep(0.1)

        # Step 5: CRM or flag
        if route == "auto":
            payload = crm_service.build_payload(job_id, fields)
            yield _event({
                "step": "crm_submit",
                "message": "Submitting structured data to CRM system...",
                "payload": payload,
            })
            await asyncio.sleep(0.3)
            yield _event({"step": "crm_done", "message": "CRM application created successfully (mock)"})
        else:
            yield _event({
                "step": "flagged",
                "message": "Application flagged for human review — not submitted to CRM",
                "job_id": job_id,
                "fields": fields_list,
                "missing_fields": missing_fields,
            })
        await asyncio.sleep(0.1)

        # Step 6: Move to processed
        try:
            file_service.move_to_processed(pdf_path)
            yield _event({"step": "moved", "message": "Original PDF archived to /processed folder"})
        except Exception as e:
            yield _event({"step": "moved", "message": f"Note: Could not move PDF — {e}"})
        await asyncio.sleep(0.1)

        # Step 7: Notify
        yield _event({"step": "notification", "message": "Credit team notified — new application ready for review"})
        await asyncio.sleep(0.1)

        # Done
        yield _event({"step": "complete", "message": "Processing complete"})

    except Exception as e:
        yield _event({"step": "error", "message": f"Processing error: {str(e)}"})


def _get_provider() -> str:
    from app.config import settings
    if settings.using_openrouter():
        return f"OpenRouter ({settings.openrouter_model})"
    return f"Ollama ({settings.ollama_model})"


@router.get("/process/{job_id}")
async def process_pdf(job_id: str):
    pdf_path = get_job_path(job_id)

    return StreamingResponse(
        _pipeline(job_id, pdf_path),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class ReviewRequest(BaseModel):
    action: str  # "approve" or "reject"
    fields: dict = {}  # reviewer-edited field values
    note: str = ""


@router.post("/review/{job_id}")
async def review_job(job_id: str, body: ReviewRequest):
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")

    stored_fields = get_job_fields(job_id)
    if stored_fields is None:
        raise HTTPException(status_code=404, detail="No extracted fields found for this job")

    if body.action == "reject":
        return {
            "status": "rejected",
            "job_id": job_id,
            "note": body.note,
            "message": "Application rejected by reviewer",
        }

    # Merge reviewer edits into stored fields
    merged = {k: {"value": v.get("value")} for k, v in stored_fields.items()}
    for field_name, corrected_value in body.fields.items():
        if field_name in merged:
            merged[field_name] = {"value": corrected_value if corrected_value != "" else None}

    payload = crm_service.build_payload(job_id, merged)
    return {
        "status": "approved",
        "job_id": job_id,
        "note": body.note,
        "message": "Application approved and submitted to CRM",
        "payload": payload,
    }
