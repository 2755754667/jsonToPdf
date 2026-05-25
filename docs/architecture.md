# DocForge JSON 转 PDF 异步任务平台系统架构

## 1. 项目定位

DocForge 是一个用于学习和展示 Python 后端异步任务架构的 JSON 转 PDF 平台。用户通过 API 提交结构化 JSON 和模板名称，系统立即创建转换任务并返回任务编号，后台 Celery worker 异步生成 PDF，用户再通过任务查询接口查看状态并下载结果。

本项目重点不是做一个简单脚本，而是做一个贴近真实后端工程的异步任务系统，用来学习 FastAPI、PostgreSQL、SQLAlchemy、Redis + Celery、Jinja2、Playwright，以及任务状态、失败记录、重试和并发边界。

## 2. 技术栈

- Web 框架：FastAPI
- 数据库：PostgreSQL
- ORM：SQLAlchemy
- 数据迁移：Alembic
- 任务队列：Celery
- 消息 broker：Redis
- 模板引擎：Jinja2
- PDF 渲染：Playwright Chromium
- 测试框架：pytest
- 配置管理：Pydantic Settings

## 3. MVP 功能范围

第一版只实现异步 JSON 转 PDF 的核心闭环：

1. 提交转换任务：请求包含 `template_name` 和 `data`，API 校验模板是否存在，PostgreSQL 创建 `jobs` 记录，Celery 投递后台任务。
2. 查询任务状态：支持查询 `queued`、`running`、`succeeded`、`failed`，返回错误信息、输出文件路径、创建时间、完成时间等元数据。
3. 下载生成 PDF：仅当任务状态为 `succeeded` 时允许下载，文件不存在时返回明确错误。
4. 后台 worker 执行转换：根据 `job_id` 查询数据库，用 Jinja2 渲染 HTML，用 Playwright 输出 PDF，并更新任务状态。
5. 健康检查：提供 `/health` 验证 API 服务可用。

## 4. 暂不实现的功能

为了保持第一版足够清晰，以下功能放到后续版本：

- 用户登录与多租户隔离
- 模板在线编辑
- 批量转换
- 任务取消
- 任务进度百分比
- Web 管理页面
- 对象存储接入
- 分布式锁
- 复杂权限系统

## 5. 核心架构

```text
Client
  |
  | POST /jobs
  v
FastAPI API
  |
  | 写入 jobs 表
  v
PostgreSQL
  |
  | enqueue generate_pdf(job_id)
  v
Redis Broker
  |
  | consume task
  v
Celery Worker
  |
  | 查 job / 更新状态
  v
PostgreSQL
  |
  | Jinja2 渲染 HTML
  | Playwright 生成 PDF
  v
local storage / generated PDFs
```

## 6. 关键数据流

### 6.1 创建任务

```text
客户端提交 JSON
  -> FastAPI 校验请求体
  -> 校验模板名称在白名单内
  -> PostgreSQL 创建 jobs 记录，状态为 queued
  -> Celery 投递 generate_pdf_task(job_id)
  -> 返回 202 Accepted
```

任务创建接口不等待 PDF 生成完成。这样可以避免长时间占用 HTTP 请求线程，也更接近真实后台任务系统。

### 6.2 执行任务

```text
Celery worker 收到 job_id
  -> 查询 jobs 记录
  -> 如果状态不是 queued，则跳过
  -> 更新状态为 running，写入 started_at
  -> 渲染 HTML
  -> 生成 PDF 文件
  -> 更新状态为 succeeded，写入 output_path 和 finished_at
```

如果中间发生异常：

```text
捕获异常
  -> 更新状态为 failed
  -> 写入 error_message
  -> 写入 finished_at
```

### 6.3 查询和下载

```text
GET /jobs/{job_id}
  -> 查询 PostgreSQL
  -> 返回任务状态和元数据

GET /jobs/{job_id}/download
  -> 查询 PostgreSQL
  -> 校验任务状态是 succeeded
  -> 校验 PDF 文件存在
  -> 返回 FileResponse
```

## 7. 数据模型

第一版只需要一张核心表：`jobs`。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 任务主键 |
| template_name | String | 模板名称 |
| status | String | 任务状态 |
| input_data | JSONB | 用户提交的数据 |
| output_path | String | 生成的 PDF 路径 |
| error_message | Text | 失败原因 |
| retry_count | Integer | 重试次数 |
| created_at | DateTime | 创建时间 |
| started_at | DateTime | 开始执行时间 |
| finished_at | DateTime | 完成时间 |

任务状态枚举：

```text
queued
running
succeeded
failed
```

## 8. 目录结构

```text
jsonToPdf/
  app/
    __init__.py
    main.py
    api/
      __init__.py
      routes.py
      schemas.py
    core/
      __init__.py
      config.py
      paths.py
    db/
      __init__.py
      session.py
      models.py
    services/
      __init__.py
      jobs.py
      renderer.py
      templates.py
      pdf.py
    workers/
      __init__.py
      celery_app.py
      tasks.py
  templates/
    invoice.html
    product_catalog.html
    proposal.html
    report.html
    resume.html
  storage/
    generated/
  tests/
    test_jobs_api.py
    test_renderer.py
    test_worker_task.py
  alembic/
  docs/
    architecture.md
    implementation-plan.md
  pyproject.toml
  alembic.ini
  docker-compose.yml
  README.md
```

## 9. 并发控制设计

第一版不在 API 进程中使用 Python 全局锁。任务状态以 PostgreSQL 为准，任务分发交给 Redis + Celery。

需要保证：

- HTTP 请求线程只创建任务，不执行 PDF 生成
- Celery 任务只传 `job_id`，不传大 JSON 或文件内容
- worker 每次执行前检查任务状态
- 状态更新写入数据库，方便查询和排查失败

Celery 在极端情况下可能出现任务重复投递或 worker 重启后的重复执行。第一版使用任务状态检查降低重复执行风险：

```text
worker 读取 job
  -> 如果 status != queued，直接跳过
  -> 如果 status == queued，更新为 running 后继续执行
```

后续版本可进一步引入 `idempotency_key`、数据库唯一约束、乐观锁版本号、`SELECT ... FOR UPDATE`、任务租约和超时恢复。

## 10. 错误处理策略

API 层错误：

- 模板不存在：返回 400
- 任务不存在：返回 404
- 任务未完成时下载：返回 409
- 输出文件缺失：返回 500

worker 层错误：

- 渲染失败：记录 `failed` 和错误信息
- Playwright 失败：记录 `failed` 和错误信息
- 数据库更新失败：让 Celery 记录任务异常，便于排查

## 11. 测试策略

第一版测试分三层：

1. 单元测试：模板名称校验、HTML 渲染、job 状态转换。
2. API 测试：创建任务、查询任务、下载任务。
3. 集成测试：直接调用 worker task，验证 PDF 文件生成和状态更新。

并发压测放在第二版，用脚本同时提交多个任务，观察队列、数据库状态和生成文件数量是否一致。

## 12. 第一版验收标准

- 可以启动 FastAPI API 服务
- 可以启动 Celery worker
- 可以通过 `POST /jobs` 创建任务
- 可以通过 `GET /jobs/{job_id}` 查询任务状态
- worker 能生成 PDF 文件
- 可以通过下载接口获取 PDF
- 任务失败时能在数据库中看到错误信息
- pytest 至少覆盖 API、渲染、任务执行三个关键路径
