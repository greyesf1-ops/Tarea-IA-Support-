from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.config import get_settings
from backend.app.schemas import AnalysisResponse, ToolTraceEntry
from backend.app.services.agent_workflow import SupportDocumentAgent
from backend.app.services.file_ingestion import InvalidUploadError, ingest_upload


settings = get_settings()
app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
async def root() -> FileResponse:
    return FileResponse(static_dir / "index.html")


@app.get("/api/health")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


def build_error_response(message: str, warning: str | None = None) -> AnalysisResponse:
    return AnalysisResponse(
        status="error",
        document_type="unknown",
        summary=message,
        extracted_data={},
        warnings=[warning or message],
        needs_clarification=False,
        clarifying_questions=[],
        tool_trace=[
            ToolTraceEntry(
                tool="error_handler",
                reason="Convierte errores controlados en una respuesta estructurada para la UI.",
                success=True,
            )
        ],
    )


@app.post("/api/analyze", response_model=AnalysisResponse)
async def analyze_document(file: UploadFile = File(...)) -> AnalysisResponse:
    try:
        ingested, trace = await ingest_upload(file, max_file_mb=settings.max_file_mb)
        agent = SupportDocumentAgent(settings)
        return agent.analyze(ingested, trace)
    except InvalidUploadError as exc:
        return build_error_response(
            message="El archivo no se pudo procesar porque no cumple las reglas de entrada.",
            warning=str(exc),
        )
    except RuntimeError as exc:
        return build_error_response(
            message="La configuracion del backend no permite ejecutar el analisis con IA.",
            warning=str(exc),
        )
    except Exception as exc:
        return build_error_response(
            message="Ocurrio un error controlado durante el procesamiento del documento.",
            warning=str(exc),
        )
