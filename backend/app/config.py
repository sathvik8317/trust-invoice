import os
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

# Secrets. Never log these -- see CLAUDE.md Sec 7.
DWS_PROCESSOR_API_KEY: str = os.environ.get("DWS_PROCESSOR_API_KEY", "")
DWS_EXTRACTION_API_KEY: str = os.environ.get("DWS_EXTRACTION_API_KEY", "")

DATABASE_URL: str = os.environ.get("DATABASE_URL", "sqlite:///./trustinvoice.db")
FRONTEND_ORIGIN: str = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")

# Trust Decision Engine tuning constant -- see CLAUDE.md Sec 9.
# A tunable heuristic cut, not a probability.
CONFIDENCE_THRESHOLD: float = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.85"))

# Rounding tolerance for Decimal money comparisons -- see CLAUDE.md Sec 9.
MONEY_TOLERANCE: Decimal = Decimal(os.environ.get("MONEY_TOLERANCE", "0.01"))

# Uploaded PDFs live here, named <job_id>.pdf -- never the original filename.
# See CLAUDE.md Sec 7.
STORAGE_DIR: Path = BACKEND_DIR / "storage"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_SIZE_BYTES: int = int(os.environ.get("MAX_UPLOAD_SIZE_MB", "20")) * 1024 * 1024

# The top-level extraction schema field count -- see CLAUDE.md Sec 12
# ("Field-count denominator is 13"), TRD Sec 5.1.2.
TOTAL_SCHEMA_FIELDS: int = 13

# Not TRD-specified; a practical default for a single multimodal extraction
# call (TRD Sec 5.1 notes ~24 credits/doc, no timing guarantee given).
EXTRACTION_TIMEOUT_SECONDS: float = float(os.environ.get("EXTRACTION_TIMEOUT_SECONDS", "120"))

# /sign is synchronous (CLAUDE.md Sec 5) -- a single request/response, no
# job polling, so a shorter timeout than extraction is reasonable.
SIGN_TIMEOUT_SECONDS: float = float(os.environ.get("SIGN_TIMEOUT_SECONDS", "60"))
