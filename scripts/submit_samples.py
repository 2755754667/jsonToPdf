import argparse
from collections import Counter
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
    client_key: str | None = None
    user_key: str | None = None
    user_prefix: str | None = None
    user_count: int | None = None
    summary: bool = False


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


def post_json(
    api_url: str,
    endpoint: str,
    payload: dict[str, Any],
    http_client,
    timeout_seconds: float,
    client_key: str | None = None,
    user_key: str | None = None,
) -> dict[str, Any]:
    """向指定 API endpoint 提交 JSON, 并返回解析后的 JSON 响应。"""
    url = f"{api_url.rstrip('/')}{endpoint}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if client_key:
        headers["X-Client-Key"] = client_key
    if user_key:
        headers["X-User-Key"] = user_key
    request = Request(
        url,
        data=body,
        headers=headers,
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
    """轮询任务状态, 直到任务成功、失败、额度耗尽或等待超时。"""
    deadline = time.monotonic() + options.timeout_seconds
    while time.monotonic() <= deadline:
        job = get_json(api_url, f"/jobs/{job_id}", http_client, options.timeout_seconds)
        status = job.get("status")
        if status in {"succeeded", "failed", "quota_exhausted"}:
            message = job.get("error_message") or status
            return SubmitResult(file="", stage="completed", message=message, job_id=job_id, status=status)
        time.sleep(options.poll_interval)
    return SubmitResult(file="", stage="timeout", message="等待任务完成超时", job_id=job_id, status="timeout")


def submit_file(path: Path, options: SubmitOptions, http_client, user_key: str | None = None) -> SubmitResult:
    """提交单个 JSON 文件, 并把本地解析、API 错误和轮询结果归类。"""
    try:
        payload = load_json_file(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return SubmitResult(file=str(path), stage="parse_error", message=str(exc))

    try:
        created = post_json(
            options.api_url,
            "/jobs",
            payload,
            http_client,
            options.timeout_seconds,
            options.client_key,
            user_key,
        )
    except HTTPError as exc:
        return SubmitResult(file=str(path), stage="api_error", message=_http_error_message(exc), status=str(exc.code))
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
    submission_index = 0
    for _ in range(max(options.repeat, 1)):
        for path in paths:
            results.append(submit_file(path, options, client, _submission_user_key(options, submission_index)))
            submission_index += 1
    return results


def _submission_user_key(options: SubmitOptions, submission_index: int) -> str | None:
    """Return the X-User-Key for one submission, supporting fixed or rotating users."""
    if options.user_key:
        return options.user_key
    if options.user_prefix and options.user_count:
        return f"{options.user_prefix}-{submission_index % options.user_count + 1}"
    return None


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


def summarize_results(results: list[SubmitResult]) -> dict[str, Any]:
    """汇总批量提交结果, 便于观察 quota_exhausted、429 等压测信号。"""
    stages = Counter(result.stage for result in results)
    statuses = Counter(result.status for result in results if result.status)
    return {
        "total": len(results),
        "stages": dict(sorted(stages.items())),
        "statuses": dict(sorted(statuses.items())),
    }


def print_summary(results: list[SubmitResult]) -> None:
    """打印一行汇总 JSON。"""
    print(json.dumps({"summary": summarize_results(results)}, ensure_ascii=False))


def _http_error_message(exc: HTTPError) -> str:
    """从 HTTPError 中尽量提取 API 响应体, 方便定位 429/422 等错误。"""
    detail = ""
    try:
        raw_body = exc.read()
    except Exception:
        raw_body = b""
    if raw_body:
        try:
            body = json.loads(raw_body.decode("utf-8"))
            if isinstance(body, dict) and body.get("detail") is not None:
                detail = f": {body['detail']}"
        except (UnicodeDecodeError, json.JSONDecodeError):
            detail = f": {raw_body.decode('utf-8', errors='replace')}"
    return f"HTTP {exc.code}: {exc.reason}{detail}"


def parse_args() -> SubmitOptions:
    """解析命令行参数并转换为提交选项。"""
    parser = argparse.ArgumentParser(description="批量提交 DocForge JSON 样例文件。")
    parser.add_argument("directory", type=Path, help="包含 JSON 请求体的目录。")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="DocForge API 地址。")
    parser.add_argument("--pattern", default="*.json", help="文件匹配模式, 默认 *.json。")
    parser.add_argument("--repeat", type=int, default=1, help="重复提交匹配文件的轮数, 默认 1。")
    parser.add_argument("--wait", action="store_true", help="提交后轮询任务直到 succeeded、failed、quota_exhausted 或超时。")
    parser.add_argument("--poll-interval", type=float, default=1, help="轮询间隔秒数。")
    parser.add_argument("--timeout-seconds", type=float, default=120, help="单个请求和等待任务的超时时间。")
    parser.add_argument("--client-key", default=None, help="为每次提交附加 X-Client-Key, 用于模拟同一用户。")
    parser.add_argument("--user-key", default=None, help="为每次提交附加 X-User-Key, 用于模拟 v0.93 用户。")
    parser.add_argument("--user-prefix", default=None, help="按提交序号轮换生成 X-User-Key, 例如 quota-user-1。")
    parser.add_argument("--user-count", type=int, default=None, help="与 --user-prefix 配合使用的轮换用户数量。")
    parser.add_argument("--summary", action="store_true", help="在逐行结果后额外输出一行汇总 JSON。")
    args = parser.parse_args()
    if args.user_key and args.user_prefix:
        parser.error("--user-key 不能和 --user-prefix 同时使用")
    if args.user_count is not None and args.user_count < 1:
        parser.error("--user-count 必须大于等于 1")
    if args.user_count is not None and not args.user_prefix:
        parser.error("--user-count 需要配合 --user-prefix 使用")
    if args.user_prefix and args.user_count is None:
        parser.error("--user-prefix 需要配合 --user-count 使用")
    return SubmitOptions(
        directory=args.directory,
        api_url=args.api_url,
        pattern=args.pattern,
        repeat=max(args.repeat, 1),
        wait=args.wait,
        poll_interval=args.poll_interval,
        timeout_seconds=args.timeout_seconds,
        client_key=args.client_key,
        user_key=args.user_key,
        user_prefix=args.user_prefix,
        user_count=args.user_count,
        summary=args.summary,
    )


def main() -> None:
    """命令行入口：批量提交目录内的 JSON 文件并打印结果。"""
    options = parse_args()
    results = submit_directory(options)
    print_results(results)
    if options.summary:
        print_summary(results)


if __name__ == "__main__":
    main()
