from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app import config, db, schemas
from app.routes import router as api_router

ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLE_PDF = ROOT / "samples" / "sample_invoice_clean.pdf"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="TrustInvoice", lifespan=lifespan)

# CORS: the browser origins allowed to call this API. config.FRONTEND_ORIGIN
# is env-configurable (defaults to the local Vite dev server); the Vercel
# production URL is pinned so the live demo works without a dashboard change.
# Set FRONTEND_ORIGIN on the host to add/override a different frontend URL.
ALLOWED_ORIGINS = list(
    dict.fromkeys([config.FRONTEND_ORIGIN, "https://trust-invoice-six.vercel.app"])
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")


# Every other error response on this API is {"detail": "<string>"} via
# HTTPException. FastAPI's default handler for a malformed request body
# instead returns {"detail": [<pydantic error objects>]} -- a different
# shape the frontend's `err.response?.data?.detail` display code can't
# render as text. Normalized here so every error response has one shape.
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "The request was malformed or missing required fields."})


@app.get("/")
def root():
    """Landing response so the deployed root URL isn't a bare 404. This
    service is API-only; the reviewer UI is a separate frontend deployment
    (see DEPLOYMENT.md)."""
    return {"service": "TrustInvoice API", "status": "ok", "docs": "/docs", "health": "/health"}


@app.get("/health", response_model=schemas.HealthResponse)
def health():
    return {"status": "ok"}


# Phase 0 spike only: serves the one sample PDF so the Viewer flow can be
# proven end to end. Replaced in Phase 3 by GET /api/jobs/{id}/file.
@app.get("/api/spike/sample-invoice")
def spike_sample_invoice():
    return FileResponse(SAMPLE_PDF, media_type="application/pdf")
