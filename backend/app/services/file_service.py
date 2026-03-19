import shutil
from pathlib import Path
from app.config import settings


def save_upload(tmp_path: Path, job_id: str, original_name: str) -> Path:
    dest = settings.upload_path() / f"{job_id}_{original_name}"
    shutil.move(str(tmp_path), str(dest))
    return dest


def copy_example(example_name: str, job_id: str) -> Path:
    src = settings.examples_path() / example_name
    if not src.exists():
        raise FileNotFoundError(f"Example not found: {example_name}")
    dest = settings.upload_path() / f"{job_id}_{example_name}"
    shutil.copy2(str(src), str(dest))
    return dest


def move_to_processed(pdf_path: Path) -> Path:
    dest = settings.processed_path() / pdf_path.name
    shutil.move(str(pdf_path), str(dest))
    return dest
