import json
from pathlib import Path
from urllib.error import HTTPError
from io import BytesIO

from scripts.submit_samples import SubmitOptions
from scripts.submit_samples import summarize_results
from scripts.submit_samples import submit_directory


class FakeResponse:
    def __init__(self, payload: dict):
        """保存伪造响应内容，用于模拟 urllib 返回值。"""
        self.payload = payload

    def __enter__(self):
        """支持 with 语句进入响应上下文。"""
        return self

    def __exit__(self, exc_type, exc, traceback):
        """支持 with 语句退出响应上下文。"""
        return False

    def read(self) -> bytes:
        """返回 JSON 编码后的响应体字节。"""
        return json.dumps(self.payload).encode("utf-8")


class FakeHttpClient:
    def __init__(self):
        """初始化伪 HTTP 客户端并记录收到的请求。"""
        self.requests = []

    def urlopen(self, request, timeout):
        """模拟 API 调用，遇到 unknown 模板时抛出 HTTPError。"""
        self.requests.append((request, timeout))
        body = json.loads(request.data.decode("utf-8"))
        if body.get("template_name") == "not_exists":
            raise HTTPError(request.full_url, 400, "Bad Request", {}, None)
        return FakeResponse(
            {
                "id": f"job-{len(self.requests)}",
                "status": "queued",
                "template_name": body["template_name"],
            }
        )


class FakePollingHttpClient(FakeHttpClient):
    def urlopen(self, request, timeout):
        self.requests.append((request, timeout))
        if request.get_method() == "GET":
            return FakeResponse(
                {
                    "id": request.full_url.rsplit("/", 1)[-1],
                    "status": "quota_exhausted",
                    "error_message": "PDF 导出额度已用尽",
                }
            )
        return FakeResponse({"id": "job-quota", "status": "queued", "template_name": "resume"})


class FakeBlockedHttpClient(FakeHttpClient):
    def urlopen(self, request, timeout):
        self.requests.append((request, timeout))
        body = BytesIO(json.dumps({"detail": "失败次数过多，请稍后再试"}).encode("utf-8"))
        raise HTTPError(request.full_url, 429, "Too Many Requests", {}, body)


def test_submit_directory_reports_success_parse_error_and_api_error(tmp_path):
    """验证批量提交入口能区分成功、本地 JSON 错误和 API 错误。"""
    valid_file = tmp_path / "valid.json"
    bad_json_file = tmp_path / "bad-json.json"
    api_error_file = tmp_path / "api-error.json"
    valid_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    bad_json_file.write_text('{"template_name":"resume"', encoding="utf-8")
    api_error_file.write_text(
        json.dumps({"template_name": "not_exists", "data": {}}),
        encoding="utf-8",
    )
    client = FakeHttpClient()

    results = submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=False),
        http_client=client,
    )

    statuses = {Path(result.file).name: result.stage for result in results}
    assert statuses == {
        "api-error.json": "api_error",
        "bad-json.json": "parse_error",
        "valid.json": "submitted",
    }
    assert len(client.requests) == 2


def test_submit_directory_repeats_matching_files(tmp_path):
    """验证 repeat 会把匹配到的 JSON 文件重复提交多轮。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakeHttpClient()

    results = submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=False, repeat=3),
        http_client=client,
    )

    assert [result.stage for result in results] == ["submitted", "submitted", "submitted"]
    assert [result.job_id for result in results] == ["job-1", "job-2", "job-3"]
    assert len(client.requests) == 3


def test_submit_directory_sends_client_key_header(tmp_path):
    """验证压测脚本可为请求附带 X-Client-Key。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakeHttpClient()

    submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=False, client_key="load-user"),
        http_client=client,
    )

    request, _ = client.requests[0]
    assert request.headers["X-client-key"] == "load-user"


def test_submit_directory_sends_user_key_header(tmp_path):
    """验证压测脚本可为请求附带 X-User-Key。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakeHttpClient()

    submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=False, user_key="alice"),
        http_client=client,
    )

    request, _ = client.requests[0]
    assert request.headers["X-user-key"] == "alice"


def test_submit_directory_rotates_user_prefix(tmp_path):
    """验证压测脚本可按用户前缀轮换 X-User-Key。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakeHttpClient()

    submit_directory(
        SubmitOptions(
            directory=tmp_path,
            api_url="http://example.test",
            wait=False,
            repeat=3,
            user_prefix="load-user",
            user_count=2,
        ),
        http_client=client,
    )

    assert [request.headers["X-user-key"] for request, _ in client.requests] == [
        "load-user-1",
        "load-user-2",
        "load-user-1",
    ]


def test_submit_directory_wait_treats_quota_exhausted_as_completed(tmp_path):
    """验证等待模式会把 quota_exhausted 当作终态, 不会一直轮询到超时。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakePollingHttpClient()

    results = submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=True),
        http_client=client,
    )

    assert results[0].stage == "completed"
    assert results[0].status == "quota_exhausted"
    assert results[0].message == "PDF 导出额度已用尽"


def test_submit_directory_reports_429_response_detail(tmp_path):
    """验证 API 429 响应会在脚本结果中显示响应体 detail。"""
    sample_file = tmp_path / "valid.json"
    sample_file.write_text(
        json.dumps({"template_name": "resume", "data": {"profile": {"name": "Alice"}}}),
        encoding="utf-8",
    )
    client = FakeBlockedHttpClient()

    results = submit_directory(
        SubmitOptions(directory=tmp_path, api_url="http://example.test", wait=False),
        http_client=client,
    )

    assert results[0].stage == "api_error"
    assert results[0].status == "429"
    assert "失败次数过多" in results[0].message


def test_summarize_results_counts_terminal_statuses_and_http_errors():
    """验证汇总会统计 succeeded、quota_exhausted 和 429 等压测关键信号。"""
    summary = summarize_results(
        [
            type("Result", (), {"stage": "completed", "status": "succeeded"})(),
            type("Result", (), {"stage": "completed", "status": "quota_exhausted"})(),
            type("Result", (), {"stage": "api_error", "status": "429"})(),
        ]
    )

    assert summary["total"] == 3
    assert summary["stages"]["completed"] == 2
    assert summary["statuses"]["succeeded"] == 1
    assert summary["statuses"]["quota_exhausted"] == 1
    assert summary["statuses"]["429"] == 1
