from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import ExportQuotaConfigureRequest, ExportQuotaResponse
from app.api.schemas import ExperimentStatsResponse
from app.api.schemas import FailurePenaltyDeleteResponse
from app.api.schemas import FailurePenaltyListResponse
from app.db.models import ClientFailurePenalty, Job, JobStatus
from app.db.models import utc_now
from app.db.session import get_db
from app.services.export_quotas import export_quota_response
from app.services.export_quotas import get_global_export_quota
from app.services.export_quotas import set_global_export_quota


router = APIRouter()


@router.get("/admin/jobs", response_class=HTMLResponse)
def jobs_admin_page():
    """返回一个轻量任务管理页面，用于浏览、筛选和批量清理 PDF。"""
    return HTMLResponse(ADMIN_HTML)


@router.get("/admin/export-quota/global", response_model=ExportQuotaResponse)
def read_global_export_quota(db: Session = Depends(get_db)):
    """读取 v0.92 全局 PDF 导出额度；未配置时表示不限量。"""
    return export_quota_response(get_global_export_quota(db))


@router.put("/admin/export-quota/global", response_model=ExportQuotaResponse)
def configure_global_export_quota(payload: ExportQuotaConfigureRequest, db: Session = Depends(get_db)):
    """重置 v0.92 全局 PDF 导出额度，用于压测前设置可抢占次数。"""
    quota = set_global_export_quota(db, payload.total_count)
    return export_quota_response(quota)


@router.get("/admin/failure-penalties", response_model=FailurePenaltyListResponse)
def list_failure_penalties(db: Session = Depends(get_db)):
    """查看当前失败窗口与临时封禁记录。"""
    penalties = list(db.scalars(select(ClientFailurePenalty).order_by(ClientFailurePenalty.last_failure_at.desc())))
    items = [_failure_penalty_item(penalty) for penalty in penalties]
    return {
        "items": items,
        "total": len(items),
        "blocked_count": sum(1 for item in items if item["blocked"]),
    }


@router.delete("/admin/failure-penalties/{client_key}", response_model=FailurePenaltyDeleteResponse)
def delete_failure_penalty(client_key: str, db: Session = Depends(get_db)):
    """清除指定客户端的失败窗口，方便压测后恢复。"""
    penalty = db.get(ClientFailurePenalty, client_key)
    if penalty is None:
        return {"client_key": client_key, "deleted": False}
    db.delete(penalty)
    db.commit()
    return {"client_key": client_key, "deleted": True}


@router.get("/admin/experiment-stats", response_model=ExperimentStatsResponse)
def read_experiment_stats(db: Session = Depends(get_db)):
    """返回额度实验常用统计：job 状态、全局额度与失败封禁。"""
    job_counts = {status.value: 0 for status in JobStatus}
    rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    for status, count in rows:
        job_counts[status] = count

    penalties = list(db.scalars(select(ClientFailurePenalty)))
    blocked_count = sum(1 for penalty in penalties if _is_blocked(penalty.blocked_until))
    return {
        "jobs": job_counts,
        "export_quota": export_quota_response(get_global_export_quota(db)),
        "failure_penalties": {"total": len(penalties), "blocked": blocked_count},
    }


def _failure_penalty_item(penalty: ClientFailurePenalty) -> dict:
    return {
        "client_key": penalty.client_key,
        "failure_count": penalty.failure_count,
        "window_started_at": penalty.window_started_at,
        "last_failure_at": penalty.last_failure_at,
        "blocked_until": penalty.blocked_until,
        "blocked": _is_blocked(penalty.blocked_until),
    }


def _is_blocked(blocked_until: datetime | None) -> bool:
    if blocked_until is None:
        return False
    if blocked_until.tzinfo is None:
        blocked_until = blocked_until.replace(tzinfo=timezone.utc)
    return blocked_until > utc_now()


ADMIN_HTML = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>DocForge Jobs</title>
  <style>
    body { font-family: "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "Microsoft YaHei", "PingFang SC", "SimSun", Arial, sans-serif; margin: 24px; color: #172033; }
    h1 { margin-bottom: 16px; }
    .toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: end; margin-bottom: 16px; }
    label { display: grid; gap: 4px; font-size: 13px; }
    input, select, button { padding: 8px; border: 1px solid #9ca3af; border-radius: 4px; }
    button { cursor: pointer; background: #0f766e; color: white; border-color: #0f766e; }
    button.secondary { background: white; color: #172033; }
    table { width: 100%; border-collapse: collapse; font-size: 14px; }
    th, td { padding: 8px; border-bottom: 1px solid #d1d5db; text-align: left; }
    th { background: #f3f4f6; }
    .muted { color: #6b7280; }
    .status { font-weight: 700; }
  </style>
</head>
<body>
  <h1>DocForge 任务管理</h1>
  <div class="toolbar">
    <label>状态
      <select id="status">
        <option value="">全部</option>
        <option value="queued">queued</option>
        <option value="running">running</option>
        <option value="succeeded">succeeded</option>
        <option value="failed">failed</option>
        <option value="quota_exhausted">quota_exhausted</option>
      </select>
    </label>
    <label>模板名
      <input id="templateName" placeholder="invoice">
    </label>
    <label>文件状态
      <select id="fileState">
        <option value="active" selected>现存 PDF</option>
        <option value="deleted">已清理</option>
        <option value="empty">无输出</option>
        <option value="all">全部任务</option>
      </select>
    </label>
    <button onclick="loadJobs()">搜索</button>
    <button class="secondary" onclick="previewDelete()">预览删除</button>
    <button onclick="deleteSelected()">删除选中文件</button>
  </div>
  <p id="summary" class="muted"></p>
  <table>
    <thead>
      <tr>
        <th><input type="checkbox" onclick="toggleAll(this)"></th>
        <th>ID</th><th>模板</th><th>状态</th><th>文件</th><th>创建时间</th><th>完成时间</th>
      </tr>
    </thead>
    <tbody id="rows"></tbody>
  </table>
  <pre id="result"></pre>
  <script>
    async function loadJobs() {
      const params = new URLSearchParams();
      const status = document.getElementById('status').value;
      const templateName = document.getElementById('templateName').value.trim();
      const fileState = document.getElementById('fileState').value;
      if (status) params.set('status', status);
      if (templateName) params.set('template_name', templateName);
      if (fileState) params.set('file_state', fileState);
      const response = await fetch(`/jobs?${params.toString()}`);
      const data = await response.json();
      document.getElementById('summary').textContent = `共 ${data.total} 条任务`;
      document.getElementById('rows').innerHTML = data.items.map(job => `
        <tr>
          <td><input type="checkbox" value="${job.id}"></td>
          <td><code>${job.id}</code></td>
          <td>${job.template_name}</td>
          <td class="status">${job.status}</td>
          <td>${fileLabel(job)}</td>
          <td>${job.created_at ?? ''}</td>
          <td>${job.finished_at ?? ''}</td>
        </tr>`).join('');
    }
    function fileLabel(job) {
      if (job.output_deleted_at) return '已清理';
      if (job.file_exists) return '存在';
      if (!job.output_path) return '无输出';
      return '缺失';
    }
    function selectedIds() {
      return [...document.querySelectorAll('tbody input:checked')].map(input => input.value);
    }
    function toggleAll(source) {
      document.querySelectorAll('tbody input[type="checkbox"]').forEach(input => input.checked = source.checked);
    }
    async function sendDelete(dryRun) {
      const response = await fetch('/jobs/bulk-delete-files', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({job_ids: selectedIds(), dry_run: dryRun})
      });
      document.getElementById('result').textContent = JSON.stringify(await response.json(), null, 2);
      await loadJobs();
    }
    async function previewDelete() { await sendDelete(true); }
    async function deleteSelected() { await sendDelete(false); }
    loadJobs();
  </script>
</body>
</html>
"""
