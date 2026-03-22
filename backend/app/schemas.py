from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


StatusValue = Literal["success", "needs_review", "error"]
DocumentTypeValue = Literal[
    "lab_result",
    "academic_document",
    "medical_document",
    "support_document",
    "other",
    "unknown",
]


class ToolTraceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    reason: str
    success: bool


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: StatusValue
    document_type: DocumentTypeValue
    summary: str
    extracted_data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarifying_questions: list[str] = Field(default_factory=list)
    tool_trace: list[ToolTraceEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def enforce_contract(self) -> "AnalysisResponse":
        self.warnings = [warning.strip() for warning in self.warnings if warning and warning.strip()]
        self.clarifying_questions = [
            question.strip()
            for question in self.clarifying_questions
            if question and question.strip()
        ]

        if self.status == "success" and self.needs_clarification:
            self.status = "needs_review"

        if self.status == "needs_review":
            self.needs_clarification = True
            if len(self.clarifying_questions) < 2:
                fallback = [
                    "Que dato adicional falta para completar la clasificacion del documento?",
                    "Puede confirmar el contexto o la accion requerida para este soporte?",
                ]
                self.clarifying_questions = (self.clarifying_questions + fallback)[:2]
        else:
            self.needs_clarification = False
            self.clarifying_questions = []

        if self.status == "error":
            if not self.warnings:
                self.warnings = ["No fue posible procesar el archivo de forma segura."]
            if self.document_type not in {"unknown", "other"}:
                self.document_type = "unknown"
            self.needs_clarification = False
            self.clarifying_questions = []

        if not self.summary.strip():
            self.summary = "No se pudo generar un resumen confiable."

        return self
