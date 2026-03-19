import uuid
import tempfile
from pathlib import Path

from fastapi import APIRouter, UploadFile, File, HTTPException
from app.config import settings
from app.services import file_service

router = APIRouter()

# In-memory job store: job_id → {"path": Path, "fields": dict | None}
_jobs: dict[str, dict] = {}


def get_job_path(job_id: str) -> Path:
    entry = _jobs.get(job_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return entry["path"]


def register_job(job_id: str, path: Path):
    _jobs[job_id] = {"path": path, "fields": None}


def set_job_fields(job_id: str, fields: dict):
    if job_id in _jobs:
        _jobs[job_id]["fields"] = fields


def get_job_fields(job_id: str) -> dict | None:
    entry = _jobs.get(job_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return entry.get("fields")


@router.post("/upload")
async def upload_pdf(file: UploadFile = File(...)):
    # Validate file type
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    # Validate file size
    contents = await file.read()
    max_bytes = settings.max_pdf_size_mb * 1024 * 1024
    if len(contents) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {settings.max_pdf_size_mb} MB",
        )

    job_id = str(uuid.uuid4())[:8]

    # Write to temp file then move to uploads dir
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    pdf_path = file_service.save_upload(tmp_path, job_id, file.filename)
    register_job(job_id, pdf_path)

    return {"job_id": job_id, "filename": file.filename, "size_bytes": len(contents)}
