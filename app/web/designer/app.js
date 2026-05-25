const state = {
  design: createDefaultDesign(),
  selectedId: "component-title",
  selectedSectionId: "section-cover",
  dragId: null,
};

function init() {
  renderPalette();
  bindEvents();
  render();
}

function bindEvents() {
  on("newDesign", "click", () => {
    state.design = createDefaultDesign(currentTemplateType());
    selectInitialNode();
    render(); setStatus("已新建");
  });
  on("addSection", "click", addSection);
  on("applyEdits", "click", applyEdits);
  on("deleteComponent", "click", deleteComponent);
  on("duplicateComponent", "click", duplicateComponent);
  on("exportDesign", "click", exportJson);
  on("exportPdf", "click", exportPdf);
  on("importDesign", "click", () => byId("fileInput").click());
  on("fileInput", "change", importJson);
  on("templateSelect", "change", (event) => {
    state.design = createDefaultDesign(event.target.value);
    selectInitialNode();
    render();
    setStatus("已切换模板");
  });
  on("sectionSelect", "change", (event) => { state.selectedSectionId = event.target.value; render(); });
}

function renderPalette() {
  const palette = byId("componentPalette");
  palette.innerHTML = "";
  COMPONENT_GROUPS.forEach((group) => {
    if (!groupVisible(group)) return;
    const title = document.createElement("div");
    title.className = "tool-group-title"; title.textContent = group.label;
    palette.appendChild(title);
    group.components.forEach(([type, label]) => {
      const button = document.createElement("button");
      button.type = "button"; button.dataset.componentType = type; button.textContent = label;
      button.addEventListener("click", () => addComponent(type));
      palette.appendChild(button);
    });
  });
}

function render() {
  normalizeDesign();
  renderTemplateSelect();
  renderPalette();
  renderSectionSelect();
  renderCanvas();
  renderInspector();
}

function renderTemplateSelect() {
  const select = byId("templateSelect");
  if (select.options.length === 0) {
    TEMPLATE_TYPES.forEach((template) => {
      const option = document.createElement("option");
      option.value = template.id; option.textContent = template.label;
      select.appendChild(option);
    });
  }
  select.value = currentTemplateType();
}

function normalizeDesign() {
  if (!Array.isArray(state.design.sections) || state.design.sections.length === 0) state.design.sections = [newSection("分区 1")];
  if (!state.design.template_type) state.design.template_type = "business_document";
  sections().forEach((section) => { if (!Array.isArray(section.components)) section.components = []; });
  state.selectedSectionId = sections().some((item) => item.id === state.selectedSectionId) ? state.selectedSectionId : sections()[0].id;
}

function renderSectionSelect() {
  const select = byId("sectionSelect");
  select.innerHTML = "";
  sections().forEach((section, index) => {
    const option = document.createElement("option");
    option.value = section.id; option.textContent = section.name || `分区 ${index + 1}`;
    select.appendChild(option);
  });
  select.value = state.selectedSectionId;
}

function renderCanvas() {
  const preview = byId("pagePreview");
  preview.innerHTML = "";
  sections().forEach((section) => {
    const node = document.createElement("section");
    node.className = `section-node${section.id === state.selectedSectionId ? " is-active" : ""}`;
    node.addEventListener("click", () => { state.selectedSectionId = section.id; render(); });
    node.addEventListener("dragover", (event) => event.preventDefault());
    node.addEventListener("drop", () => moveComponent(state.dragId, null, section.id));
    section.components.forEach((component) => node.appendChild(renderComponent(component)));
    preview.appendChild(node);
  });
}

function renderComponent(component) {
  const node = document.createElement("div");
  node.className = `component-node${component.id === state.selectedId ? " is-selected" : ""}`;
  node.draggable = true; node.dataset.id = component.id; node.style.cssText = styleToCss(component.style || {});
  node.innerHTML = componentHtml(component);
  node.addEventListener("click", (event) => { event.stopPropagation(); selectComponent(component.id); });
  node.addEventListener("dragstart", () => { state.dragId = component.id; node.classList.add("is-dragging"); });
  node.addEventListener("dragend", () => { state.dragId = null; node.classList.remove("is-dragging"); });
  node.addEventListener("dragover", (event) => event.preventDefault());
  node.addEventListener("drop", (event) => { event.stopPropagation(); moveComponent(state.dragId, component.id, null); });
  return node;
}

function renderInspector() {
  const component = getSelectedComponent();
  const disabled = !component;
  ["contentEditor", "styleEditor", "bindingEditor"].forEach((id) => { byId(id).disabled = disabled; });
  ["applyEdits", "duplicateComponent", "deleteComponent"].forEach((id) => { byId(id).disabled = disabled; });
  byId("contentEditor").value = component ? jsonText(component.content || {}) : "";
  byId("styleEditor").value = component ? jsonText(component.style || {}) : "";
  byId("bindingEditor").value = component ? jsonText(component.binding || {}) : "";
}

function addComponent(type) {
  const section = getSelectedSection();
  const component = componentTemplate(type);
  section.components.push(component);
  state.selectedId = component.id;
  render();
  setStatus("已添加组件");
}

function addSection() {
  const section = newSection(`分区 ${sections().length + 1}`);
  sections().push(section); state.selectedSectionId = section.id; state.selectedId = null;
  render(); setStatus("已新增分区");
}

function newSection(name) {
  return { id: `section-${Date.now()}-${Math.floor(Math.random() * 1000)}`, type: "flow", name, style: { padding: 16 }, components: [] };
}

function applyEdits() {
  const component = getSelectedComponent();
  if (!component) return;
  try {
    component.content = JSON.parse(byId("contentEditor").value || "{}");
    component.style = JSON.parse(byId("styleEditor").value || "{}");
    component.binding = JSON.parse(byId("bindingEditor").value || "{}");
    render(); setStatus("已应用");
  } catch {
    setStatus("JSON 格式错误");
  }
}

function duplicateComponent() {
  const found = locateComponent(state.selectedId);
  if (!found) return;
  const copy = JSON.parse(JSON.stringify(found.component));
  copy.id = `component-${Date.now()}`;
  found.components.splice(found.index + 1, 0, copy);
  state.selectedId = copy.id;
  render();
}

function deleteComponent() {
  const found = locateComponent(state.selectedId);
  if (!found) return;
  found.components.splice(found.index, 1);
  state.selectedId = found.components[0]?.id || null;
  render();
}

function moveComponent(dragId, targetId, sectionId) {
  if (!dragId || dragId === targetId) return;
  const source = locateComponent(dragId);
  const target = targetId ? locateComponent(targetId) : null;
  const targetSection = target?.section || sections().find((section) => section.id === sectionId);
  if (!source || !targetSection) return;
  const [item] = source.components.splice(source.index, 1);
  const index = target && target.section.id === targetSection.id ? target.index : targetSection.components.length;
  targetSection.components.splice(index, 0, item);
  state.selectedId = item.id; state.selectedSectionId = targetSection.id; render();
}

function exportJson() {
  download("docforge-design.json", jsonText(state.design), "application/json");
  setStatus("已导出 JSON");
}

async function importJson(event) {
  const file = event.target.files[0];
  if (!file) return;
  try {
    state.design = JSON.parse(await file.text());
    normalizeDesign();
    selectInitialNode();
    render(); setStatus("已导入 JSON");
  } catch {
    setStatus("导入失败");
  } finally {
    event.target.value = "";
  }
}

async function exportPdf() {
  setStatus("正在提交");
  try {
    const response = await fetch("/designer/jobs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ design: state.design, data: state.design.sample_data || {} }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(JSON.stringify(body.detail || body));
    setStatus(`任务已提交 ${body.id.slice(0, 8)}`);
    pollJob(body.id);
  } catch (error) {
    setStatus(error.message || "导出失败");
  }
}

async function pollJob(jobId) {
  for (let index = 0; index < 20; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    const response = await fetch(`/jobs/${jobId}`);
    if (!response.ok) continue;
    const job = await response.json();
    if (job.status === "succeeded") { setStatus("PDF 已生成"); window.location.href = `/jobs/${jobId}/download`; return; }
    if (job.status === "failed") { setStatus(job.error_message || "生成失败"); return; }
  }
  setStatus("任务仍在队列中");
}

function getSelectedSection() { return sections().find((section) => section.id === state.selectedSectionId) || sections()[0]; }
function getSelectedComponent() { return locateComponent(state.selectedId)?.component || null; }
function sections() { return state.design.sections; }
function on(id, event, handler) { byId(id).addEventListener(event, handler); }
function byId(id) { return document.getElementById(id); }

function currentTemplateType() {
  return state.design.template_type || "business_document";
}

function groupVisible(group) {
  return !group.templates || group.templates.includes(currentTemplateType());
}

function selectInitialNode() {
  state.selectedSectionId = sections()[0]?.id || null;
  state.selectedId = sections()[0]?.components[0]?.id || null;
}
function locateComponent(id) {
  if (!id) return null;
  for (const section of sections()) {
    const index = section.components.findIndex((component) => component.id === id);
    if (index >= 0) return { section, components: section.components, index, component: section.components[index] };
  }
  return null;
}

function selectComponent(id) {
  const found = locateComponent(id);
  state.selectedId = id; state.selectedSectionId = found?.section.id || state.selectedSectionId; render();
}

function download(filename, text, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = filename; link.click(); URL.revokeObjectURL(link.href);
}

function setStatus(text) { byId("statusText").textContent = text; }

init();
