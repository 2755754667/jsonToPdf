# DocForge JSON 转 PDF 异步任务平台执行计划

> **执行要求：** 实施前先完成本计划。每个阶段都应保持可运行、可测试、可回退。项目文档、注释和 README 默认使用中文。

## 1. 目标

在 `D:\codex\jsonToPdf` 中创建一个基于 FastAPI、PostgreSQL、SQLAlchemy、Redis、Celery、Jinja2 和 Playwright 的 JSON 转 PDF 异步任务平台。

第一版目标是打通完整链路：

```text
提交 JSON -> 创建任务 -> Celery 后台生成 PDF -> 查询状态 -> 下载 PDF
```

## 2. 实施原则

- 先完成最小可运行闭环，再扩展高级能力
- 数据状态以 PostgreSQL 为准
- Celery 任务只传 `job_id`
- API 不直接执行 PDF 生成
- 关键逻辑写测试
- 所有配置通过环境变量读取
- 不在第一版引入用户系统、权限系统和复杂前端

## 3. 阶段划分

### 阶段 1：项目骨架与依赖

目标：建立标准 Python 后端项目结构。

计划文件：

- `pyproject.toml`
- `README.md`
- `.gitignore`
- `.env.example`
- `docker-compose.yml`
- `app/__init__.py`
- `app/main.py`

主要任务：

1. 创建项目目录结构
2. 配置 FastAPI、uvicorn、SQLAlchemy、psycopg、alembic、celery、redis、jinja2、playwright、pytest
3. 提供 `docker-compose.yml`，包含 PostgreSQL 和 Redis
4. 提供 `/health` 接口
5. 添加最基础的启动说明

验证方式：

```powershell
python -m pytest
python -m uvicorn app.main:app --reload
```

验收标准：

- `/health` 返回 `{"status": "ok"}`
- 依赖文件完整
- README 能说明如何启动依赖服务和 API

### 阶段 2：配置与数据库层

目标：让应用能够连接 PostgreSQL，并定义 `jobs` 表。

计划文件：

- `app/core/config.py`
- `app/core/paths.py`
- `app/db/session.py`
- `app/db/models.py`
- `alembic.ini`
- `alembic/env.py`
- `alembic/versions/<revision>_create_jobs_table.py`

主要任务：

1. 用 Pydantic Settings 读取环境变量
2. 建立 SQLAlchemy engine 和 session
3. 定义 `Job` 模型
4. 配置 Alembic
5. 创建 `jobs` 表迁移

验证方式：

```powershell
alembic upgrade head
```

验收标准：

- PostgreSQL 中存在 `jobs` 表
- `jobs` 表字段与架构文档一致
- 数据库连接配置可通过 `.env` 覆盖

### 阶段 3：任务 API

目标：实现任务创建、查询和下载接口。

计划文件：

- `app/api/schemas.py`
- `app/api/routes.py`
- `app/services/jobs.py`
- `tests/test_jobs_api.py`

主要任务：

1. 定义请求响应 schema
2. 实现 `POST /jobs`
3. 实现 `GET /jobs/{job_id}`
4. 实现 `GET /jobs/{job_id}/download`
5. 创建 job 后投递 Celery 任务
6. 编写 API 测试

接口设计：

```text
POST /jobs
GET /jobs/{job_id}
GET /jobs/{job_id}/download
```

创建任务请求：

```json
{
  "template_name": "invoice",
  "data": {
    "customer": "Alice",
    "items": [
      {"name": "Service A", "price": 100}
    ]
  }
}
```

创建任务响应：

```json
{
  "id": "uuid",
  "status": "queued",
  "template_name": "invoice"
}
```

验证方式：

```powershell
python -m pytest tests/test_jobs_api.py
```

验收标准：

- 创建任务返回 202
- 查询存在任务返回任务状态
- 查询不存在任务返回 404
- 未完成任务下载返回 409

### 阶段 4：模板渲染服务

目标：实现 JSON 数据到 HTML 的渲染。

计划文件：

- `app/services/templates.py`
- `app/services/renderer.py`
- `templates/invoice.html`
- `templates/product_catalog.html`
- `templates/proposal.html`
- `templates/report.html`
- `templates/resume.html`
- `tests/test_renderer.py`

主要任务：

1. 建立模板白名单
2. 实现模板名称校验
3. 用 Jinja2 渲染 HTML
4. 添加 invoice 示例模板
5. 添加 report 示例模板
6. 添加 resume、proposal、product_catalog 复杂业务模板
7. 编写渲染测试

验证方式：

```powershell
python -m pytest tests/test_renderer.py
```

验收标准：

- 合法模板能渲染 HTML
- 非法模板会被拒绝
- 渲染结果包含输入 JSON 中的核心字段

### 阶段 5：Celery worker 与 PDF 生成

目标：让后台任务真正生成 PDF，并更新数据库状态。

计划文件：

- `app/workers/celery_app.py`
- `app/workers/tasks.py`
- `app/services/pdf.py`
- `tests/test_worker_task.py`

主要任务：

1. 配置 Celery app
2. 配置 Redis broker
3. 实现 `generate_pdf_task(job_id)`
4. 任务开始时更新状态为 `running`
5. 用 Jinja2 生成 HTML
6. 用 Playwright 生成 PDF
7. 成功后更新状态为 `succeeded`
8. 失败后更新状态为 `failed`
9. 编写 worker 任务测试

验证方式：

```powershell
celery -A app.workers.celery_app worker --loglevel=info
python -m pytest tests/test_worker_task.py
```

验收标准：

- worker 能消费任务
- 成功任务生成 PDF 文件
- 数据库记录包含 `output_path`
- 失败任务能记录 `error_message`

### 阶段 6：端到端联调

目标：确认 API、数据库、Redis、Celery 和 Playwright 的完整链路可用。

主要任务：

1. 启动 PostgreSQL 和 Redis
2. 执行数据库迁移
3. 启动 FastAPI
4. 启动 Celery worker
5. 调用 `POST /jobs`
6. 轮询 `GET /jobs/{job_id}`
7. 下载 PDF

验证命令：

```powershell
docker compose up -d postgres redis
alembic upgrade head
python -m uvicorn app.main:app --reload
celery -A app.workers.celery_app worker --loglevel=info
```

验收标准：

- API 能创建任务
- Celery worker 能消费任务
- PDF 文件出现在 `storage/generated/`
- 下载接口能返回 PDF

### 阶段 7：收尾与文档

目标：让项目可读、可运行、可用于面试展示。

计划文件：

- `README.md`
- `docs/architecture.md`
- `docs/implementation-plan.md`

主要任务：

1. 更新 README 启动步骤
2. 写清系统架构图和数据流
3. 写清常见问题
4. 写清并发控制学习点
5. 写清后续扩展路线

验收标准：

- 新读者能按 README 启动项目
- 文档能解释为什么使用 Celery、Redis、PostgreSQL
- 文档能解释任务状态流转和并发边界

## 4. 推荐提交顺序

如果项目初始化为 Git 仓库，推荐提交顺序如下：

```text
docs: 添加系统架构与执行计划
chore: 初始化 FastAPI 项目骨架
feat: 添加配置和数据库模型
feat: 实现任务 API
feat: 添加模板渲染服务
feat: 接入 Celery PDF 生成任务
test: 补充端到端任务测试
docs: 完善启动说明和学习笔记
```

## 5. 风险与处理

### 5.1 Playwright 安装较重

风险：Playwright 需要安装 Chromium，首次安装可能较慢。

处理：

- README 明确写出安装命令
- 测试中尽量把 HTML 渲染和 PDF 生成分层
- 单元测试不强依赖真实浏览器

### 5.2 本地 PostgreSQL 和 Redis 环境复杂

风险：用户本机不一定已经安装服务。

处理：

- 使用 `docker-compose.yml` 提供依赖服务
- `.env.example` 给出默认连接配置

### 5.3 Celery 任务重复执行

风险：worker 重启或消息重投时，任务可能重复进入 worker。

处理：

- 第一版在 worker 内检查 job 状态
- 只有 `queued` 状态才执行
- 后续版本再加入幂等 key 和行锁

### 5.4 PDF 文件和数据库状态不一致

风险：PDF 生成成功但数据库更新失败，或数据库成功但文件缺失。

处理：

- 先生成临时文件
- 成功后移动到最终路径
- 最后更新数据库状态
- 下载时检查文件是否存在

## 6. 后续扩展路线

v0.93 聚焦：

- 轻量用户身份，用 `X-User-Key` 模拟多个用户。
- 模板记录持久化，用 `pdf_templates` 管理内置模板。
- job 关联用户、模板和额度 scope。
- 模板级共享导出额度，多个用户共同竞争同一模板库存。
- 批量提交脚本支持轮换用户，便于观察高并发抢额度结果。

v0.94 及以后再考虑：

- `idempotency_key` 防止重复提交。
- 批量任务。
- 每个用户自己的个人额度或并发任务上限。
- 任务取消、Celery retry 策略和失败任务重新入队。
- Prometheus 指标。
- Dockerfile 和完整容器化部署。

## 7. 当前实施决策

第一版采用：

```text
FastAPI + PostgreSQL + SQLAlchemy + Redis + Celery + Jinja2 + Playwright
```

不采用：

```text
前端页面
用户系统
复杂模板管理
对象存储
Kubernetes
```

这样可以把学习重点集中在异步任务平台和后端并发控制上。

## 8. 当前实现状态

截至 2026-05-18，第一版 MVP 已在当前工作区落地：

- 已创建 FastAPI 应用骨架、任务 API、配置、SQLAlchemy 模型、Alembic 迁移、Jinja2 模板、Celery worker 入口和 PDF 生成服务。
- 已提供 `docker-compose.yml`、`.env.example`、`pyproject.toml` 和 README 启动说明。
- 已覆盖配置读取、任务 API、模板渲染和 worker 状态流转测试。
- 本机尚未安装 Celery、Redis Python 客户端、Playwright、psycopg 与 pydantic-settings，因此端到端联调需要先执行 README 中的依赖安装步骤。

截至 2026-05-19，已补充 PDF 文件管理能力：

- 已增加 `output_deleted_at` 字段，用于记录生成文件被清理的时间。
- 已增加任务列表、单个文件删除、批量文件删除和按时间清理接口。
- 已增加 `/admin/jobs` 轻量管理页面，用于浏览、筛选和批量清理 PDF 文件。
- 管理页面默认只显示 `file_state=active` 的 PDF 任务，可切换查看已清理、无输出或全部任务。
- 已调整 Docker Compose 开发挂载，便于 API、worker 和 Flower 容器读取当前工作区代码。

截至 2026-05-21，已补充复杂业务模板：

- 已增加 `resume` 简历模板，适合把结构化个人信息、工作经历、项目经历和技能栈转换成 PDF。
- 已增加 `proposal` 项目方案模板，适合输出商业报价、实施计划、风险缓解和付款节点。
- 已增加 `product_catalog` 商品目录模板，适合输出产品卡片、规格参数、价格和标签。
- 已在 `sample_json/` 提供对应样例请求体，可直接用于批量提交任务和观察并发转换。
- 已兼容 Docker worker 写入的 `/app/storage/generated/...` 历史路径，API 在本机运行时也能正确判断、下载和清理对应 PDF。
- 已在 Docker 镜像中安装 `fonts-noto-cjk`，并为所有 PDF 模板加入中文字体栈，避免 Linux 容器生成中文 PDF 时出现问号。
- 已增强 OpenAPI schema、接口说明、参数描述和示例，便于 Agent 通过 tool calling 创建任务、轮询状态、下载 PDF 和清理文件。
- 已增加压测实验模式：创建任务时可传 `options.delay_seconds` 制造慢任务，可传 `options.fail_mode` 强制 worker 失败。
- 已增加 `sample_json_bad/` 坏数据样例和 `sample_json_large/` 超大重复数据样例，用于观察参数错误、失败任务、队列堆积和并发吞吐。
- 已增加 `scripts/submit_samples.py` 批量提交入口，统一处理本地 JSON 解析错误、API 错误、网络错误和任务轮询超时。
- `scripts/submit_samples.py` 已支持 `--repeat`，可重复提交匹配文件以制造队列堆积。

截至 2026-06-01，v0.92 已补充全局导出额度与失败风控实验：

- 已增加 `export_quotas` 表和 `ExportQuota` 模型，用于记录全局 PDF 导出额度。
- 已增加 `quota_exhausted` 任务状态。额度不足时，worker 会正常结束任务，不生成 PDF，也不触发 Celery 重试。
- 已增加 `GET /admin/export-quota/global` 和 `PUT /admin/export-quota/global`，用于查看和重置全局导出额度。
- worker 已改为通过数据库原子更新抢占 `queued -> running`，重复投递或多个 worker 竞争同一 job 时，只有抢占成功者继续处理。
- 全局额度采用“预占 + 确认”语义：成功生成 PDF 才最终消耗额度，PDF 生成失败会释放已预占额度。
- 已增加 `client_failure_penalties` 表和 `Job.client_key`，用于记录临时客户端失败窗口。
- 已增加失败封禁中间件：`POST /jobs` 和 `POST /designer/jobs` 在同一客户端 10 分钟内失败 5 次后，会临时返回 429，封禁 5 分钟。
- 已增加 `GET /admin/failure-penalties`、`DELETE /admin/failure-penalties/{client_key}` 和 `GET /admin/experiment-stats` 观测接口。
- `scripts/submit_samples.py` 已支持 `--client-key`、`--summary`，并把 `quota_exhausted` 视为等待模式的终态。
- 已补充相关 API、worker 和脚本测试；当前验证结果为 `pytest -q` 通过 66 个测试。

截至 2026-06-01，v0.93 用户与模板级导出额度已落地：

- 设计文档：`docs/superpowers/v0.93-user-template-quota/design.md`
- 实施计划：`docs/superpowers/v0.93-user-template-quota/implementation-plan.md`
- 已增加 `users` 表和 `User` 模型，用 `X-User-Key` 模拟多个用户。
- 已增加 `pdf_templates` 表和 `PdfTemplate` 模型，把内置模板与 `__design__` 持久化为可管理记录。
- `jobs` 已增加 `user_id`、`template_id`、`quota_scope_type`、`quota_scope_key`，用于记录任务所属用户、模板和额度作用域。
- 已增加 `GET /admin/templates`、`GET /admin/templates/{template_name}`、`GET/PUT /admin/templates/{template_name}/export-quota`。
- 已增加 `GET /admin/users` 和 `GET /admin/users/{user_key}/jobs`，用于观察轻量用户和用户任务。
- worker 已支持模板额度优先、全局额度兜底；模板额度和全局额度都未配置时继续不限量。
- `scripts/submit_samples.py` 已支持 `--user-key`、`--user-prefix`、`--user-count`，用于多用户压测。
