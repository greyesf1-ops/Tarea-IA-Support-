# Support Intake AI

Proyecto para la opcion D: clasificador y extractor de documentos de soporte. El sistema recibe capturas, tickets, formularios o soportes simples, los analiza con IA y devuelve un JSON validado con resumen, datos extraidos, advertencias, preguntas de aclaracion y trazabilidad de tools.

## Arquitectura

- `backend/app/main.py`: API FastAPI y servidor de la UI.
- `backend/app/services/file_ingestion.py`: tool de ingesta que valida el archivo, extrae metadatos, texto local de PDF y vistas previas.
- `backend/app/services/agent_workflow.py`: workflow agentic con OpenAI Responses API.
- `backend/app/services/document_tools.py`: tools invocadas por el agente.
- `backend/app/schemas.py`: contrato de salida exacto con Pydantic.
- `backend/app/static/`: frontend web en HTML/CSS/JS servido por FastAPI.
- `frontend/README.md`: referencia a la capa frontend para la estructura esperada del repositorio.
- `samples/`: archivos para las 3 pruebas del video.

## Flujo del sistema

1. El usuario sube un archivo desde la UI.
2. El backend valida formato y tamano.
3. `extract_document_payload` obtiene metadatos, texto local y previews.
4. Un agente con LLM inspecciona el archivo y llama tools.
5. Tools del flujo:
   - `classify_support_document`
   - `normalize_support_fields`
   - `check_support_consistency`
6. El agente produce la respuesta final usando structured output validado por Pydantic.
7. La UI muestra resumen, datos extraidos, advertencias, preguntas y tool trace.

## Contrato de salida

La API devuelve exactamente estas llaves de primer nivel:

```json
{
  "status": "success",
  "document_type": "support_document",
  "summary": "string",
  "extracted_data": {},
  "warnings": [],
  "needs_clarification": false,
  "clarifying_questions": [],
  "tool_trace": [
    {
      "tool": "string",
      "reason": "string",
      "success": true
    }
  ]
}
```

## Como correrlo

1. Crear entorno virtual:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

2. Instalar dependencias:

```powershell
pip install -r requirements.txt
```

3. Configurar variables:

```powershell
Copy-Item .env.example .env
```

Luego edita `.env` y agrega tu `OPENAI_API_KEY`.

4. Levantar el sistema:

```powershell
uvicorn backend.app.main:app --reload
```

5. Abrir la UI:

```text
http://127.0.0.1:8000
```


## Pruebas

```powershell
pytest backend/tests -q
```

