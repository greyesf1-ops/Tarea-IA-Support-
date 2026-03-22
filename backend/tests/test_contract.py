from backend.app.schemas import AnalysisResponse, ToolTraceEntry


def test_success_contract_clears_questions_when_not_needed() -> None:
    result = AnalysisResponse(
        status="success",
        document_type="support_document",
        summary="Soporte claro.",
        extracted_data={"issue": "VPN caida"},
        warnings=[],
        needs_clarification=False,
        clarifying_questions=["Esto debe desaparecer"],
        tool_trace=[ToolTraceEntry(tool="a", reason="b", success=True)],
    )
    assert result.clarifying_questions == []


def test_needs_review_adds_minimum_questions() -> None:
    result = AnalysisResponse(
        status="needs_review",
        document_type="support_document",
        summary="Faltan datos.",
        extracted_data={},
        warnings=["Dato incompleto"],
        needs_clarification=True,
        clarifying_questions=["Quien reporta?"],
        tool_trace=[ToolTraceEntry(tool="a", reason="b", success=True)],
    )
    assert result.needs_clarification is True
    assert len(result.clarifying_questions) >= 2


def test_error_forces_unknown_document_type() -> None:
    result = AnalysisResponse(
        status="error",
        document_type="support_document",
        summary="No procesado.",
        extracted_data={},
        warnings=[],
        needs_clarification=True,
        clarifying_questions=["q1", "q2"],
        tool_trace=[ToolTraceEntry(tool="a", reason="b", success=True)],
    )
    assert result.document_type == "unknown"
    assert result.needs_clarification is False
    assert result.clarifying_questions == []
