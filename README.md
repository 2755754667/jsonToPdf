# DocForge JSON 转 PDF 异步任务平台

DocForge 是一个用于学习和展示后端异步任务架构的 FastAPI 项目。API 接收 JSON 与模板名，写入 `jobs` 表后立即返回任务编号，Celery worker 再从 Redis 消费任务、读取 PostgreSQL、渲染 HTML 并生成 PDF。

## 技术栈

- FastAPI + SQLAlchemy + Alembic
- PostgreSQL + Redis + Celery
- Jinja2 + Playwright Chromium
- pytest

## Agent Tool Calling

项目的 OpenAPI 文档已经补充了面向 Agent 的接口说明、字段描述和请求示例，可直接访问：

```text
http://127.0.0.1:8000/openapi.json
```

推荐的工具调用顺序：

```text
POST /jobs                  创建异步 PDF 转换任务
GET  /jobs/{job_id}         轮询任务状态
GET  /jobs/{job_id}/download 下载生成的 PDF
GET  /jobs                  浏览和筛选任务
POST /jobs/bulk-delete-files 预览或批量删除 PDF 文件
POST /jobs/cleanup-files    按时间清理旧 PDF 文件
```

Agent 使用时建议先根据用户意图选择 `template_name`，再组装 `data`。创建任务后不要立刻下载，应先轮询任务状态；只有当 `status=succeeded` 且 `file_exists=true` 时再下载。

## 压测实验模式

创建任务时可以额外传 `options`，用于稳定制造慢任务或失败任务：

```json
{
  "template_name": "resume",
  "options": {
    "delay_seconds": 5,
    "fail_mode": "none"
  },
  "data": {
    "profile": {
      "name": "压测候选人"
    }
  }
}
```

参数说明：

```text
delay_seconds  worker 渲染前主动等待的秒数，范围 0-120
fail_mode      none / before_render / after_render
```

- `none`：正常生成 PDF。
- `before_render`：任务进入 running 后、渲染前强制失败，适合观察 `failed` 和 `error_message`。
- `after_render`：生成临时 PDF 后强制失败，适合观察半成品清理和失败记录。

项目内置了两类实验数据：

```text
sample_json_bad/    坏数据和强制失败样例
sample_json_large/  超大重复数据样例
```

超大重复数据由脚本生成：

```powershell
.\.venv\Scripts\python.exe .\scripts\generate_experiment_samples.py
```

批量提交超大 JSON：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large
```

提交后等待每个任务结束：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large --wait --timeout-seconds 300
```

重复提交同一个文件来制造队列堆积：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large `
  --pattern resume-large-120-projects.json `
  --repeat 100
```

如果 worker 数量大于 JSON 文件数量，队列通常不会堆积。压测时要让“提交任务数”明显大于“worker 数量 × 单 worker concurrency”，例如 4 个 worker 时可以先用 `--repeat 50` 或 `--repeat 100`。

### v0.92 全局导出额度实验

可以在压测前设置全局 PDF 导出次数。未设置额度时默认不限量；设置后，worker 会在渲染 PDF 前抢占一次额度，额度耗尽的任务会进入 `quota_exhausted`，不会生成 PDF 文件。

查看当前额度：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/admin/export-quota/global
```

重置全局额度为 5 次：

```powershell
Invoke-RestMethod -Method Put `
  -Uri http://127.0.0.1:8000/admin/export-quota/global `
  -ContentType "application/json" `
  -Body '{"total_count":5}'
```

随后提交明显超过额度的任务，例如：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large `
  --pattern resume-large-120-projects.json `
  --repeat 20 `
  --wait `
  --timeout-seconds 300
```

预期结果是 `succeeded` 数量不超过额度，其余超额任务最终为 `quota_exhausted`，且不会长期停留在 `queued` 或 `running`。

额度采用“预占 + 确认”语义：worker 开始导出前预占额度，PDF 成功后确认消耗，PDF 生成失败会释放额度；`quota_exhausted` 表示库存不足，不计入失败封禁。

### v0.93 模板级共享额度实验

v0.93 在 v0.92 全局额度基础上增加了轻量用户身份和模板级共享额度。可以把某个模板当成库存，例如 `resume` 模板一共只能导出 5 次；多个用户同时提交 `resume` 导出任务时，会共同竞争这 5 次额度。

用户身份使用请求头模拟：

```text
X-User-Key: quota-user-1
```

如果同时传入 `X-User-Key` 和 `X-Client-Key`，失败封禁会优先按用户身份统计：

```text
X-User-Key -> X-Client-Key -> request IP
```

查看模板列表和额度摘要：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/admin/templates
```

为 `resume` 模板设置共享导出额度 5 次：

```powershell
Invoke-RestMethod -Method Put `
  -Uri http://127.0.0.1:8000/admin/templates/resume/export-quota `
  -ContentType "application/json" `
  -Body '{"total_count":5}'
```

使用 10 个模拟用户提交 20 个 `resume` 大任务：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large `
  --pattern resume-large-120-projects.json `
  --repeat 20 `
  --wait `
  --summary `
  --user-prefix quota-user `
  --user-count 10 `
  --timeout-seconds 300
```

预期最多 5 个任务 `succeeded`，其余进入 `quota_exhausted`。如果某个模板没有配置模板额度，worker 会 fallback 到 v0.92 全局额度；模板额度和全局额度都没有配置时保持不限量。

### 失败次数封禁实验

导出额度只控制成功 PDF 数量。错误 JSON、未知模板、设计校验失败或 worker 渲染失败会进入独立失败窗口，不会扣成功导出额度。

默认规则：

```text
同一客户端 10 分钟内失败 5 次
-> 临时封禁 5 分钟
```

客户端识别优先使用 `X-Client-Key`，没有时使用请求 IP。压测时可以显式传入：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/jobs `
  -Headers @{"X-Client-Key"="bad-json-user"} `
  -ContentType "application/json" `
  -Body '{"template_name":"unknown","data":{}}'
```

触发封禁后，继续调用 `POST /jobs` 或 `POST /designer/jobs` 会返回：

```json
{"detail":"失败次数过多，请稍后再试"}
```

查看失败窗口：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/admin/failure-penalties
```

清除某个客户端失败窗口：

```powershell
Invoke-RestMethod -Method Delete `
  -Uri "http://127.0.0.1:8000/admin/failure-penalties/client%3Abad-json-user"
```

查看额度实验汇总：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/admin/experiment-stats
```

批量提交时可以用 `--client-key` 模拟同一用户，并用 `--summary` 输出汇总：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large `
  --pattern resume-large-120-projects.json `
  --repeat 20 `
  --wait `
  --client-key load-user-1 `
  --summary `
  --timeout-seconds 300
```

`--wait` 会把 `succeeded`、`failed`、`quota_exhausted` 都视为终态。

v0.93 多用户压测时，可以改用 `--user-key` 指定单个用户，或使用 `--user-prefix` / `--user-count` 自动轮换多个用户。

提交坏数据并查看错误归类：

```powershell
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_bad --wait
```

脚本会逐行输出 JSON 摘要，例如：

```json
{"file":"sample_json_bad/malformed-json.json","stage":"parse_error","job_id":null,"status":null,"message":"..."}
```

常见 `stage`：

```text
submitted      已成功创建任务，未等待完成
completed      已等待到 succeeded、failed 或 quota_exhausted
parse_error    本地 JSON 文件读取或解析失败
api_error      API 返回 400 / 422 等错误
network_error  API 服务不可用或网络错误
timeout        等待任务完成超时
```

观察建议：

1. 先使用 `docker compose up -d --scale worker=1 worker`，提交 20 个大任务，看 Flower 里是否排队。
2. 再使用 `docker compose up -d --scale worker=4 worker`，对比任务完成速度和 worker 分配。
3. 用 `WORKER_CONCURRENCY=4` 对比单 worker 内部并发和多 worker 容器的差异。
4. 生成大量 PDF 后，用 `/admin/jobs` 或 `POST /jobs/cleanup-files` 观察文件生命周期管理。

## 快速启动

### Docker Compose 启动完整链路

推荐使用 Docker Compose 启动 API、worker、PostgreSQL、Redis 和 Flower。这样不需要手动打开多个 PowerShell 来托管 worker。

1. 构建并启动基础服务：

```powershell
docker compose up -d --build postgres redis api flower
```

2. 执行数据库迁移：

```powershell
docker compose run --rm api alembic upgrade head
```

如果已经有容器在运行，拉取或修改代码后可以一条命令迁移数据库并重启 API/worker：

```powershell
docker compose run --rm api alembic upgrade head
docker compose restart api worker
```

3. 启动 1 个 worker：

```powershell
docker compose up -d --scale worker=1 worker
```

4. 访问服务：

```text
API 文档：http://127.0.0.1:8000/docs
Flower 队列观察：http://127.0.0.1:5555
```

如果要观察多个 worker 并发消费任务，可以扩容 worker：

```powershell
docker compose up -d --scale worker=4 worker
```

如果只想调整单个 worker 进程内部的并发数，可以设置 `WORKER_CONCURRENCY`：

```powershell
$env:WORKER_CONCURRENCY = "4"
docker compose up -d --scale worker=1 worker
```

当前容器内 worker 使用 Linux 的 `prefork` 池，比 Windows 本地的 `--pool=solo` 更接近真实部署。`--scale worker=N` 控制 worker 进程数量，`WORKER_CONCURRENCY=N` 控制单个 worker 内部并发子进程数。默认 `WORKER_CONCURRENCY=1` 且 `--prefetch-multiplier=1`，这样更容易观察任务排队和多个 worker 之间的分配。

如果 Flower 里还看到 `celery@DESKTOP-...` 这样的 worker，说明你之前手动启动的本机 Celery worker 还没关闭。为了只观察 Docker worker，请关掉那些手动启动 Celery 的 PowerShell 窗口，然后重启 Flower：

```powershell
docker compose restart flower
```

批量提交样例 JSON：

```powershell
$jobs = Get-ChildItem .\sample_json\*.json | ForEach-Object {
  Invoke-RestMethod -Method Post `
    -Uri http://127.0.0.1:8000/jobs `
    -ContentType "application/json; charset=utf-8" `
    -Body (Get-Content $_.FullName -Raw -Encoding UTF8)
}

$jobs
```

停止服务：

```powershell
docker compose down
```

### 本机 Python 启动

1. 创建虚拟环境并安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

2. 准备环境变量与依赖服务：

```powershell
Copy-Item .env.example .env
docker compose up -d postgres redis
alembic upgrade head
```

3. 启动 API：

```powershell
python -m uvicorn app.main:app --reload
```

4. 新开终端启动 worker：

```powershell
.\.venv\Scripts\Activate.ps1
celery -A app.workers.celery_app:celery_app worker --loglevel=info
```

## API 示例

创建任务：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/jobs `
  -ContentType "application/json" `
  -Body '{"template_name":"invoice","data":{"customer":"Alice","items":[{"name":"Service A","price":100}],"total":100}}'
```

查询任务：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/jobs/<job_id>
```

下载 PDF：

```powershell
Invoke-WebRequest http://127.0.0.1:8000/jobs/<job_id>/download -OutFile result.pdf
```

## v0.9 用户设计模板功能

启动 API 后可以打开可视化设计器：

```text
http://127.0.0.1:8000/designer
```

设计器支持添加组件、选择组件、拖动排序、编辑组件 JSON 属性、导入/导出设计 JSON，并可直接提交 PDF 生成任务。设计 JSON 使用 `schema_version=1.0`，导出 PDF 时服务端会把任务保存为特殊模板名 `__design__`，worker 再按设计 JSON 动态渲染 HTML。

设计器左侧按模板类型展示组件：

```text
公共组件：标题、正文、图片、表格、列表、标签、时间线、签名
简历组件：个人信息、工作经历、教育背景、项目经历
业务文档组件：封面、实施流程、实施计划、报价表
```

设计 JSON 可选 `template_type` 字段，当前支持 `business_document`、`resume`、`portfolio`。导入旧设计时如果没有该字段，会按业务文档处理。

相关接口：

```text
POST /designer/validate  校验设计 JSON
POST /designer/jobs      用设计 JSON 创建异步 PDF 任务
```

`/designer/jobs` 请求体结构：

```json
{
  "design": {
    "schema_version": "1.0",
    "document": {
      "title": "业务文档",
      "page": {
        "size": "A4",
        "margin": { "top": 24, "right": 24, "bottom": 24, "left": 24 }
      }
    },
    "sections": []
  },
  "data": {}
}
```

## 内置复杂模板

当前内置模板通过 `template_name` 选择，模板文件位于 `templates/`，可直接把 `sample_json/` 下的请求体提交到 `/jobs`：

| template_name | 用途 | 样例 JSON |
| --- | --- | --- |
| `invoice` | 发票 / 费用明细 | `sample_json/invoice-alice.json` |
| `report` | 简单报告 | `sample_json/report-monthly.json` |
| `resume` | 个人简历 PDF，包含摘要、技能、经历、项目、教育、证书 | `sample_json/resume-senior-backend.json` |
| `proposal` | 商业方案 / 项目报价，包含目标、范围、计划、报价、风险、付款节点 | `sample_json/proposal-docforge-deployment.json` |
| `product_catalog` | 商品目录 / 设备目录，包含产品卡片、规格、价格和标签 | `sample_json/product-catalog-industrial.json` |

提交简历模板示例：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/jobs `
  -ContentType "application/json; charset=utf-8" `
  -Body (Get-Content .\sample_json\resume-senior-backend.json -Raw -Encoding UTF8)
```

如果你要批量压测，可以继续用 `Get-ChildItem .\sample_json\*.json` 批量提交。每个 JSON 文件里的 `template_name` 会决定使用哪个模板。

如果 PDF 里的中文显示为问号，通常是渲染容器缺少中文字库，或 PowerShell 读取 JSON 时没有按 UTF-8 解码。请先重新构建镜像，让 `fonts-noto-cjk` 安装进 API/worker 容器：

```powershell
docker compose up -d --build api worker flower
```

提交本地 JSON 文件时也建议始终保留 `-Encoding UTF8` 和 `charset=utf-8`。

## PDF 文件管理

生成的 PDF 会保存在 `storage/generated/`。如果任务很多，可以通过管理页面浏览、筛选和批量清理：

```text
http://127.0.0.1:8000/admin/jobs
```

管理 API：

```text
GET    /jobs
DELETE /jobs/{job_id}/file
POST   /jobs/bulk-delete-files
POST   /jobs/cleanup-files
```

管理页默认只显示仍有关联输出文件且未被清理的任务。被删除 PDF 的任务记录会保留在数据库里用于审计，如需查看可在页面的“文件状态”里选择“已清理”或“全部任务”。

任务列表支持按状态、模板名、文件状态和创建时间筛选：

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/jobs?status=succeeded&template_name=invoice"
```

文件状态筛选：

```text
file_state=active   未清理且有输出路径的 PDF 任务
file_state=deleted  已清理 PDF 的历史任务
file_state=empty    尚无输出文件的任务
file_state=all      全部任务
```

批量删除支持 `dry_run` 预览，预览不会真正删除文件：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/jobs/bulk-delete-files `
  -ContentType "application/json" `
  -Body '{"job_ids":["<job_id>"],"dry_run":true}'
```

按完成时间清理旧 PDF：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/jobs/cleanup-files `
  -ContentType "application/json" `
  -Body '{"older_than_days":7,"status":"succeeded","dry_run":true}'
```

清理只删除 PDF 文件，不删除 `jobs` 数据库记录。被清理的任务会写入 `output_deleted_at`，后续下载会返回 `410 Gone`。

## 测试

当前测试不强依赖真实 PostgreSQL、Redis 或 Playwright 浏览器，会用 SQLite 和替身函数覆盖关键路径：

```powershell
python -m pytest
```

测试覆盖：

- `/health`、创建任务、查询任务、下载错误分支
- 模板白名单与 HTML 渲染
- worker 状态流转、成功落盘、失败记录
- v0.92 全局导出额度、`quota_exhausted`、失败封禁和批量提交脚本汇总
- v0.93 轻量用户身份、模板级共享额度、多用户脚本轮换

## 任务状态

```text
queued -> running -> succeeded
queued -> running -> failed
queued -> running -> quota_exhausted
```

API 只负责创建任务与查询结果，不直接生成 PDF。worker 执行前会通过数据库原子更新抢占 `queued -> running`，避免重复投递时多个 worker 同时处理同一个任务。

当配置了导出额度时，worker 会在渲染 PDF 前预占额度：抢到额度才生成 PDF，额度不足则标记为 `quota_exhausted`，不会写入 `output_path`，下载接口会按未成功任务返回 409。PDF 生成失败会释放已预占额度，并进入独立失败窗口；`quota_exhausted` 不计入失败封禁。

v0.93 额度优先级是模板额度优先、全局额度兜底。也就是说，job 带有模板 scope 且该模板配置了额度时，会扣模板额度；模板未配置额度时才使用 `/admin/export-quota/global`。

## 目录结构

```text
app/
  api/        请求响应 schema 与路由
  core/       配置与路径工具
  db/         SQLAlchemy session 与模型
  services/   job、用户、模板、PDF、额度和失败风控服务
  workers/    Celery app 与任务入口
templates/   Jinja2 示例模板
storage/     生成的 PDF
tests/       API、渲染、worker 测试
docs/        架构与实施方案
```
