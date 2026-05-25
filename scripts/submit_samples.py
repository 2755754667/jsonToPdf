import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import time


@dataclass
class SubmitOptions:
    directory: Path
    api_url: str = "http://127.0.0.1:8000"
    pattern: str = "*.json"
    repeat: int = 1
    wait: bool = False
    poll_interval: float = 1
    timeout_seconds: float = 120


@dataclass
class SubmitResult:
    file: str
    stage: str
    message: str
    job_id: str | None = None
    status: str | None = None


class UrllibHttpClient:
    def urlopen(self, request, timeout):
        """包装标准库 urlopen, 便于测试时替换 HTTP 客户端。"""
        return urlopen(request, timeout=timeout)


def load_json_file(path: Path) -> dict[str, Any]:
    """按 UTF-8 读取 JSON 文件, 并要求顶层必须是对象。"""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("JSON 顶层必须是对象")
    return payload


def post_json(api_url: str, endpoint: str, payload: dict[str, Any], http_client, timeout_seconds: float) -> dict[str, Any]:
    """向指定 API endpoint 提交 JSON, 并返回解析后的 JSON 响应。"""
    url = f"{api_url.rstrip('/')}{endpoint}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with http_client.urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def get_json(api_url: str, endpoint: str, http_client, timeout_seconds: float) -> dict[str, Any]:
    """向指定 API endpoint 发起 GET 请求, 并返回解析后的 JSON 响应。"""
    url = f"{api_url.rstrip('/')}{endpoint}"
    request = Request(url, method="GET")
    with http_client.urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_for_job(api_url: str, job_id: str, options: SubmitOptions, http_client) -> SubmitResult:
    """轮询任务状态, 直到任务成功、失败或等待超时。"""
    deadline = time.monotonic() + options.timeout_seconds
    while time.monotonic() <= deadline:
        job = get_json(api_url, f"/jobs/{job_id}", http_client, options.timeout_seconds)
        status = job.get("status")
        if status in {"succeeded", "failed"}:
            message = job.get("error_message") or status
            return SubmitResult(file="", stage="completed", message=message, job_id=job_id, status=status)
        time.sleep(options.poll_interval)
    return SubmitResult(file="", stage="timeout", message="等待任务完成超时", job_id=job_id, status="timeout")


def submit_file(path: Path, options: SubmitOptions, http_client) -> SubmitResult:
    """提交单个 JSON 文件, 并把本地解析、API 错误和轮询结果归类。"""
    try:
        payload = load_json_file(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return SubmitResult(file=str(path), stage="parse_error", message=str(exc))

    try:
        created = post_json(options.api_url, "/jobs", payload, http_client, options.timeout_seconds)
    except HTTPError as exc:
        return SubmitResult(file=str(path), stage="api_error", message=f"HTTP {exc.code}: {exc.reason}")
    except URLError as exc:
        return SubmitResult(file=str(path), stage="network_error", message=str(exc.reason))

    job_id = created.get("id")
    if not options.wait or not job_id:
        return SubmitResult(
            file=str(path),
            stage="submitted",
            message="任务已提交",
            job_id=job_id,
            status=created.get("status"),
        )

    waited = wait_for_job(options.api_url, job_id, options, http_client)
    waited.file = str(path)
    return waited


def submit_directory(options: SubmitOptions, http_client=None) -> list[SubmitResult]:
    """按文件名排序批量提交目录内 JSON 文件, 并返回每个文件的处理结果。"""
    client = http_client or UrllibHttpClient()
    paths = [path for path in sorted(options.directory.glob(options.pattern)) if path.is_file()]
    results = []
    for _ in range(max(options.repeat, 1)):
        results.extend(submit_file(path, options, client) for path in paths)
    return results


def print_results(results: list[SubmitResult]) -> None:
    """把批量提交结果打印为便于 PowerShell 阅读的逐行摘要。"""
    for result in results:
        print(
            json.dumps(
                {
                    "file": result.file,
                    "stage": result.stage,
                    "job_id": result.job_id,
                    "status": result.status,
                    "message": result.message,
                },
                ensure_ascii=False,
            )
        )


def parse_args() -> SubmitOptions:
    """解析命令行参数并转换为提交选项。"""
    parser = argparse.ArgumentParser(description="批量提交 DocForge JSON 样例文件。")
    parser.add_argument("directory", type=Path, help="包含 JSON 请求体的目录。")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="DocForge API 地址。")
    parser.add_argument("--pattern", default="*.json", help="文件匹配模式, 默认 *.json。")
    parser.add_argument("--repeat", type=int, default=1, help="重复提交匹配文件的轮数, 默认 1。")
    parser.add_argument("--wait", action="store_true", help="提交后轮询任务直到 succeeded、failed 或超时。")
    parser.add_argument("--poll-interval", type=float, default=1, help="轮询间隔秒数。")
    parser.add_argument("--timeout-seconds", type=float, default=120, help="单个请求和等待任务的超时时间。")
    args = parser.parse_args()
    return SubmitOptions(
        directory=args.directory,
        api_url=args.api_url,
        pattern=args.pattern,
        repeat=max(args.repeat, 1),
        wait=args.wait,
        poll_interval=args.poll_interval,
        timeout_seconds=args.timeout_seconds,
    )


def main() -> None:
    """命令行入口：批量提交目录内的 JSON 文件并打印结果。"""
    print_results(submit_directory(parse_args()))


if __name__ == "__main__":
    main()
