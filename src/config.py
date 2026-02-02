import os
from dataclasses import dataclass

from dotenv import load_dotenv


load_dotenv()


@dataclass
class Settings:
    api_key: str = os.getenv("GOOGLE_API_KEY", "")
    model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    ingest_dir: str = os.getenv("INGEST_DIR", "ingest")
    default_collection: str = os.getenv("DEFAULT_COLLECTION", "general-knowledge")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))

    def validate(self) -> None:
        if not self.api_key:
            raise ValueError("GOOGLE_API_KEY is required")
        os.makedirs(self.ingest_dir, exist_ok=True)


settings = Settings()
