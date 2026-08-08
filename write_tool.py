"""OpenCode write harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/write.ts
  packages/opencode/src/tool/write.ts
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import die, ensure_within_or_warn, print_result, resolve_path

TOOL_NAME = "write"
DESCRIPTION = (
    "将内容写入一个文件（存在则覆盖）。"
    "相对路径相对当前工作区解析；工作区内绝对路径可用。"
    "真实 harness 中工作区外路径需先过 external_directory，再过 edit 权限。"
)


@dataclass
class WriteOutput:
    operation: str
    target: str
    existed: bool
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
                "filePath": {
                    "type": "string",
                    "description": "要写入的文件路径（建议绝对路径；相对路径相对工作区）",
                },
                "content": {
                    "type": "string",
                    "description": "要写入文件的完整内容",
                },
            },
            "required": ["filePath", "content"],
            "additionalProperties": False,
        },
    }


def execute(
    file_path: str,
    content: str,
    *,
    location: str | Path | None = None,
) -> WriteOutput:
    """执行一次 write 调用。"""
    if not file_path or not str(file_path).strip():
        raise ValueError("filePath 为必填项")
    if content is None:
        raise ValueError("content 为必填项")

    root = Path(location or Path.cwd()).resolve()
    target = resolve_path(root, file_path)
    warnings: list[str] = []
    warn = ensure_within_or_warn(root, target)
    if warn:
        warnings.append(warn)

    existed = target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    verb = "已写入" if existed else "已创建"
    return WriteOutput(
        operation="write",
        target=str(target),
        existed=existed,
        output=f"{verb}文件成功：{target}",
        warnings=warnings,
    )


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> WriteOutput:
    return execute(
        file_path=str(args.get("filePath") or args.get("path") or ""),
        content=str(args.get("content", "")),
        location=location,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="write_tool", description="OpenCode write 工具的 Python 移植版")
    parser.add_argument("filePath", nargs="?", help="目标文件路径")
    parser.add_argument("--content", help="写入内容；也可用 --content-file")
    parser.add_argument("--content-file", help="从文件读取写入内容")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区根目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.filePath:
        parser.error("除非使用 --schema，否则必须提供 filePath")
    if args.content_file:
        content = Path(args.content_file).read_text(encoding="utf-8")
    elif args.content is not None:
        content = args.content
    else:
        parser.error("必须提供 --content 或 --content-file")
    try:
        result = execute(args.filePath, content, location=args.location)
    except (ValueError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
