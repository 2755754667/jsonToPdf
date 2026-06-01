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

## 3. 当前核心功能范围

项目已经完成异步 JSON 转 PDF 的核心闭环，并在 v0.92 增加了全局导出额度与失败风控实验能力，在 v0.93 增加了轻量用户身份和模板级共享导出额度：

1. 提交转换任务：请求包含 `template_name` 和 `data`，API 校验模板是否存在，PostgreSQL 创建 `jobs` 记录，Celery 投递后台任务。
2. 查询任务状态：支持查询 `queued`、`running`、`succeeded`、`failed`、`quota_exhausted`，返回错误信息、输出文件路径、创建时间、完成时间等元数据。
3. 下载生成 PDF：仅当任务状态为 `succeeded` 时允许下载，文件不存在时返回明确错误。
4. 后台 worker 执行转换：根据 `job_id` 查询数据库，用 Jinja2 渲染 HTML，用 Playwright 输出 PDF，并更新任务状态。
5. 文件生命周期管理：支持任务列表、单文件删除、批量删除和按完成时间清理旧 PDF。
6. v0.92 导出额度实验：全局 PDF 导出额度由 PostgreSQL 原子扣减控制，额度不足的任务进入 `quota_exhausted`。
7. v0.92 失败风控实验：同一客户端短时间内连续提交错误请求或触发 worker 失败后，会被临时 429 封禁。
8. v0.93 模板级额度实验：多个用户可以通过 `X-User-Key` 共同竞争某个模板的导出额度。
9. 健康检查：提供 `/health` 验证 API 服务可用。

## 4. 暂不实现的功能

为了保持第一版足够清晰，以下功能放到后续版本：

- 用户登录与多租户隔离
- 用户级模板持久化
- 批量转换
- 任务取消
- 任务进度百分比
- 对象存储接入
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
  | 原子抢占 job / 抢占模板或全局导出额度 / 更新状态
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
  -> 原子更新 queued -> running，写入 started_at
  -> 如果 job 带有模板额度 scope，优先原子扣减模板额度
  -> 如果模板额度未配置，fallback 到全局额度
  -> 如果额度不足，标记 quota_exhausted 并结束
  -> 渲染 HTML
  -> 生成 PDF 文件
  -> 更新状态为 succeeded，写入 output_path 和 finished_at
```

如果中间发生异常：

```text
捕获异常
  -> 如果已预占导出额度，释放该额度
  -> 更新状态为 failed
  -> 写入 error_message
  -> 写入 finished_at
  -> 按 client_key 记录失败窗口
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

当前核心表包括 `jobs`、`users`、`pdf_templates`、`export_quotas` 和 `client_failure_penalties`。

### 7.1 jobs

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 任务主键 |
| template_name | String | 模板名称 |
| status | String | 任务状态 |
| input_data | JSONB | 用户提交的数据 |
| output_path | String | 生成的 PDF 路径 |
| error_message | Text | 失败原因 |
| retry_count | Integer | 重试次数 |
| client_key | String | v0.92 临时客户端标识，用于失败风控 |
| user_id | UUID | v0.93 轻量用户 ID，匿名任务为空 |
| template_id | UUID | v0.93 持久化模板 ID，历史任务可能为空 |
| quota_scope_type | String | 本任务使用的额度作用域类型 |
| quota_scope_key | String | 本任务使用的额度作用域键 |
| created_at | DateTime | 创建时间 |
| started_at | DateTime | 开始执行时间 |
| finished_at | DateTime | 完成时间 |
| output_deleted_at | DateTime | PDF 文件被清理的时间 |

任务状态枚举：

```text
queued
running
succeeded
failed
quota_exhausted
```

### 7.2 users

v0.93 使用轻量用户模型模拟多个用户，不包含密码、token 或权限系统。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 用户主键 |
| user_key | String | 请求头 `X-User-Key` 规范化后的用户标识 |
| display_name | String | 展示名，默认等于 `user_key` |
| created_at | DateTime | 创建时间 |
| updated_at | DateTime | 更新时间 |

失败封禁身份优先级：

```text
X-User-Key -> X-Client-Key -> request IP
```

### 7.3 pdf_templates

v0.93 把当前模板名持久化为模板记录，用于管理模板级共享额度。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 模板主键 |
| template_name | String | 模板名称，例如 `resume` 或 `__design__` |
| display_name | String | 模板展示名 |
| template_type | String | `built_in` 或 `designer` |
| active | Boolean | 是否启用 |
| created_at | DateTime | 创建时间 |
| updated_at | DateTime | 更新时间 |

### 7.4 export_quotas

v0.92 使用一条全局额度记录：

```text
scope_type = "global"
scope_key = "pdf_export"
```

v0.93 模板额度复用同一张表：

```text
scope_type = "template"
scope_key = <pdf_templates.id>
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | Integer | 额度记录主键 |
| scope_type | String | 额度作用域类型，常用 `global` 或 `template` |
| scope_key | String | 额度作用域键，全局为 `pdf_export`，模板为模板 ID |
| total_count | Integer | 当前配置的总导出次数 |
| remaining_count | Integer | 剩余可抢占次数 |
| claimed_count | Integer | 已成功抢占次数 |
| created_at | DateTime | 创建时间 |
| updated_at | DateTime | 更新时间 |

`scope_type + scope_key` 有唯一约束，保证同一个作用域只有一条额度记录。

### 7.5 client_failure_penalties

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| client_key | String | 客户端标识，优先来自 `X-User-Key`，其次 `X-Client-Key`，最后使用请求 IP |
| failure_count | Integer | 当前窗口内失败次数 |
| window_started_at | DateTime | 失败窗口开始时间 |
| last_failure_at | DateTime | 最近失败时间 |
| blocked_until | DateTime | 临时封禁结束时间 |

## 8. 目录结构

```text
jsonToPdf/
  app/
    __init__.py
    main.py
    api/
      __init__.py
      routes.py
      admin.py
      designer.py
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
      export_quotas.py
      failure_penalties.py
      users.py
      pdf_templates.py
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
    test_submit_samples.py
  scripts/
    submit_samples.py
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
- worker 每次执行前通过数据库原子更新抢占任务状态
- 状态更新写入数据库，方便查询和排查失败

Celery 在极端情况下可能出现任务重复投递或 worker 重启后的重复执行。当前版本使用数据库原子更新降低重复执行风险：

```text
worker 收到 job_id
  -> UPDATE jobs SET status='running' WHERE id=:id AND status='queued'
  -> 更新到 1 行：当前 worker 抢到该 job，继续执行
  -> 更新到 0 行：job 已被其他 worker 抢走或状态已变化，跳过
```

导出额度依赖数据库原子扣减，而不是 Python 进程锁或 Redis 锁。v0.93 的扣减优先级是模板额度优先、全局额度兜底：如果 job 的模板 scope 配置了额度，就扣模板额度；如果模板未配置额度，再使用全局额度；两者都未配置时保持不限量。额度扣减条件是 `remaining_count > 0`，因此多个 worker 同时竞争时，最终成功生成 PDF 的数量不会超过对应额度。

后续版本可进一步引入 `idempotency_key`、数据库唯一约束、乐观锁版本号、任务租约和超时恢复。

## 10. 错误处理策略

API 层错误：

- 模板不存在：返回 400
- 任务不存在：返回 404
- 任务未完成时下载：返回 409
- 输出文件缺失：返回 500
- 同一客户端失败过多：返回 429，并带 `Retry-After`

worker 层错误：

- 渲染失败：记录 `failed` 和错误信息
- Playwright 失败：记录 `failed` 和错误信息
- 已预占额度的任务失败：释放额度，再记录 `failed`
- 额度不足：记录 `quota_exhausted`，不生成 PDF，不计入失败封禁
- 数据库更新失败：让 Celery 记录任务异常，便于排查

## 11. 测试策略

第一版测试分三层：

1. 单元测试：模板名称校验、HTML 渲染、job 状态转换。
2. API 测试：创建任务、查询任务、下载任务。
3. 集成测试：直接调用 worker task，验证 PDF 文件生成和状态更新。
4. v0.92 实验测试：覆盖全局额度、`quota_exhausted`、失败封禁、worker 失败释放额度和批量提交脚本汇总。
5. v0.93 实验测试：覆盖 `X-User-Key`、模板记录、模板级额度、用户任务观测、模板额度优先级和脚本用户轮换。

并发压测通过 `scripts/submit_samples.py --repeat --wait --summary` 执行。v0.93 可以加上 `--user-prefix` 和 `--user-count` 轮换用户，观察多个用户共同竞争同一模板额度时，数据库状态和生成文件数量是否一致。

## 12. 第一版验收标准

- 可以启动 FastAPI API 服务
- 可以启动 Celery worker
- 可以通过 `POST /jobs` 创建任务
- 可以通过 `GET /jobs/{job_id}` 查询任务状态
- worker 能生成 PDF 文件
- 可以通过下载接口获取 PDF
- 任务失败时能在数据库中看到错误信息
- pytest 至少覆盖 API、渲染、任务执行三个关键路径
