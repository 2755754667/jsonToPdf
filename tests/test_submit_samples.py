import json
from pathlib import Path
from urllib.error import HTTPError

from scripts.submit_samples import SubmitOptions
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
