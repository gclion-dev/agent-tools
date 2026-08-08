"""OpenCode webfetch harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/webfetch.ts
  packages/opencode/src/tool/webfetch.ts
"""

from __future__ import annotations

import argparse
import html
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from common import die, print_result

TOOL_NAME = "webfetch"
DEFAULT_TIMEOUT_SECONDS = 30
MAX_TIMEOUT_SECONDS = 120
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)

DESCRIPTION = (
    "抓取 HTTP/HTTPS URL 的内容，并以 text / markdown / html 返回。"
    "默认格式为 markdown。"
    "这是只读工具；有更专用的工具时优先用专用工具。"
)


@dataclass
class WebFetchOutput:
    url: str
    content_type: str
    format: str
    output: str

    def model_text(self) -> str:
        return self.output


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "要抓取的 HTTP/HTTPS URL"},
                "format": {
                    "type": "string",
                    "enum": ["text", "markdown", "html"],
                    "description": "返回格式，默认 markdown",
                },
                "timeout": {
                    "type": "number",
                    "description": f"超时秒数（最大 {MAX_TIMEOUT_SECONDS}）",
                },
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    }


def _accept(format_name: str) -> str:
    if format_name == "text":
        return "text/plain;q=1.0, text/markdown;q=0.9, text/html;q=0.8, */*;q=0.1"
    if format_name == "html":
        return "text/html;q=1.0, application/xhtml+xml;q=0.9, text/plain;q=0.8, */*;q=0.1"
    return "text/markdown;q=1.0, text/plain;q=0.8, text/html;q=0.7, */*;q=0.1"


def _html_to_text(raw: str) -> str:
    no_script = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", raw)
    text = re.sub(r"(?s)<[^>]+>", "\n", no_script)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _html_to_markdown(raw: str) -> str:
    # 轻量近似：保留标题/链接/段落，不做完整 turndown。
    content = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", raw)
    content = re.sub(
        r'(?is)<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        lambda m: f"[{_html_to_text(m.group(2))}]({m.group(1)})",
        content,
    )
    for level in range(1, 7):
        content = re.sub(
            rf"(?is)<h{level}[^>]*>(.*?)</h{level}>",
            lambda m, lv=level: "\n" + "#" * lv + " " + _html_to_text(m.group(1)) + "\n",
            content,
        )
    content = re.sub(r"(?is)<br\s*/?>", "\n", content)
    content = re.sub(r"(?is)<p[^>]*>", "\n", content)
    return _html_to_text(content)


def execute(
    url: str,
    *,
    format: str = "markdown",
    timeout: float | None = None,
) -> WebFetchOutput:
    """执行一次 webfetch 调用。"""
    if not url or not url.strip():
        raise ValueError("url 为必填项")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("仅支持 http:// 或 https:// URL")
    if format not in {"text", "markdown", "html"}:
        raise ValueError("format 必须是 text / markdown / html")
    seconds = DEFAULT_TIMEOUT_SECONDS if timeout is None else float(timeout)
    if seconds <= 0 or seconds > MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout 必须在 (0, {MAX_TIMEOUT_SECONDS}] 秒内")

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": _accept(format),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=seconds) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            content_type = response.headers.get_content_type() or "application/octet-stream"
            final_url = response.geturl()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}：无法抓取 {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络错误：{exc.reason}") from exc

    truncated = len(raw) > MAX_RESPONSE_BYTES
    raw = raw[:MAX_RESPONSE_BYTES]
    text = raw.decode("utf-8", errors="replace")

    if format == "html":
        body = text
    elif "html" in content_type and format == "markdown":
        body = _html_to_markdown(text)
    elif "html" in content_type and format == "text":
        body = _html_to_text(text)
    else:
        body = text

    if truncated:
        body += "\n\n[响应体已达到 5MiB 上限，已被截断]"
    if not body.strip():
        body = "（无内容）"

    return WebFetchOutput(url=final_url, content_type=content_type, format=format, output=body)


def execute_from_args(args: dict[str, Any]) -> WebFetchOutput:
    return execute(
        url=str(args["url"]),
        format=str(args.get("format") or "markdown"),
        timeout=args.get("timeout"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="webfetch_tool", description="OpenCode webfetch 工具的 Python 移植版")
    parser.add_argument("url", nargs="?", help="目标 URL")
    parser.add_argument("--format", choices=["text", "markdown", "html"], default="markdown", help="返回格式")
    parser.add_argument("--timeout", type=float, help=f"超时秒数（默认 {DEFAULT_TIMEOUT_SECONDS}）")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.url:
        parser.error("除非使用 --schema，否则必须提供 url")
    try:
        result = execute(args.url, format=args.format, timeout=args.timeout)
    except (ValueError, RuntimeError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
