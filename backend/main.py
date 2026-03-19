from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.routers import upload, process, examples

# Ensure required directories exist
for d in [settings.upload_path(), settings.processed_path(), settings.examples_path()]:
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Finserve IDP", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
app.include_router(upload.router)
app.include_router(process.router)
app.include_router(examples.router)

# Serve the frontend index.html from the project root
FRONTEND = Path(__file__).parent.parent / "index.html"


@app.get("/")
def serve_frontend():
    if FRONTEND.exists():
        return FileResponse(str(FRONTEND))
    return {"message": "Finserve IDP API running. Place index.html in project root."}
