function componentHtml(component) {
  const content = component.content || {};
  if (component.type === "heading") {
    const level = Math.min(Math.max(Number(component.style?.level || 2), 1), 3);
    return `<h${level}>${escapeHtml(content.text || "标题")}</h${level}>`;
  }
  if (component.type === "image") {
    const src = safeImageSrc(content.src);
    return src ? `<img src="${src}" alt="${escapeHtml(content.alt || "")}">` : "<p>图片</p>";
  }
  if (component.type === "table" || component.type === "quote_table") return tableHtml(content);
  if (component.type === "list") return `<ul>${asArray(content.items).map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
  if (component.type === "skill_tags") return `<div class="tag-list">${asArray(content.tags).map((item) => `<span>${escapeHtml(item)}</span>`).join("")}</div>`;
  if (component.type === "timeline") return asArray(content.items).map((item) => `<div class="timeline-item"><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.summary)}</p></div>`).join("");
  if (component.type === "work_experience") return domainListHtml(content, "work-experience");
  if (component.type === "education_history") return domainListHtml(content, "education-history");
  if (component.type === "project_experience") return domainListHtml(content, "project-experience");
  if (component.type === "implementation_flow") return domainListHtml(content, "implementation-flow");
  if (component.type === "implementation_plan") return `<div class="implementation-plan">${tableHtml(content)}</div>`;
  if (component.type === "project_card") return `<div class="project-item"><strong>${escapeHtml(content.title || "项目")}</strong><p>${escapeHtml(content.summary || "")}</p></div>`;
  if (component.type === "signature_block") return `<p>${escapeHtml(content.label || "签名")}：${escapeHtml(content.name || "")}</p>`;
  if (component.type === "profile_header") return `<h2>${escapeHtml(content.name || "姓名")}</h2><p>${escapeHtml(content.role || "")}</p><p>${escapeHtml(content.headline || "")}</p>`;
  if (component.type === "cover_block") return `<h1>${escapeHtml(content.title || "封面")}</h1><p>${escapeHtml(content.subtitle || "")}</p>`;
  return `<p>${escapeHtml(content.text || "正文")}</p>`;
}

function tableHtml(content) {
  const headers = asArray(content.headers).map((item) => `<th>${escapeHtml(item)}</th>`).join("");
  const rows = asArray(content.rows).map((row) => `<tr>${asArray(row).map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`).join("");
  return `<table class="preview-table"><thead><tr>${headers}</tr></thead><tbody>${rows}</tbody></table>`;
}

function domainListHtml(content, className) {
  return `<div class="${className}">${asArray(content.items).map((item) => (
    `<div class="timeline-item">${Object.entries(item).map(([key, value]) => `<p><strong>${escapeHtml(key)}</strong>: ${escapeHtml(value)}</p>`).join("")}</div>`
  )).join("")}</div>`;
}

function componentTemplate(type) {
  const id = `component-${Date.now()}-${Math.floor(Math.random() * 1000)}`;
  const templates = {
    heading: { content: { text: "新标题" }, style: { level: 2, color: "#182230" } },
    paragraph: { content: { text: "输入正文内容。" }, style: { font_size: 14 } },
    image: { content: { src: "https://placehold.co/640x220.png", alt: "placeholder" }, style: { margin_top: 8 } },
    table: { content: { headers: ["列 A", "列 B"], rows: [["内容", "说明"]] }, style: { margin_top: 8 } },
    list: { content: { items: ["要点一", "要点二"] }, style: {} },
    skill_tags: { content: { tags: ["FastAPI", "PDF", "模板"] }, style: {} },
    timeline: { content: { items: [{ title: "阶段", summary: "关键进展" }] }, style: {} },
    work_experience: { content: { items: [{ company: "公司", role: "职位", summary: "负责的核心工作。" }] }, style: {} },
    education_history: { content: { items: [{ school: "学校", degree: "学历/专业" }] }, style: {} },
    project_experience: { content: { items: [{ name: "项目", summary: "项目成果和个人贡献。" }] }, style: {} },
    implementation_flow: { content: { items: [{ title: "启动", summary: "确认目标、范围和责任人。" }] }, style: {} },
    implementation_plan: { content: { headers: ["阶段", "交付"], rows: [["设计", "方案确认"], ["实施", "上线交付"]] }, style: {} },
    project_card: { content: { title: "项目名称", summary: "项目亮点" }, style: {} },
    signature_block: { content: { label: "负责人", name: "姓名" }, style: { margin_top: 24 } },
  };
  return { id, type, ...(templates[type] || templates.paragraph) };
}

function styleToCss(style) {
  const css = [];
  if (isHex(style.color)) css.push(`color:${style.color}`);
  if (isHex(style.background)) css.push(`background:${style.background}`);
  if (Number.isFinite(Number(style.font_size))) css.push(`font-size:${Number(style.font_size)}px`);
  if (Number.isFinite(Number(style.font_weight))) css.push(`font-weight:${Number(style.font_weight)}`);
  if (Number.isFinite(Number(style.margin_top))) css.push(`margin-top:${Number(style.margin_top)}px`);
  if (Number.isFinite(Number(style.margin_bottom))) css.push(`margin-bottom:${Number(style.margin_bottom)}px`);
  if (Number.isFinite(Number(style.padding))) css.push(`padding:${Number(style.padding)}px`);
  if (style.align) css.push(`text-align:${["left", "center", "right"].includes(style.align) ? style.align : "left"}`);
  return css.join(";");
}

function jsonText(value) { return JSON.stringify(value, null, 2); }
function asArray(value) { return Array.isArray(value) ? value : []; }
function isHex(value) { return /^#[0-9A-Fa-f]{6}$/.test(String(value || "")); }

function safeImageSrc(value) {
  const src = String(value || "");
  return /^(https:\/\/|http:\/\/localhost|http:\/\/127\.0\.0\.1|data:image\/)/.test(src) ? escapeHtml(src) : "";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }
  )[char]);
}
