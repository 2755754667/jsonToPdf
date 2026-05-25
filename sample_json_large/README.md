# 超大重复数据样例

这个目录由 `scripts/generate_experiment_samples.py` 生成，用于压测 PDF 渲染、队列堆积和 worker 并发。

生成命令：

```powershell
.\.venv\Scripts\python.exe .\scripts\generate_experiment_samples.py
```

建议先用 1 个 worker 提交少量任务，再逐步增加数量和 worker 数量。
