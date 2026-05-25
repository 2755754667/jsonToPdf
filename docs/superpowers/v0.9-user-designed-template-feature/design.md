# v0.9 用户设计模板功能设计

状态：第一版已实现并通过验证  
日期：2026-05-25  
目标版本：v0.9

补充：v0.9.1 已加入模板类型与组件库分组。当前 `template_type` 支持 `business_document`、`resume`、`portfolio`；公共组件对所有类型可见，简历/作品集显示个人信息、工作经历、教育背景、项目经历，业务文档显示封面、实施流程、实施计划、报价表。

## 1. 背景

当前 DocForge 通过固定的 Jinja2 HTML 模板把结构化 JSON 渲染成 PDF。这个模式适合内置模板，但用户无法在线设计自己的业务文档、简历或作品集版式。新功能要把系统从“固定模板渲染器”扩展为“可视化文档设计器”，让用户可以在 GUI 页面中组合组件、调整布局、导出设计 JSON，并在之后重新导入还原。

第一版不做后端模板保存，不新增模板数据库表。设计结果完全由一个可导入/导出的 `design_json` 表达，PDF 导出沿用当前 FastAPI、Celery、Playwright 的生成链路。

## 2. 目标

- 提供一个可视化模板设计页面，面向业务文档、简历和作品集。
- 支持混合式排版：外层是可分页文档流，section 内支持列布局和有限自由定位。
- 支持导出设计 JSON，下次导入后还原页面结构、组件、样式和示例数据绑定。
- 支持用当前设计直接生成 PDF。
- 复用当前 job、worker、PDF 下载和清理能力，不引入用户系统或模板持久化。

## 3. 非目标

- 不做在线账号、权限、多租户和模板库。
- 不做数据库保存模板。
- 不做完整 Figma/Canva 级自由画布。
- 不做任意 HTML、CSS 或 JavaScript 注入。
- 不做复杂图片资产管理；第一版图片使用远程 URL 或 base64 data URL。
- 不保证前端预览和最终 PDF 像素级完全一致，但应保持结构和主要样式一致。

## 4. 用户流程

1. 用户打开 `/designer`。
2. 用户选择空白文档或内置起始样例。
3. 用户添加 section，例如封面、正文、经历、项目、报价、签名区。
4. 用户在 section 中添加组件，例如标题、段落、图片、表格、时间线、技能标签、项目卡片。
5. 用户调整组件内容、样式、顺序、列宽和 section 内定位。
6. 用户点击“导出 JSON”下载设计文件。
7. 用户点击“导入 JSON”恢复之前的设计。
8. 用户点击“导出 PDF”，前端提交 `design_json` 和示例数据，后端创建 PDF job，完成后自动下载。

## 5. 设计原则

- 文档优先：分页、长内容、表格和打印输出比画布自由度更重要。
- 混合布局：外层 section 按文档流排列，局部区域允许列布局和相对定位。
- JSON 即模板：`design_json` 是唯一可迁移模板格式。
- 后端可信：最终 PDF 以服务端渲染结果为准。
- 安全白名单：组件、样式、数据绑定和 HTML 输出全部走白名单。
- 渐进扩展：第一版组件少而完整，后续可按组件协议增加新组件。

## 6. 页面结构

设计器页面采用三栏工作台：

- 左侧组件面板：显示可添加的 section 和组件。
- 中间画布：展示 A4 文档预览，支持选择、排序、拖动和编辑。
- 右侧属性面板：编辑当前 section 或组件的内容、绑定字段和样式。

顶部工具栏提供：

- 新建设计
- 导入 JSON
- 导出 JSON
- 预览
- 导出 PDF

第一版可以使用原生 HTML、CSS、JavaScript 实现，避免引入前端构建系统。若后续交互复杂度明显上升，再迁移到专门的前端框架。

## 7. `design_json` 格式

第一版使用版本化 JSON 格式：

```json
{
  "schema_version": "1.0",
  "document": {
    "title": "咨询方案",
    "page": {
      "size": "A4",
      "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24}
    },
    "theme": {
      "font_family": "Noto Sans CJK SC",
      "primary_color": "#0f766e",
      "text_color": "#172033"
    }
  },
  "sample_data": {
    "client": {"name": "示例客户"},
    "profile": {"name": "张三"}
  },
  "sections": [
    {
      "id": "section-cover",
      "type": "flow",
      "name": "封面",
      "style": {"padding": 32, "background": "#ffffff"},
      "components": [
        {
          "id": "title-1",
          "type": "heading",
          "content": {"text": "项目实施方案"},
          "binding": {"text": "document.title"},
          "style": {"level": 1, "align": "left"}
        }
      ]
    }
  ]
}
```

字段约束：

- `schema_version` 必填，第一版固定为 `1.0`。
- `sections` 必须是数组，最多 80 个 section。
- 每个 section 必须有稳定 `id`、`type`、`components`。
- 每个 component 必须有稳定 `id`、`type`、`content`。
- `style` 只允许白名单属性，单位统一使用 px 数字或明确字符串枚举。
- `binding` 只允许点路径，例如 `profile.name`、`projects.0.title`。

## 8. 布局模型

Section 类型：

- `flow`：默认文档流，组件垂直排列。
- `columns`：列布局，支持 2 到 3 列和列宽比例。
- `positioned`：局部相对定位，适合简历头图、作品集卡片、签名区等。
- `page_break`：显式分页。

组件类型：

- 通用内容：`heading`、`paragraph`、`rich_text`、`image`、`table`、`list`
- 简历/作品集：`profile_header`、`timeline`、`skill_tags`、`project_card`
- 业务文档：`cover_block`、`quote_table`、`signature_block`

分页策略：

- `flow` 和 `columns` 使用浏览器打印流自然分页。
- `positioned` section 不跨页，超出高度时在预览和导出前报错。
- `table` 支持表头重复和行级分页，复杂单元格不在第一版支持。
- 用户可插入 `page_break` 控制关键分页位置。

## 9. 数据绑定

组件可以直接写静态内容，也可以通过 `binding` 从 `sample_data` 或导出请求中的 `data` 取值。

绑定规则：

- 只支持点路径读取，不支持表达式执行。
- 找不到字段时显示空字符串，并在预览中提示缺失绑定。
- 列表型组件可以绑定数组，例如 `projects`、`experiences`、`quote.items`。
- 后端渲染时对所有文本做 HTML 转义。

## 10. 后端渲染链路

新增动态设计渲染能力，但保留现有固定模板链路。

推荐链路：

```text
POST /designer/jobs
  -> 校验 design_json
  -> 创建 jobs 记录，template_name="__design__"
  -> input_data 保存 design_json 和 data
  -> Celery worker 读取 job
  -> 判断 template_name 是否为 "__design__"
  -> design_renderer 把 design_json 渲染为 HTML
  -> Playwright 生成 PDF
  -> 复用现有下载接口
```

这样前端点击“导出 PDF”时仍然使用现有异步任务模型。页面可以隐藏 job 细节，只展示“生成中”和“下载”。

## 11. API 设计

新增接口：

```text
GET  /designer
POST /designer/validate
POST /designer/jobs
```

`POST /designer/validate`：

- 输入：包含 `design` 对象和 `data` 对象；`design` 必须满足本文第 7 节的完整 `design_json` 结构。
- 输出：结构化校验结果，包含错误和警告。
- 用途：导入 JSON 和导出 PDF 前检查。

`POST /designer/jobs`：

- 输入：包含 `design` 对象和 `data` 对象；`design` 必须满足本文第 7 节的完整 `design_json` 结构。
- 输出：沿用 `JobCreateResponse`，返回 job id、状态和模板名。
- 用途：提交动态设计 PDF 任务。

现有接口继续可用：

```text
GET /jobs/{job_id}
GET /jobs/{job_id}/download
```

## 12. 安全边界

- 后端不执行用户传入的模板语法。
- 后端不接受用户自定义 JavaScript。
- `rich_text` 只允许有限标签：`b`、`strong`、`i`、`em`、`u`、`br`、`p`、`ul`、`ol`、`li`。
- 样式只允许白名单属性，例如颜色、字号、间距、边框、背景、对齐。
- 图片只允许 `https://`、`http://localhost`、`http://127.0.0.1` 或 `data:image/*;base64`。
- `design_json` 限制大小，第一版建议 1 MB。
- 表格行数限制，第一版建议单个表格最多 300 行。

## 13. 错误处理

导入 JSON 时：

- JSON 解析失败：显示“文件不是合法 JSON”。
- schema 不支持：显示支持版本和当前版本。
- 缺少必填字段：列出字段路径。
- 未知组件类型：阻止导入。

导出 PDF 时：

- 校验失败：不创建 job，直接返回 422。
- `positioned` section 内容溢出：返回 422，并指出 section id。
- 渲染异常：job 标记为 `failed`，写入 `error_message`。

## 14. 测试策略

后端测试：

- schema 校验接受合法设计。
- schema 校验拒绝未知组件、非法样式、非法绑定和超限设计。
- dynamic renderer 能输出包含预期文本的 HTML。
- `POST /designer/jobs` 能创建 `__design__` job。
- worker 能根据 `__design__` 渲染动态设计。

前端测试：

- 导入合法 JSON 后画布恢复 section 和组件。
- 导出 JSON 后再导入能得到等价设计。
- 添加、删除、移动组件能更新 `design_json`。
- 导出 PDF 调用正确接口并轮询下载。

## 15. 第一版验收标准

- 可以打开 `/designer`。
- 可以添加业务文档和简历/作品集常用组件。
- 可以导出 `design_json` 文件。
- 可以导入 `design_json` 并还原设计。
- 可以提交动态设计并生成 PDF。
- 固定模板 `/jobs` 原有能力不回归。
- 关键后端测试和基础前端行为测试通过。

## 16. 后续扩展

- 后端保存模板和模板列表。
- 图片上传与资产管理。
- 更多组件，例如图表、页眉页脚、目录。
- 组件 marketplace 或自定义组件协议。
- 更严格的 PDF 预览一致性检查。
