# v0.93 用户与模板级导出额度设计

状态：已实现，已通过本地测试与 Docker smoke 验证  
日期：2026-06-01  
目标版本：v0.93

## 1. 背景

v0.92 已经实现全局 PDF 导出额度，并验证了 Celery worker 在任务数大于额度时可以稳定抢占有限资源：成功抢到额度的任务生成 PDF，额度不足的任务进入 `quota_exhausted`。

v0.93 的目标是把这个实验从“全局额度”推进到更接近真实业务的“模板库存”模型：例如 `resume` 简历模板一共只能导出 5 次，多个用户同时提交简历导出任务时，所有用户共同竞争这 5 次额度。这个版本重点验证用户维度、模板维度和 worker 并发抢额度之间的数据一致性。

## 2. 设计假设

- v0.93 只做轻量用户系统，不做密码登录、JWT、OAuth、RBAC 或生产级认证。
- 用户身份通过 `X-User-Key` 请求头模拟；没有该请求头时保持现有匿名调用能力。
- 模板级额度优先服务内置模板，例如 `resume`、`invoice`、`report`、`proposal`、`product_catalog`。
- 动态设计器任务 `__design__` 可以映射到特殊模板记录，但 v0.93 不做每份设计 JSON 的独立额度。
- v0.92 的全局额度继续保留，作为没有配置模板额度时的兼容 fallback。
- 导出额度仍采用“预占 + 确认”语义：PDF 成功才最终消耗额度，PDF 生成失败会释放已预占额度。

## 3. 目标

- 增加 `users` 表，用于记录压测中的用户身份。
- 增加 `pdf_templates` 表，把现有模板名持久化为可管理的模板记录。
- `jobs` 记录关联 `user_id` 和 `template_id`，并记录本次任务使用的额度 scope。
- 支持为单个模板设置导出额度，例如 `resume` 模板总额度为 5。
- 多个用户同时提交同一模板任务时，共享同一个模板额度。
- 当模板额度耗尽时，任务进入 `quota_exhausted`，不生成 PDF，不计入失败封禁。
- 当模板未配置额度时，继续走 v0.92 全局额度；全局额度也未配置时保持不限量。
- 批量提交脚本支持模拟多个用户并发请求。
- 管理接口可以查看用户、模板、模板额度和实验统计。

## 4. 非目标

- 不实现生产级登录注册流程。
- 不实现用户密码、会话、token、权限角色。
- 不实现支付、订单、退款、账单流水。
- 不实现每个用户自己的个人导出次数。
- 不实现模板设计 JSON 的数据库持久化和版本管理。
- 不改变现有 `/jobs` 和 `/designer/jobs` 的基本提交语义。
- 不引入 Redis 分布式锁或 Python 进程内锁。

## 5. 核心概念

### 5.1 用户

用户是压测中的身份维度。调用方可以传：

```text
X-User-Key: user-001
```

系统会把它规范化为一条 `users` 记录。后续该用户提交的 job 会写入 `jobs.user_id`。

没有 `X-User-Key` 时：

- 不强制报错。
- `jobs.user_id` 为空。
- 失败封禁继续使用 v0.92 的 `X-Client-Key` 或 IP fallback。
- 模板额度仍然生效，因为额度属于模板，不属于用户。

### 5.2 模板

v0.93 新增 `pdf_templates` 表，把当前白名单模板持久化：

```text
invoice
report
resume
proposal
product_catalog
__design__
```

模板记录用于给 job 绑定稳定的 `template_id`，也用于管理模板级额度。

### 5.3 模板级额度

模板额度复用 v0.92 的 `export_quotas` 表：

```text
scope_type = "template"
scope_key = <pdf_templates.id>
```

例如 `resume` 模板设置总额度 5 后，不管有多少用户提交 `resume` job，worker 都会竞争同一条 `export_quotas` 记录。

## 6. 数据模型

### 6.1 users

```text
id
user_key
display_name
created_at
updated_at
```

约束：

- `user_key` 唯一。
- `user_key` 由 `X-User-Key` 规范化后生成，最长 180 字符。
- `display_name` v0.93 可为空，主要为后续管理页面预留。

### 6.2 pdf_templates

```text
id
template_name
display_name
template_type
active
created_at
updated_at
```

约束：

- `template_name` 唯一。
- `template_type` 使用字符串，v0.93 取值为 `built_in` 或 `designer`。
- 内置模板通过迁移或启动脚本 seed。

### 6.3 jobs 增量字段

```text
user_id
template_id
quota_scope_type
quota_scope_key
```

说明：

- `user_id` 为空表示匿名任务。
- `template_id` 为空只允许兼容历史数据；新任务应尽量写入。
- `quota_scope_type/quota_scope_key` 保存 job 创建时计算出的额度作用域，worker 不需要重新猜测模板。
- 历史 job 不回填也不影响现有查询和下载。

### 6.4 export_quotas 复用

v0.92 全局额度：

```text
scope_type = "global"
scope_key = "pdf_export"
```

v0.93 模板额度：

```text
scope_type = "template"
scope_key = <template_id>
```

`claim_export_quota()` 和 `release_export_quota()` 继续作为唯一并发扣减点。

## 7. API 设计

### 7.1 用户身份

`POST /jobs` 和 `POST /designer/jobs` 新增可选请求头：

```text
X-User-Key: load-user-1
```

请求体不增加用户字段，避免把用户身份混入业务 JSON。

### 7.2 模板管理接口

```text
GET /admin/templates
GET /admin/templates/{template_name}
```

返回模板基础信息和对应额度摘要。

### 7.3 模板额度接口

```text
GET /admin/templates/{template_name}/export-quota
PUT /admin/templates/{template_name}/export-quota
```

`PUT` 请求：

```json
{"total_count": 5}
```

响应复用 `ExportQuotaResponse`，但 `scope_type` 为 `template`，`scope_key` 为模板 ID。

### 7.4 用户观测接口

```text
GET /admin/users
GET /admin/users/{user_key}/jobs
```

v0.93 只需要观测，不做用户管理后台。

### 7.5 实验统计接口

扩展 `GET /admin/experiment-stats`：

```json
{
  "jobs": {"succeeded": 5, "quota_exhausted": 15},
  "export_quota": {"limited": false},
  "template_quotas": [
    {
      "template_name": "resume",
      "limited": true,
      "total_count": 5,
      "remaining_count": 0,
      "claimed_count": 5
    }
  ],
  "users": {"total": 10},
  "failure_penalties": {"total": 0, "blocked": 0}
}
```

## 8. 任务创建流程

`POST /jobs`：

```text
接收请求
  -> 校验 template_name 是否在模板白名单
  -> 如果存在 X-User-Key，upsert users
  -> 获取或创建 pdf_templates 记录
  -> 计算 quota_scope_type="template", quota_scope_key=<template_id>
  -> 创建 jobs，写入 user_id/template_id/quota_scope
  -> 投递 Celery
```

`POST /designer/jobs`：

```text
接收请求
  -> 校验 design JSON
  -> 如果存在 X-User-Key，upsert users
  -> 获取或创建 "__design__" 模板记录
  -> 创建 jobs，写入 user_id/template_id/quota_scope
  -> 投递 Celery
```

## 9. Worker 抢额度流程

```text
收到 job_id
  -> 原子更新 queued -> running
  -> 根据 job.quota_scope_type/quota_scope_key 尝试模板额度
  -> 如果模板额度记录存在且 remaining_count > 0：扣减成功，继续生成 PDF
  -> 如果模板额度记录存在但 remaining_count = 0：标记 quota_exhausted
  -> 如果模板额度记录不存在：fallback 到 v0.92 全局额度
  -> 如果全局额度也未配置：不限量继续生成 PDF
  -> PDF 成功：确认消耗额度
  -> PDF 失败：释放已预占的模板额度或全局额度
```

额度不足的 `error_message`：

```text
PDF 导出额度已用尽
```

为了保持 API 简单，v0.93 暂不区分“全局额度耗尽”和“模板额度耗尽”的错误文案；管理统计接口可以区分具体 scope。

## 10. 失败封禁与用户关系

v0.93 调整失败封禁身份优先级：

```text
X-User-Key -> X-Client-Key -> request IP
```

这样多用户压测时，每个用户的错误请求会进入自己的失败窗口。模板额度耗尽仍不计入失败。

成功生成 PDF 后清空该用户或客户端的失败窗口，延续 v0.92 行为。

## 11. 批量压测脚本

`scripts/submit_samples.py` 新增：

```text
--user-key       为所有请求附加同一个 X-User-Key
--user-prefix    按序生成多个用户，例如 load-user-1
--user-count     与 --user-prefix 配合，按提交序号轮换用户
```

示例：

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

当 `resume` 模板额度为 5 时，预期 20 个任务里最多 5 个 `succeeded`，其余为 `quota_exhausted`。

## 12. 验收标准

基础兼容：

- 不传 `X-User-Key` 时，现有任务创建、worker 生成、下载流程不受影响。
- 未配置模板额度时，仍可使用 v0.92 全局额度。
- 模板额度和全局额度都未配置时，保持不限量。

用户关联：

- 传 `X-User-Key=user-a` 创建任务后，数据库存在对应用户。
- 任务记录写入 `user_id`。
- 管理接口能按用户查看任务。

模板额度：

- 为 `resume` 设置 `total_count=1`。
- 使用两个不同用户提交两个 `resume` 任务。
- 预期一个 `succeeded`，一个 `quota_exhausted`。
- 预期只生成一个 PDF。
- 预期 `resume` 模板额度 `remaining_count=0, claimed_count=1`。

失败释放：

- 为 `resume` 设置 `total_count=1`。
- 提交一个 `resume` 任务并强制 worker 失败。
- 预期 job 为 `failed`。
- 预期模板额度释放为 `remaining_count=1, claimed_count=0`。

高并发验收：

- Docker PostgreSQL + Redis + 多 worker。
- 为 `resume` 设置全局模板额度 5。
- 使用 10 个用户提交 20 个 `resume` 任务。
- 预期 `succeeded` 数量不超过 5。
- 预期超额任务全部进入 `quota_exhausted`。
- 预期无长期 `queued/running`。

## 13. 后续版本

v0.94 可以继续推进：

- 生产级认证和用户登录。
- 用户个人额度。
- 模板设计 JSON 持久化、版本管理和每份设计的独立额度。
- 正式订单、库存流水、审计日志。
- 超时任务租约和 running 任务恢复。
