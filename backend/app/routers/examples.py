import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from app.config import settings
from app.services import file_service
from app.routers.upload import register_job

router = APIRouter()


@router.get("/examples")
def list_examples():
    examples_dir = settings.examples_path()
    if not examples_dir.exists():
        return {"files": []}
    files = [f.name for f in sorted(examples_dir.iterdir()) if f.suffix.lower() == ".pdf"]
    return {"files": files}


@router.get("/examples/{filename}")
def view_example(filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    path = settings.examples_path() / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Example '{filename}' not found")
    return FileResponse(str(path), media_type="application/pdf", filename=filename)


@router.post("/select-example/{filename}")
def select_example(filename: str):
    # Basic path traversal guard
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    job_id = str(uuid.uuid4())[:8]
    try:
        pdf_path = file_service.copy_example(filename, job_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Example '{filename}' not found")

    register_job(job_id, pdf_path)
    return {"job_id": job_id, "filename": filename}
