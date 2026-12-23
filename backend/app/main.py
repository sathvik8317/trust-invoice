from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import config, db, schemas
from app.routes import router as api_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="TrustInvoice", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.FRONTEND_ORIGIN],
    allow_methods=["GET", "POST"],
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


@app.get("/health", response_model=schemas.HealthResponse)
def health():
    return {"status": "ok"}

