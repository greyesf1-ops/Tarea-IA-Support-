const form = document.getElementById("upload-form");
const fileInput = document.getElementById("file-input");
const submitButton = document.getElementById("submit-button");
const timeline = document.getElementById("timeline");
const statusPill = document.getElementById("status-pill");
const resultGrid = document.getElementById("result-grid");

const summaryText = document.getElementById("summary-text");
const statusTag = document.getElementById("status-tag");
const typeTag = document.getElementById("type-tag");
const extractedData = document.getElementById("extracted-data");
const warningsList = document.getElementById("warnings-list");
const questionsList = document.getElementById("questions-list");
const traceList = document.getElementById("trace-list");
const rawJson = document.getElementById("raw-json");

function addTimelineStep(text) {
  const item = document.createElement("li");
  item.textContent = text;
  timeline.appendChild(item);
}

function resetTimeline() {
  timeline.innerHTML = "";
}

function setStatus(label, className = "neutral") {
  statusPill.textContent = label;
  statusPill.className = `pill ${className}`;
}

function renderList(container, values, fallback) {
  container.innerHTML = "";
  if (!values || values.length === 0) {
    const item = document.createElement("li");
    item.textContent = fallback;
    container.appendChild(item);
    return;
  }
  values.forEach((value) => {
    const item = document.createElement("li");
    item.textContent = value;
    container.appendChild(item);
  });
}

function renderTrace(trace) {
  traceList.innerHTML = "";
  trace.forEach((entry) => {
    const block = document.createElement("div");
    block.className = "trace-item";
    block.innerHTML = `
      <strong>${entry.tool}</strong>
      <span>${entry.reason}</span>
      <div class="meta-row" style="margin-top:10px;">
        <span class="pill ${entry.success ? "status-success" : "status-error"}">${entry.success ? "success" : "failed"}</span>
      </div>
    `;
    traceList.appendChild(block);
  });
}

function renderResult(result) {
  resultGrid.classList.remove("hidden");
  summaryText.textContent = result.summary;
  statusTag.textContent = result.status;
  typeTag.textContent = result.document_type;

  statusTag.className = "pill";
  if (result.status === "success") {
    statusTag.classList.add("status-success");
  } else if (result.status === "needs_review") {
    statusTag.classList.add("status-review");
  } else {
    statusTag.classList.add("status-error");
  }

  extractedData.textContent = JSON.stringify(result.extracted_data, null, 2);
  rawJson.textContent = JSON.stringify(result, null, 2);
  renderList(warningsList, result.warnings, "Sin advertencias.");
  renderList(
    questionsList,
    result.clarifying_questions,
    "No se requieren preguntas de aclaracion."
  );
  renderTrace(result.tool_trace || []);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = fileInput.files[0];
  if (!file) {
    setStatus("Selecciona un archivo", "status-error");
    return;
  }

  resetTimeline();
  addTimelineStep(`Archivo seleccionado: ${file.name}`);
  addTimelineStep("Subiendo archivo al backend...");
  setStatus("Procesando", "status-review");
  submitButton.disabled = true;
  resultGrid.classList.add("hidden");

  const formData = new FormData();
  formData.append("file", file);

  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      body: formData,
    });
    addTimelineStep("Backend recibido. Ejecutando flujo agentic...");
    const result = await response.json();
    addTimelineStep("Resultado estructurado recibido y validado.");
    renderResult(result);

    if (result.status === "success") {
      setStatus("Success", "status-success");
    } else if (result.status === "needs_review") {
      setStatus("Needs review", "status-review");
    } else {
      setStatus("Error controlado", "status-error");
    }
  } catch (error) {
    addTimelineStep("La solicitud fallo antes de completar el analisis.");
    setStatus("Error de red", "status-error");
    renderResult({
      status: "error",
      document_type: "unknown",
      summary: "No se pudo conectar con el backend.",
      extracted_data: {},
      warnings: [String(error)],
      needs_clarification: false,
      clarifying_questions: [],
      tool_trace: [],
    });
  } finally {
    submitButton.disabled = false;
  }
});
