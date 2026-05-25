const TEMPLATE_TYPES = [
  { id: "business_document", label: "业务文档" },
  { id: "resume", label: "简历" },
  { id: "portfolio", label: "作品集" },
];

const COMPONENT_GROUPS = [
  {
    id: "common",
    label: "公共组件",
    components: [
      ["heading", "标题"], ["paragraph", "正文"], ["image", "图片"], ["table", "表格"],
      ["list", "列表"], ["skill_tags", "标签"], ["timeline", "时间线"], ["signature_block", "签名"],
    ],
  },
  {
    id: "resume",
    label: "简历组件",
    templates: ["resume", "portfolio"],
    components: [
      ["profile_header", "个人信息"], ["work_experience", "工作经历"],
      ["education_history", "教育背景"], ["project_experience", "项目经历"],
    ],
  },
  {
    id: "business",
    label: "业务文档组件",
    templates: ["business_document"],
    components: [
      ["cover_block", "封面"], ["implementation_flow", "实施流程"],
      ["implementation_plan", "实施计划"], ["quote_table", "报价表"],
    ],
  },
];

function createDefaultDesign(templateType = "business_document") {
  return templateType === "resume" ? resumeDesign() : businessDesign(templateType);
}

function businessDesign(templateType) {
  return baseDesign(templateType, "业务文档", [
    {
      id: "section-cover", type: "flow", name: "封面", style: { padding: 16 },
      components: [
        { id: "component-title", type: "heading", content: { text: "业务文档" }, style: { level: 1, color: "#0f766e" } },
        { id: "component-flow", type: "implementation_flow", content: { items: [{ title: "启动", summary: "确认目标、范围和责任人。" }] }, style: {} },
        { id: "component-plan", type: "implementation_plan", content: { headers: ["阶段", "交付"], rows: [["设计", "方案确认"], ["实施", "功能上线"]] }, style: {} },
      ],
    },
  ]);
}

function resumeDesign() {
  return baseDesign("resume", "个人简历", [
    {
      id: "section-profile", type: "flow", name: "简历", style: { padding: 16 },
      components: [
        { id: "component-title", type: "profile_header", content: { name: "姓名", role: "目标岗位", headline: "一句话介绍优势。" }, style: {} },
        { id: "component-work", type: "work_experience", content: { items: [{ company: "公司", role: "职位", summary: "负责的核心工作。" }] }, style: {} },
        { id: "component-project", type: "project_experience", content: { items: [{ name: "项目", summary: "项目成果和个人贡献。" }] }, style: {} },
        { id: "component-edu", type: "education_history", content: { items: [{ school: "学校", degree: "学历/专业" }] }, style: {} },
      ],
    },
  ]);
}

function baseDesign(templateType, title, sections) {
  return {
    schema_version: "1.0",
    template_type: templateType,
    document: {
      title,
      page: { size: "A4", margin: { top: 24, right: 24, bottom: 24, left: 24 } },
      theme: { font_family: "Microsoft YaHei", primary_color: "#0f766e", text_color: "#182230" },
    },
    sample_data: {},
    sections,
  };
}
