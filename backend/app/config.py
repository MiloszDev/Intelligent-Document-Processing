from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    upload_dir: str = "./uploads"
    processed_dir: str = "./processed"
    examples_dir: str = "./examples"
    max_pdf_size_mb: int = 20
    confidence_threshold: int = 70

    # OpenRouter
    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemma-3-27b-it:free"

    class Config:
        env_file = ".env"

    def upload_path(self) -> Path:
        return Path(self.upload_dir)

    def processed_path(self) -> Path:
        return Path(self.processed_dir)

    def examples_path(self) -> Path:
        return Path(self.examples_dir)

    def using_openrouter(self) -> bool:
        return bool(self.openrouter_api_key)


settings = Settings()
