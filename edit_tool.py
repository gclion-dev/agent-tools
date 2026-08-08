"""OpenCode edit harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/edit.ts
  packages/opencode/src/tool/edit.ts

说明：本移植只做精确字符串替换，不含 V1 的模糊匹配纠错。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import die, ensure_within_or_warn, print_result, resolve_path

TOOL_NAME = "edit"
DESCRIPTION = (
    "在单个文件中做精确字符串替换。"
    "相对路径相对当前工作区解析。"
    "oldString 必须与文件中文本完全一致；"
    "默认只替换第一处，replaceAll=true 时替换全部。"
)


@dataclass
class EditOutput:
    path: str
    replacements: int
    output: str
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
                "filePath": {"type": "string", "description": "要修改的文件路径"},
                "oldString": {"type": "string", "description": "要被替换的精确原文"},
                "newString": {"type": "string", "description": "替换后的文本（必须与 oldString 不同）"},
                "replaceAll": {
                    "type": "boolean",
                    "description": "是否替换全部匹配（默认 false）",
                },
            },
            "required": ["filePath", "oldString", "newString"],
            "additionalProperties": False,
        },
    }


def _count(content: str, search: str) -> int:
    if search == "":
        return len(content) + 1
    count = 0
    start = 0
    while True:
        index = content.find(search, start)
        if index < 0:
            return count
        count += 1
        start = index + len(search)


def _preview(value: str, prefix: str) -> list[str]:
    lines = value.replace("\r\n", "\n").split("\n")
    shown = [f"{prefix}{(line[:240] + '...') if len(line) > 240 else line}" for line in lines[:6]]
    if len(lines) > 6:
        shown.append(f"{prefix}...")
    return shown


def execute(
    file_path: str,
    old_string: str,
    new_string: str,
    *,
    replace_all: bool = False,
    location: str | Path | None = None,
) -> EditOutput:
    """执行一次 edit 调用。"""
    if not file_path or not str(file_path).strip():
        raise ValueError("filePath 为必填项")
    if old_string == new_string:
        raise ValueError("newString 必须与 oldString 不同")

    root = Path(location or Path.cwd()).resolve()
    target = resolve_path(root, file_path)
    warnings: list[str] = []
    warn = ensure_within_or_warn(root, target)
    if warn:
        warnings.append(warn)
    if not target.exists():
        raise FileNotFoundError(f"文件不存在：{target}")
    if not target.is_file():
        raise IsADirectoryError(f"目标不是文件：{target}")

    original = target.read_text(encoding="utf-8")
    matches = _count(original, old_string)
    if matches == 0:
        raise ValueError("未找到 oldString。请先用 read 确认文件内容与缩进。")
    if not replace_all and matches > 1:
        raise ValueError(f"找到 {matches} 处匹配。请提供更唯一的 oldString，或设置 replaceAll=true。")

    updated = original.replace(old_string, new_string) if replace_all else original.replace(old_string, new_string, 1)
    replacements = matches if replace_all else 1
    target.write_text(updated, encoding="utf-8")

    diff_lines = [
        f"编辑文件成功：{target}",
        f"替换次数：{replacements}",
        "```diff",
        *_preview(old_string, "-"),
        *_preview(new_string, "+"),
        "```",
    ]
    return EditOutput(
        path=str(target),
        replacements=replacements,
        output="\n".join(diff_lines),
        warnings=warnings,
    )


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> EditOutput:
    return execute(
        file_path=str(args.get("filePath") or args.get("path") or ""),
        old_string=str(args["oldString"]),
        new_string=str(args["newString"]),
        replace_all=bool(args.get("replaceAll", False)),
        location=location,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="edit_tool", description="OpenCode edit 工具的 Python 移植版")
    parser.add_argument("filePath", nargs="?", help="目标文件路径")
    parser.add_argument("--old", dest="oldString", help="要替换的原文")
    parser.add_argument("--new", dest="newString", help="替换后的文本")
    parser.add_argument("--replace-all", action="store_true", help="替换全部匹配")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区根目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.filePath or args.oldString is None or args.newString is None:
        parser.error("除非使用 --schema，否则必须提供 filePath、--old、--new")
    try:
        result = execute(
            args.filePath,
            args.oldString,
            args.newString,
            replace_all=args.replace_all,
            location=args.location,
        )
    except (ValueError, FileNotFoundError, IsADirectoryError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
