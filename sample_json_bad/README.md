# 坏数据样例

这个目录用于测试 API、脚本和 Agent 的错误处理能力。

- `unknown-template.json`：合法 JSON，但模板不存在，预期 API 返回 `400`。
- `missing-template-name.json`：缺少必填字段，预期 API 返回 `422`。
- `invalid-data-type.json`：`data` 不是对象，预期 API 返回 `422`。
- `forced-worker-failure.json`：任务可创建，但 worker 会强制失败，预期最终状态为 `failed`。
- `malformed-json.json`：故意损坏的 JSON，预期客户端读取阶段就失败。
