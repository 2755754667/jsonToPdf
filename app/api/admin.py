from fastapi import APIRouter
from fastapi.responses import HTMLResponse


router = APIRouter()


@router.get("/admin/jobs", response_class=HTMLResponse)
def jobs_admin_page():
    """返回一个轻量任务管理页面，用于浏览、筛选和批量清理 PDF。"""
    return HTMLResponse(ADMIN_HTML)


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
