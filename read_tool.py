"""OpenCode read harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/read.ts
  packages/opencode/src/tool/read.ts
"""

from __future__ import annotations

import argparse
import json
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import die, ensure_within_or_warn, print_result, resolve_path

TOOL_NAME = "read"
DEFAULT_LIMIT = 2000
SUPPORTED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/webp"}

DESCRIPTION = (
    "读取本地文件或目录。"
    "可按行偏移分页读取大型 UTF-8 文本，或列出目录条目。"
    "相对路径相对当前工作区解析；工作区内的绝对路径可用；"
    "真实 harness 中工作区外路径需要 external_directory 审批。"
)


@dataclass
class ReadOutput:
    kind: str
    path: str
    output: str
    truncated: bool = False
    mime: str | None = None
    warnings: list[str] = field(default_factory=list)

    def model_text(self) -> str:
        parts = [self.output]
        if self.warnings:
            parts.append("警告：\n" + "\n".join(f"- {item}" for item in self.warnings))
        return "\n\n".join(parts)


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "filePath": {
                    "type": "string",
                    "description": "要读取的文件或目录的绝对/相对路径",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "起始行号或目录条目偏移（从 1 开始）",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": f"最多读取的行数或目录条目数（默认 {DEFAULT_LIMIT}）",
                },
            },
            "required": ["filePath"],
            "additionalProperties": False,
        },
    }


def _read_text_page(path: Path, offset: int, limit: int) -> tuple[str, bool]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    start = max(offset - 1, 0)
    chunk = lines[start : start + limit]
    truncated = start + limit < len(lines)
    numbered = [f"{start + index + 1}: {line}" for index, line in enumerate(chunk)]
    body = "\n".join(numbered) if numbered else "（文件为空或偏移超出范围）"
    if truncated:
        body += f"\n\n[已截断：从第 {start + 1} 行起显示 {len(chunk)} 行，文件共 {len(lines)} 行]"
    return body, truncated


def _list_dir(path: Path, offset: int, limit: int) -> tuple[str, bool]:
    entries = sorted(path.iterdir(), key=lambda item: item.name.lower())
    start = max(offset - 1, 0)
    page = entries[start : start + limit]
    truncated = start + limit < len(entries)
    lines = []
    for item in page:
        mark = "dir" if item.is_dir() else "file"
        lines.append(f"[{mark}] {item.name}")
    body = "\n".join(lines) if lines else "（目录为空或偏移超出范围）"
    if truncated:
        body += f"\n\n[已截断：显示 {len(page)} 项，目录共 {len(entries)} 项]"
    return body, truncated


def execute(
    file_path: str,
    *,
    offset: int | None = None,
    limit: int | None = None,
    location: str | Path | None = None,
) -> ReadOutput:
    """执行一次 read 调用。"""
    if not file_path or not str(file_path).strip():
        raise ValueError("filePath 为必填项")
    root = Path(location or Path.cwd()).resolve()
    target = resolve_path(root, file_path)
    warnings: list[str] = []
    warn = ensure_within_or_warn(root, target)
    if warn:
        warnings.append(warn)
    if not target.exists():
        raise FileNotFoundError(f"路径不存在：{target}")

    start = offset or 1
    page = limit or DEFAULT_LIMIT
    if start < 1:
        raise ValueError("offset 必须 >= 1")
    if page < 1:
        raise ValueError("limit 必须 >= 1")

    if target.is_dir():
        body, truncated = _list_dir(target, start, page)
        return ReadOutput(kind="directory", path=str(target), output=body, truncated=truncated, warnings=warnings)

    mime, _ = mimetypes.guess_type(str(target))
    if mime in SUPPORTED_IMAGE_MIMES:
        size = target.stat().st_size
        return ReadOutput(
            kind="image",
            path=str(target),
            output=f"已识别图片文件：{target.name}（mime={mime}，{size} 字节）。本 Python 版不回传 base64 内容。",
            mime=mime,
            warnings=warnings,
        )

    # 简单二进制探测
    sample = target.read_bytes()[:1024]
    if b"\x00" in sample:
        raise ValueError(f"无法读取二进制文件：{target}")

    body, truncated = _read_text_page(target, start, page)
    return ReadOutput(kind="text", path=str(target), output=body, truncated=truncated, mime="text/plain", warnings=warnings)


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> ReadOutput:
    return execute(
        file_path=str(args.get("filePath") or args.get("path") or ""),
        offset=args.get("offset"),
        limit=args.get("limit"),
        location=location,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="read_tool", description="OpenCode read 工具的 Python 移植版")
    parser.add_argument("filePath", nargs="?", help="要读取的文件或目录路径")
    parser.add_argument("--offset", type=int, help="起始偏移（从 1 开始）")
    parser.add_argument("--limit", type=int, help=f"读取上限（默认 {DEFAULT_LIMIT}）")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区根目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.filePath:
        parser.error("除非使用 --schema，否则必须提供 filePath")
    try:
        result = execute(args.filePath, offset=args.offset, limit=args.limit, location=args.location)
    except (ValueError, FileNotFoundError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
