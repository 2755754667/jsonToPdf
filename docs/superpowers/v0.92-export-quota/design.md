# v0.92 导出额度实验设计

状态：已实现并验证  
日期：2026-05-26  
最后更新：2026-06-01  
目标版本：v0.92

## 1. 背景

当前 DocForge 已经支持通过 `options.delay_seconds` 制造慢任务，通过 `scripts/submit_samples.py --repeat` 制造队列堆积。系统可以观察 Celery worker 分配和任务状态变化，但还缺少“有限资源被多个任务竞争”的业务约束。

v0.92 的目标是添加一个全局 PDF 导出额度，用于验证当“已提交任务数”大于“允许导出的 PDF 次数”时，API、Celery、数据库状态和 PDF 文件输出是否仍然保持一致。

## 2. 目标

- 所有 PDF 请求仍然可以创建 `jobs` 记录并进入 Celery 队列。
- worker 在真正生成 PDF 前抢占导出额度。
- 抢到额度的任务继续生成 PDF 并标记为 `succeeded`。
- 抢不到额度的任务标记为 `quota_exhausted`，不生成 PDF，不触发 Celery 重试。
- 没有配置额度记录时保持现有不限量行为，避免破坏当前开发体验。
- 表结构预留 `scope_type` 和 `scope_key`，方便 v0.93 扩展到模板级额度。

## 3. 非目标

- 不实现用户系统。
- 不实现模板持久化。
- 不做额度后台管理页面。
- 不实现正式业务计费、支付或审计流水。
- 不引入 Redis 分布式锁或 Python 进程内锁。
- 不改变 `/jobs` 和 `/designer/jobs` 的创建任务语义。

## 4. 设计方案

采用数据库原子扣减作为唯一并发控制点。

新增 `export_quotas` 表：

```text
id
scope_type
scope_key
total_count
remaining_count
claimed_count
created_at
updated_at
```

v0.92 只使用一条全局额度记录：

```text
scope_type = "global"
scope_key = "pdf_export"
```

worker 流程：

```text
收到 job_id
  -> 读取 jobs
  -> 原子更新 queued -> running
  -> 如果没有更新到行，说明任务已被其他 worker 抢走或状态已改变，跳过
  -> 尝试原子扣减全局额度
  -> 没有额度记录：按不限量继续执行
  -> 扣减成功：生成 PDF
  -> 扣减失败：标记 quota_exhausted，写入 error_message
```

PostgreSQL 并发扣减使用：

```sql
UPDATE export_quotas
SET remaining_count = remaining_count - 1,
    claimed_count = claimed_count + 1,
    updated_at = now()
WHERE scope_type = :scope_type
  AND scope_key = :scope_key
  AND remaining_count > 0
RETURNING id
```

SQLite 测试环境使用同一 SQLAlchemy update 语义，覆盖行为正确性；真正高并发扣减以 Docker PostgreSQL 验收为准。

## 5. API 影响

`JobStatus` 新增：

```text
quota_exhausted
```

`GET /jobs/{job_id}` 和 `GET /jobs` 会自然返回该状态。

`GET /jobs/{job_id}/download` 对 `quota_exhausted` 与其他未成功状态一样返回 409。

新增实验管理接口：

```text
GET /admin/export-quota/global
PUT /admin/export-quota/global
```

`GET` 在未配置额度时返回 `limited=false`，表示不限量。

`PUT` 接收：

```json
{"total_count": 10}
```

调用后会重置全局额度为 10，`remaining_count=10`，`claimed_count=0`。该接口用于压测前准备实验，不作为正式业务计费 API。

## 6. 错误处理

额度不足不是系统异常：

- job.status = `quota_exhausted`
- job.error_message = `PDF 导出额度已用尽`
- job.finished_at 写入当前时间
- Celery task 返回正常结果
- 不生成临时 PDF，也不写 `output_path`

如果 PDF 生成失败，仍沿用现有 `failed` 流程，并释放已预占的全局额度。该版本采用“预占 + 确认”语义：成功生成 PDF 才最终消耗导出额度。

## 7. 验收标准

基础兼容：

- 未配置额度记录时，现有任务仍可成功生成 PDF。

额度耗尽：

- 配置全局额度 `total_count=1, remaining_count=1`。
- 提交两个任务并执行 worker。
- 预期一个 `succeeded`，一个 `quota_exhausted`。
- 预期只生成一个 PDF。
- 预期额度记录 `remaining_count=0, claimed_count=1`。

高并发验收：

- Docker PostgreSQL + Redis + 多 worker。
- 配置全局额度小于提交任务数。
- 使用重复提交脚本提交大于 worker 数量的任务。
- 预期 `succeeded` 数量不超过额度，所有超额任务最终进入 `quota_exhausted`，无长期 `queued/running`。

已完成验证：

- `pytest -q`：66 passed。
- `alembic heads`：唯一 head 为 `20260527_0004`。
- `alembic current`：当前数据库版本为 `20260527_0004`。
- `git diff --check`：无空白格式问题。
- Docker 环境已验证额度小于任务数时，只生成额度内 PDF，其余任务进入 `quota_exhausted`。

## 8. 后续扩展到 v0.93

v0.93 可以复用 `export_quotas.scope_type/scope_key`：

- `scope_type = "template"`
- `scope_key = <template_id>`

用户系统和模板持久化只需要把 job 关联到用户与模板，再在 worker 中根据 job 计算额度 scope。扣减服务本身无需重写。

## 9. 失败风控补充

导出额度只表达“成功导出权益”或“模板库存”，不用于惩罚错误请求。为了避免用户反复提交错误 JSON 或反复触发 worker 失败浪费资源，增加独立失败窗口：

```text
10 分钟内同一客户端失败 5 次
-> 封禁 5 分钟
```

客户端识别规则：

```text
优先使用 X-Client-Key
没有时使用请求 IP
```

v0.92 没有用户系统，`X-Client-Key` 是临时用户标识。v0.93 接入用户后可替换为 `user_id`。

失败计数范围：

- `POST /jobs` 返回 400 或 422。
- `POST /designer/jobs` 返回 400 或 422。
- worker 阶段生成 PDF 失败，且 job 记录中存在 `client_key`。

不计入失败：

- `quota_exhausted`，因为这是库存不足，不是错误输入。
- 查询、下载、管理接口。
- 成功生成 PDF 后清空该客户端失败窗口。

该规则让“库存/导出额度”和“风控/失败封禁”各自独立，避免用用户权益去承担系统资源保护职责。

管理与观测接口：

```text
GET    /admin/failure-penalties
DELETE /admin/failure-penalties/{client_key}
GET    /admin/experiment-stats
```

压测脚本支持：

```text
--client-key  附加 X-Client-Key，模拟同一用户
--summary     输出 quota_exhausted、429、succeeded 等汇总
```
