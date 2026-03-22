from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from dateutil import parser as date_parser
from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas import ToolTraceEntry


class ClassifySupportDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str
    mime_type: str
    observed_text: str = Field(description="Relevant excerpt or notes observed in the document.")


class NormalizeSupportFieldsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str | None = None
    date_text: str | None = None
    priority_text: str | None = None
    requester_contact: str | None = None
    observed_text: str | None = None


class CheckSupportConsistencyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_subtype: str
    key_fields_json: str = Field(
        description="JSON string with the key support fields collected so far."
    )
    observed_text: str


def _responses_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()

    def ensure_required(node: Any) -> None:
        if not isinstance(node, dict):
            return

        if node.get("type") == "object":
            properties = node.get("properties", {})
            if isinstance(properties, dict):
                node["required"] = list(properties.keys())
            else:
                node.setdefault("required", [])
            node.setdefault("additionalProperties", False)

        for value in node.values():
            if isinstance(value, dict):
                ensure_required(value)
            elif isinstance(value, list):
                for item in value:
                    ensure_required(item)

    ensure_required(schema)
    return schema


TOOL_SPECS = [
    {
        "type": "function",
        "name": "classify_support_document",
        "description": (
            "Classify a support-related upload into a subtype and infer severity, "
            "category, and next action from textual clues."
        ),
        "parameters": _responses_schema(ClassifySupportDocumentInput),
        "strict": True,
    },
    {
        "type": "function",
        "name": "normalize_support_fields",
        "description": "Normalize dates, ticket IDs, contact fields, and priority labels.",
        "parameters": _responses_schema(NormalizeSupportFieldsInput),
        "strict": True,
    },
    {
        "type": "function",
        "name": "check_support_consistency",
        "description": (
            "Check if a support document has enough information and propose clarifying questions."
        ),
        "parameters": _responses_schema(CheckSupportConsistencyInput),
        "strict": True,
    },
]

TICKET_PATTERN = re.compile(r"\b(?:INC|REQ|CASE|TICKET)[-_ ]?\d{2,8}\b", re.IGNORECASE)
EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


def classify_support_document(arguments: ClassifySupportDocumentInput) -> dict[str, Any]:
    text = f"{arguments.file_name}\n{arguments.observed_text}".lower()
    subtype = "general_support_note"
    category = "general"

    if any(token in text for token in ["deposit", "payment", "receipt", "transfer", "comprobante"]):
        subtype = "proof_of_payment"
        category = "billing"
    elif any(token in text for token in ["form", "request", "solicitud", "department", "employee id"]):
        subtype = "support_form"
        category = "administrative"
    elif any(token in text for token in ["ticket", "incident", "inc-", "case #", "support case"]):
        subtype = "incident_ticket"
        category = "incident"
    elif any(token in text for token in ["vpn", "error", "cannot", "can't", "no funciona", "printer", "login", "access denied"]):
        subtype = "issue_screenshot"
        if any(token in text for token in ["vpn", "network", "internet"]):
            category = "network"
        elif any(token in text for token in ["login", "password", "access", "account"]):
            category = "account"
        else:
            category = "software"

    priority = "medium"
    if any(token in text for token in ["critical", "urgent", "blocked", "outage", "security"]):
        priority = "high"
    elif any(token in text for token in ["question", "consulta", "follow up", "when possible"]):
        priority = "low"

    confidence = 0.61
    if subtype != "general_support_note":
        confidence = 0.82
    if len(arguments.observed_text.strip()) > 250:
        confidence += 0.06
    confidence = min(confidence, 0.95)

    suggested_action = {
        "proof_of_payment": "Validate payment evidence and reconcile the reference before closing the request.",
        "support_form": "Route the form to the corresponding internal queue and verify missing fields.",
        "incident_ticket": "Log or update the incident and prioritize follow-up using the detected severity.",
        "issue_screenshot": "Ask for environment details and start troubleshooting based on the visible error.",
        "general_support_note": "Request a clearer description or classify manually.",
    }[subtype]

    return {
        "subtype": subtype,
        "category": category,
        "suggested_priority": priority,
        "confidence": confidence,
        "suggested_action": suggested_action,
    }


def normalize_support_fields(arguments: NormalizeSupportFieldsInput) -> dict[str, Any]:
    warnings: list[str] = []
    observed_text = arguments.observed_text or ""

    ticket_id = arguments.ticket_id
    if not ticket_id:
        match = TICKET_PATTERN.search(observed_text)
        if match:
            ticket_id = match.group(0)
    normalized_ticket_id = ticket_id.upper().replace(" ", "-") if ticket_id else None

    normalized_date = None
    if arguments.date_text:
        try:
            parsed = date_parser.parse(arguments.date_text, dayfirst=False, fuzzy=True)
            normalized_date = parsed.astimezone(UTC).date().isoformat() if parsed.tzinfo else parsed.date().isoformat()
        except (ValueError, OverflowError):
            warnings.append("No se pudo normalizar la fecha detectada.")

    priority_map = {
        "high": "high",
        "alta": "high",
        "critical": "high",
        "medium": "medium",
        "media": "medium",
        "normal": "medium",
        "low": "low",
        "baja": "low",
    }
    raw_priority = (arguments.priority_text or "").strip().lower()
    normalized_priority = priority_map.get(raw_priority)
    if raw_priority and not normalized_priority:
        normalized_priority = "high" if "urgent" in raw_priority else "medium"
        warnings.append("La prioridad se aproximo usando reglas simples.")

    requester_contact = arguments.requester_contact
    if not requester_contact:
        email_match = EMAIL_PATTERN.search(observed_text)
        if email_match:
            requester_contact = email_match.group(0)

    return {
        "normalized_ticket_id": normalized_ticket_id,
        "normalized_date": normalized_date,
        "normalized_priority": normalized_priority,
        "normalized_requester_contact": requester_contact,
        "warnings": warnings,
        "normalized_at": datetime.now(UTC).isoformat(),
    }


def _build_question(field_name: str) -> str:
    question_map = {
        "requester": "Quien reporta el problema o a nombre de quien se envia este soporte?",
        "issue": "Cual es el problema exacto que se debe resolver?",
        "date": "En que fecha u hora ocurrio el incidente o se genero este soporte?",
        "action_requested": "Que accion espera el usuario o el area de soporte?",
        "amount": "Cual es el monto relacionado con este comprobante o soporte?",
        "reference_id": "Cual es el numero de referencia, ticket o comprobante asociado?",
    }
    return question_map.get(field_name, f"Puede aclarar el campo faltante: {field_name}?")


def check_support_consistency(arguments: CheckSupportConsistencyInput) -> dict[str, Any]:
    subtype = arguments.document_subtype
    try:
        parsed_fields = json.loads(arguments.key_fields_json or "{}")
    except json.JSONDecodeError:
        parsed_fields = {}
    key_fields = parsed_fields if isinstance(parsed_fields, dict) else {}
    observed_text = arguments.observed_text.lower()

    inferred_fields = dict(key_fields)
    if "requester:" in observed_text or "reported by" in observed_text:
        inferred_fields.setdefault("requester", True)
    if "issue:" in observed_text or "error" in observed_text or "cannot" in observed_text:
        inferred_fields.setdefault("issue", True)
    if "date:" in observed_text or re.search(r"\b20\d{2}-\d{2}-\d{2}\b", observed_text):
        inferred_fields.setdefault("date", True)
    if "action requested:" in observed_text or "recommended" in observed_text:
        inferred_fields.setdefault("action_requested", True)
    if "priority:" in observed_text or any(token in observed_text for token in ["high", "medium", "low", "urgent"]):
        inferred_fields.setdefault("priority", True)
    if "ticket #" in observed_text or TICKET_PATTERN.search(observed_text):
        inferred_fields.setdefault("reference_id", True)

    required_by_subtype = {
        "proof_of_payment": ["requester", "amount", "date", "reference_id"],
        "support_form": ["requester", "issue", "action_requested"],
        "incident_ticket": ["requester", "issue", "date", "action_requested"],
        "issue_screenshot": ["requester", "issue", "date"],
        "general_support_note": ["requester", "issue"],
    }
    required_fields = required_by_subtype.get(subtype, ["requester", "issue"])
    missing_fields = [field for field in required_fields if not inferred_fields.get(field)]

    warnings: list[str] = []
    if "error" in observed_text and not inferred_fields.get("issue"):
        warnings.append("Se detecto una falla visible, pero no hay descripcion clara del problema.")
    if subtype in {"incident_ticket", "issue_screenshot"} and not inferred_fields.get("priority"):
        warnings.append("No se indico prioridad explicita; podria requerir clasificacion manual.")
    if len(observed_text.strip()) < 40:
        warnings.append("El contenido detectado es muy corto para una clasificacion totalmente confiable.")

    needs_clarification = len(missing_fields) >= 1
    questions = [_build_question(field_name) for field_name in missing_fields]
    if needs_clarification and len(questions) < 2:
        questions.append("Puede compartir una captura o contexto adicional para validar la accion recomendada?")

    return {
        "missing_fields": missing_fields,
        "warnings": warnings,
        "needs_clarification": needs_clarification,
        "recommended_questions": questions[:3],
        "readiness": "ready" if not missing_fields else "needs_review",
    }


def _safe_load_arguments(raw_arguments: str) -> dict[str, Any]:
    if not raw_arguments or not raw_arguments.strip():
        return {}

    try:
        parsed = json.loads(raw_arguments)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        cleaned = raw_arguments.replace("\r", " ").replace("\n", " ").strip()
        try:
            parsed = json.loads(cleaned)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}


def run_tool(
    name: str,
    raw_arguments: str,
    fallback_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], ToolTraceEntry]:
    parsed_args = _safe_load_arguments(raw_arguments)
    fallback_context = fallback_context or {}

    if name == "classify_support_document":
        merged_args = {
            "file_name": fallback_context.get("file_name", ""),
            "mime_type": fallback_context.get("mime_type", ""),
            "observed_text": fallback_context.get("observed_text", ""),
            **parsed_args,
        }
        result = classify_support_document(ClassifySupportDocumentInput.model_validate(merged_args))
        trace = ToolTraceEntry(
            tool=name,
            reason="Clasifica el soporte y estima severidad, categoria y accion sugerida.",
            success=True,
        )
        return result, trace

    if name == "normalize_support_fields":
        merged_args = {
            "ticket_id": None,
            "date_text": None,
            "priority_text": None,
            "requester_contact": None,
            "observed_text": fallback_context.get("observed_text", ""),
            **parsed_args,
        }
        result = normalize_support_fields(NormalizeSupportFieldsInput.model_validate(merged_args))
        trace = ToolTraceEntry(
            tool=name,
            reason="Normaliza fechas, ticket IDs, prioridad y contacto para evitar inconsistencias.",
            success=True,
        )
        return result, trace

    if name == "check_support_consistency":
        merged_args = {
            "document_subtype": fallback_context.get("document_subtype", "general_support_note"),
            "key_fields_json": fallback_context.get("key_fields_json", "{}"),
            "observed_text": fallback_context.get("observed_text", ""),
            **parsed_args,
        }
        result = check_support_consistency(CheckSupportConsistencyInput.model_validate(merged_args))
        trace = ToolTraceEntry(
            tool=name,
            reason="Evalua si faltan datos importantes y genera preguntas de aclaracion.",
            success=True,
        )
        return result, trace

    raise ValueError(f"Herramienta desconocida: {name}")
