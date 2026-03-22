from __future__ import annotations

import json
from typing import Iterable

from openai import OpenAI
from openai.types.responses.response_function_tool_call import ResponseFunctionToolCall
from pydantic import BaseModel, ConfigDict

from backend.app.config import Settings
from backend.app.schemas import AnalysisResponse, ToolTraceEntry
from backend.app.services.document_tools import TOOL_SPECS, run_tool
from backend.app.services.file_ingestion import IngestedDocument


WORKFLOW_INSTRUCTIONS = """
You are the orchestration agent of a support-document intake system.

Mission:
- Inspect the uploaded support-related document or screenshot.
- Use the available tools as part of your reasoning.
- Always call classify_support_document and check_support_consistency before the final answer.
- Call normalize_support_fields when you detect dates, priorities, ticket IDs, or contact details that may need normalization.
- Never invent facts. If a required field is missing or ambiguous, preserve that ambiguity.

Document policy:
- This application is for support documents, tickets, captures, simple forms, or operational proofs.
- The final document_type should usually be "support_document" for valid support materials.
- Use "unknown" if the file is unreadable or does not provide enough evidence.
- Use "other" only if the document is readable but clearly outside the supported categories.

Output policy:
- Do not provide the final JSON during the tool-calling phase.
- Keep your internal analysis concise and focused on grounded evidence.
""".strip()


FINAL_INSTRUCTIONS = """
Produce the final validated response using the draft schema provided.

Rules:
- status must be success, needs_review, or error.
- document_type must be one of: lab_result, academic_document, medical_document, support_document, other, unknown.
- If important details are missing or ambiguous, return status=needs_review and needs_clarification=true.
- If needs_clarification=true, include at least 2 clarifying questions.
- If needs_clarification=false, clarifying_questions must be [].
- Put support-specific findings inside extracted_data_json as a valid JSON object string.
- Keep summary short, clear, and usable in a real product UI.
- Do not hallucinate values. Use omission by simply leaving absent keys out of extracted_data_json.
""".strip()


class AnalysisDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    document_type: str
    summary: str
    extracted_data_json: str
    warnings: list[str]
    needs_clarification: bool
    clarifying_questions: list[str]


class SupportDocumentAgent:
    def __init__(self, settings: Settings) -> None:
        if not settings.openai_api_key:
            raise RuntimeError(
                "Falta OPENAI_API_KEY. Configure una clave valida para usar el workflow con LLM."
            )
        self.settings = settings
        self.client = OpenAI(api_key=settings.openai_api_key)

    def _build_initial_input(self, document: IngestedDocument) -> list[dict]:
        content: list[dict] = [
            {
                "type": "input_text",
                "text": (
                    "Analyze this uploaded file as a support intake document. "
                    "Use the local extraction summary and inspect the page previews if present.\n\n"
                    f"{document.build_text_brief()}"
                ),
            }
        ]
        for image_url in document.image_data_urls[:2]:
            content.append(
                {
                    "type": "input_image",
                    "image_url": image_url,
                    "detail": "auto",
                }
            )
        return [{"role": "user", "content": content}]

    def _execute_tool_calls(
        self,
        tool_calls: Iterable[ResponseFunctionToolCall],
        document: IngestedDocument,
    ) -> tuple[list[dict], list[ToolTraceEntry], set[str]]:
        output_items: list[dict] = []
        traces: list[ToolTraceEntry] = []
        tool_names: set[str] = set()
        tool_results: dict[str, dict] = {}

        for call in tool_calls:
            fallback_context = {
                "file_name": document.file_name,
                "mime_type": document.mime_type,
                "observed_text": document.extracted_text or document.build_text_brief(),
                "document_subtype": tool_results.get("classify_support_document", {}).get(
                    "subtype",
                    "general_support_note",
                ),
                "key_fields_json": json.dumps(
                    {
                        "requester": tool_results.get("normalize_support_fields", {}).get(
                            "normalized_requester_contact"
                        ),
                        "date": tool_results.get("normalize_support_fields", {}).get(
                            "normalized_date"
                        ),
                        "priority": tool_results.get("normalize_support_fields", {}).get(
                            "normalized_priority"
                        ),
                        "reference_id": tool_results.get("normalize_support_fields", {}).get(
                            "normalized_ticket_id"
                        ),
                    },
                    ensure_ascii=False,
                ),
            }

            result, trace = run_tool(call.name, call.arguments, fallback_context=fallback_context)
            output_items.append(
                {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(result, ensure_ascii=False),
                }
            )
            traces.append(trace)
            tool_names.add(call.name)
            tool_results[call.name] = result

        return output_items, traces, tool_names

    @staticmethod
    def _response_tool_calls(response) -> list[ResponseFunctionToolCall]:
        return [item for item in response.output if getattr(item, "type", None) == "function_call"]

    def analyze(
        self,
        document: IngestedDocument,
        initial_trace: ToolTraceEntry,
    ) -> AnalysisResponse:
        traces = [initial_trace]
        used_tools: set[str] = set()

        response = self.client.responses.create(
            model=self.settings.openai_model,
            instructions=WORKFLOW_INSTRUCTIONS,
            input=self._build_initial_input(document),
            tools=TOOL_SPECS,
            tool_choice="required",
            parallel_tool_calls=False,
            max_output_tokens=1200,
        )

        for _ in range(6):
            tool_calls = self._response_tool_calls(response)
            if not tool_calls:
                missing = {"classify_support_document", "check_support_consistency"} - used_tools
                if missing:
                    response = self.client.responses.create(
                        model=self.settings.openai_model,
                        instructions=WORKFLOW_INSTRUCTIONS,
                        previous_response_id=response.id,
                        input=[
                            {
                                "role": "developer",
                                "content": [
                                    {
                                        "type": "input_text",
                                        "text": "You must call the missing tools before finishing: "
                                        + ", ".join(sorted(missing)),
                                    }
                                ],
                            }
                        ],
                        tools=TOOL_SPECS,
                        tool_choice="required",
                        parallel_tool_calls=False,
                        max_output_tokens=500,
                    )
                    continue
                break

            outputs, new_traces, new_tool_names = self._execute_tool_calls(tool_calls, document)
            traces.extend(new_traces)
            used_tools.update(new_tool_names)
            response = self.client.responses.create(
                model=self.settings.openai_model,
                instructions=WORKFLOW_INSTRUCTIONS,
                previous_response_id=response.id,
                input=outputs,
                tools=TOOL_SPECS,
                tool_choice="auto",
                parallel_tool_calls=False,
                max_output_tokens=900,
            )

        parsed = self.client.responses.parse(
            model=self.settings.openai_model,
            instructions=FINAL_INSTRUCTIONS,
            previous_response_id=response.id,
            input=[
                {
                    "role": "developer",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "Return the final application response now.",
                        }
                    ],
                }
            ],
            text_format=AnalysisDraft,
        )

        draft = parsed.output_parsed
        try:
            extracted_data = json.loads(draft.extracted_data_json or "{}")
        except json.JSONDecodeError:
            extracted_data = {}

        if not isinstance(extracted_data, dict):
            extracted_data = {}

        return AnalysisResponse.model_validate(
            {
                "status": draft.status,
                "document_type": draft.document_type,
                "summary": draft.summary,
                "extracted_data": extracted_data,
                "warnings": draft.warnings,
                "needs_clarification": draft.needs_clarification,
                "clarifying_questions": draft.clarifying_questions,
                "tool_trace": [trace.model_dump() for trace in traces],
            }
        )
