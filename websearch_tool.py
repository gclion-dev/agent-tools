"""OpenCode websearch harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/websearch.ts
  packages/opencode/src/tool/websearch.ts
  packages/opencode/src/tool/mcp-websearch.ts

说明：本地通过 Exa / Parallel 的 MCP HTTP 接口搜索；
需配置 EXA_API_KEY 或 PARALLEL_API_KEY（及对应开关环境变量）。
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from common import die, print_result

TOOL_NAME = "websearch"
MAX_NUM_RESULTS = 20
MAX_CONTEXT_CHARACTERS = 50_000
DEFAULT_NUM_RESULTS = 8
EXA_URL = "https://mcp.exa.ai/mcp"
PARALLEL_URL = "https://search.parallel.ai/mcp"
NO_RESULTS = "未找到搜索结果，请换一个查询再试。"

DESCRIPTION = (
    f"使用会话本地的网页搜索提供方检索信息，适合知识截止日期之后的近况。"
    f"可选控制结果数量、livecrawl（fallback/preferred）、搜索类型（auto/fast/deep）"
    f"以及最大上下文字符数。当前年份是 {datetime.now().year}。"
)


@dataclass
class WebSearchOutput:
    provider: str
    query: str
    text: str

    def model_text(self) -> str:
        return self.text


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "网页搜索查询"},
                "numResults": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_NUM_RESULTS,
                    "description": f"返回结果数（默认 {DEFAULT_NUM_RESULTS}，最大 {MAX_NUM_RESULTS}）",
                },
                "livecrawl": {
                    "type": "string",
                    "enum": ["fallback", "preferred"],
                    "description": "实时抓取策略：fallback=缓存优先，preferred=优先实时抓取",
                },
                "type": {
                    "type": "string",
                    "enum": ["auto", "fast", "deep"],
                    "description": "搜索类型：auto 均衡，fast 更快，deep 更全面",
                },
                "contextMaxCharacters": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_CONTEXT_CHARACTERS,
                    "description": f"给模型用的上下文最大字符数（默认 10000，最大 {MAX_CONTEXT_CHARACTERS}）",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    }


def _truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _resolve_provider(explicit: str | None = None) -> tuple[str, str, dict[str, str]]:
    provider = explicit or os.environ.get("OPENCODE_WEBSEARCH_PROVIDER") or ""
    enable_exa = _truthy("OPENCODE_ENABLE_EXA") or _truthy("OPENCODE_EXPERIMENTAL_EXA") or _truthy("OPENCODE_EXPERIMENTAL")
    enable_parallel = _truthy("OPENCODE_ENABLE_PARALLEL") or _truthy("OPENCODE_EXPERIMENTAL_PARALLEL")
    exa_key = os.environ.get("EXA_API_KEY")
    parallel_key = os.environ.get("PARALLEL_API_KEY")

    if provider == "parallel" or (not provider and enable_parallel and parallel_key):
        if not parallel_key:
            raise RuntimeError("选用 parallel 提供方，但未设置 PARALLEL_API_KEY")
        return "parallel", PARALLEL_URL, {"x-api-key": parallel_key}
    if provider == "exa" or enable_exa or exa_key:
        url = f"{EXA_URL}?exaApiKey={urllib.parse.quote(exa_key)}" if exa_key else EXA_URL
        return "exa", url, {}
    raise RuntimeError(
        "未配置可用的网页搜索提供方。请设置 EXA_API_KEY（可选 OPENCODE_ENABLE_EXA=1）"
        "或 PARALLEL_API_KEY（可选 OPENCODE_ENABLE_PARALLEL=1）。"
    )


def _parse_mcp_body(body: str) -> str | None:
    trimmed = body.strip()
    if trimmed.startswith("{"):
        try:
            data = json.loads(trimmed)
            for item in data.get("result", {}).get("content", []):
                if item.get("type") == "text" and item.get("text"):
                    return item["text"]
        except json.JSONDecodeError:
            pass
    for line in body.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if not payload.startswith("{"):
            continue
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        for item in data.get("result", {}).get("content", []):
            if item.get("type") == "text" and item.get("text"):
                return item["text"]
    return None


def _mcp_call(url: str, tool: str, arguments: dict[str, Any], headers: dict[str, str], timeout: float = 25.0) -> str:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **headers,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"搜索请求失败 HTTP {exc.code}: {detail[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络错误：{exc.reason}") from exc

    text = _parse_mcp_body(body)
    if not text:
        return NO_RESULTS
    return text


def execute(
    query: str,
    *,
    num_results: int | None = None,
    livecrawl: str = "fallback",
    search_type: str = "auto",
    context_max_characters: int | None = None,
    provider: str | None = None,
) -> WebSearchOutput:
    """执行一次 websearch 调用。"""
    if not query or not query.strip():
        raise ValueError("query 为必填项")
    count = num_results or DEFAULT_NUM_RESULTS
    if count < 1 or count > MAX_NUM_RESULTS:
        raise ValueError(f"numResults 必须在 1..{MAX_NUM_RESULTS}")
    if livecrawl not in {"fallback", "preferred"}:
        raise ValueError("livecrawl 必须是 fallback 或 preferred")
    if search_type not in {"auto", "fast", "deep"}:
        raise ValueError("type 必须是 auto / fast / deep")

    name, url, headers = _resolve_provider(provider)
    if name == "parallel":
        text = _mcp_call(
            url,
            "web_search",
            {
                "objective": query,
                "search_queries": [query],
            },
            headers,
        )
    else:
        args: dict[str, Any] = {
            "query": query,
            "numResults": count,
            "livecrawl": livecrawl,
            "type": search_type,
        }
        if context_max_characters is not None:
            args["contextMaxCharacters"] = min(context_max_characters, MAX_CONTEXT_CHARACTERS)
        text = _mcp_call(url, "web_search_exa", args, headers)
    return WebSearchOutput(provider=name, query=query, text=text)


def execute_from_args(args: dict[str, Any]) -> WebSearchOutput:
    return execute(
        query=str(args["query"]),
        num_results=args.get("numResults"),
        livecrawl=str(args.get("livecrawl") or "fallback"),
        search_type=str(args.get("type") or "auto"),
        context_max_characters=args.get("contextMaxCharacters"),
        provider=args.get("provider"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="websearch_tool", description="OpenCode websearch 工具的 Python 移植版")
    parser.add_argument("query", nargs="?", help="搜索查询")
    parser.add_argument("--num-results", type=int, help=f"结果数（默认 {DEFAULT_NUM_RESULTS}）")
    parser.add_argument("--livecrawl", choices=["fallback", "preferred"], default="fallback")
    parser.add_argument("--type", choices=["auto", "fast", "deep"], default="auto")
    parser.add_argument("--context-max-characters", type=int)
    parser.add_argument("--provider", choices=["exa", "parallel"], help="强制指定提供方")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.query:
        parser.error("除非使用 --schema，否则必须提供 query")
    try:
        result = execute(
            args.query,
            num_results=args.num_results,
            livecrawl=args.livecrawl,
            search_type=args.type,
            context_max_characters=args.context_max_characters,
            provider=args.provider,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
