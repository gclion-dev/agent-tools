"""OpenCode grep harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/grep.ts
  packages/opencode/src/tool/grep.ts

说明：真实实现走 ripgrep；本移植用 Python 正则 + 目录遍历近似。
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from common import die, print_result, resolve_path

TOOL_NAME = "grep"
DEFAULT_LIMIT = 100
SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "build", ".turbo", "coverage"}

DESCRIPTION = (
    "在工作区内按正则搜索文件内容。"
    "可用 path 缩小搜索范围，用 include 按 glob 过滤文件，用 limit 限制匹配条数。"
    "返回文件路径、行号与行预览。"
)


@dataclass
class GrepMatch:
    path: str
    line: int
    text: str


@dataclass
class GrepOutput:
    matches: list[GrepMatch] = field(default_factory=list)
    truncated: bool = False
    limit: int = DEFAULT_LIMIT

    def model_text(self) -> str:
        if not self.matches:
            return "未找到匹配"
        lines = [f"找到 {len(self.matches)} 处匹配"]
        current = ""
        for match in self.matches:
            if current != match.path:
                if current:
                    lines.append("")
                current = match.path
                lines.append(f"{match.path}:")
            lines.append(f"  第 {match.line} 行: {match.text}")
        if self.truncated:
            lines.append("")
            lines.append(f"[结果已截断到 {self.limit} 条，可缩小 path/include 或提高 limit]")
        return "\n".join(lines)


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "要搜索的正则表达式"},
                "path": {
                    "type": "string",
                    "description": "搜索目录，默认当前工作区",
                },
                "include": {
                    "type": "string",
                    "description": '文件过滤 glob，例如 "*.ts" 或 "*.{ts,tsx}"',
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": f"最大匹配数（默认 {DEFAULT_LIMIT}）",
                },
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    }


def _expand_include(include: str | None) -> list[str] | None:
    if not include:
        return None
    # 支持极简的 *.{ts,tsx}
    if include.startswith("*.{") and include.endswith("}"):
        body = include[3:-1]
        return [f"*.{part.strip()}" for part in body.split(",") if part.strip()]
    return [include]


def _match_include(name: str, patterns: list[str] | None) -> bool:
    if not patterns:
        return True
    return any(fnmatch(name, pattern) for pattern in patterns)


def execute(
    pattern: str,
    *,
    path: str | None = None,
    include: str | None = None,
    limit: int | None = None,
    location: str | Path | None = None,
) -> GrepOutput:
    """执行一次 grep 调用。"""
    if not pattern:
        raise ValueError("pattern 为必填项")
    root = Path(location or Path.cwd()).resolve()
    target = resolve_path(root, path or ".")
    if not target.exists():
        raise FileNotFoundError(f"路径不存在：{target}")
    search_root = target if target.is_dir() else target.parent
    file_filter = target if target.is_file() else None
    max_hits = limit or DEFAULT_LIMIT
    regex = re.compile(pattern)
    includes = _expand_include(include)

    matches: list[GrepMatch] = []
    truncated = False
    for file in search_root.rglob("*"):
        if any(part in SKIP_DIRS for part in file.parts):
            continue
        if not file.is_file():
            continue
        if file_filter and file != file_filter:
            continue
        if not _match_include(file.name, includes):
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for index, line in enumerate(text.splitlines(), start=1):
            if regex.search(line):
                matches.append(GrepMatch(path=str(file), line=index, text=line[:300]))
                if len(matches) >= max_hits:
                    return GrepOutput(matches=matches, truncated=True, limit=max_hits)
    return GrepOutput(matches=matches, truncated=False, limit=max_hits)


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> GrepOutput:
    return execute(
        pattern=str(args["pattern"]),
        path=args.get("path"),
        include=args.get("include"),
        limit=args.get("limit"),
        location=location,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grep_tool", description="OpenCode grep 工具的 Python 移植版")
    parser.add_argument("pattern", nargs="?", help="正则表达式")
    parser.add_argument("--path", help="搜索目录")
    parser.add_argument("--include", help="文件 glob 过滤")
    parser.add_argument("--limit", type=int, help=f"最大匹配数（默认 {DEFAULT_LIMIT}）")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区根目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.pattern:
        parser.error("除非使用 --schema，否则必须提供 pattern")
    try:
        result = execute(
            args.pattern,
            path=args.path,
            include=args.include,
            limit=args.limit,
            location=args.location,
        )
    except (ValueError, FileNotFoundError, re.error, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
