"""OpenCode skill harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/skill.ts
  packages/opencode/src/tool/skill.ts

说明：从工作区内的 skills 目录加载 SKILL.md，并把说明注入当前对话上下文。
默认扫描：
  .opencode/skills/**/SKILL.md
  .opencode/skill/**/SKILL.md
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import die, print_result

TOOL_NAME = "skill"
FILE_LIMIT = 10
DESCRIPTION = (
    "当当前任务匹配系统上下文中的某个专用 skill 时，加载该 skill。\n"
    "\n"
    "用此工具把 skill 的指令与资源注入当前对话。"
    "输出可能包含详细工作流指引，以及同目录下 scripts/、reference/ 等文件引用。\n"
    "\n"
    "skill 名称必须与可用 skill 列表中的名称一致。"
)


@dataclass
class SkillInfo:
    name: str
    location: Path
    content: str
    description: str = ""


@dataclass
class SkillOutput:
    name: str
    directory: str
    output: str
    files: list[str] = field(default_factory=list)

    def model_text(self) -> str:
        return self.output


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "可用 skill 列表中的名称"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    }


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    header = text[3:end].strip()
    body = text[end + 4 :].lstrip("\n")
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip().strip("\"'")
    return meta, body


def discover_skills(location: str | Path) -> list[SkillInfo]:
    """发现工作区内的 skill。"""
    root = Path(location).resolve()
    candidates = [
        *root.glob(".opencode/skills/**/SKILL.md"),
        *root.glob(".opencode/skill/**/SKILL.md"),
        *root.glob("skills/**/SKILL.md"),
    ]
    skills: list[SkillInfo] = []
    seen: set[str] = set()
    for path in sorted(candidates):
        raw = path.read_text(encoding="utf-8")
        meta, body = _parse_frontmatter(raw)
        name = meta.get("name") or path.parent.name
        if name in seen:
            continue
        seen.add(name)
        skills.append(
            SkillInfo(
                name=name,
                location=path,
                content=body if body.strip() else raw,
                description=meta.get("description", ""),
            )
        )
    return skills


def list_skills(location: str | Path | None = None) -> list[dict[str, str]]:
    root = Path(location or Path.cwd()).resolve()
    return [
        {
            "name": skill.name,
            "description": skill.description,
            "location": str(skill.location),
        }
        for skill in discover_skills(root)
    ]


def _to_model_output(skill: SkillInfo, files: list[str]) -> str:
    directory = str(skill.location.parent)
    lines = [
        f'<skill_content name="{skill.name}">',
        f"# Skill: {skill.name}",
        "",
        skill.content.strip(),
        "",
        f"本 skill 的基础目录：{directory}",
        "skill 中的相对路径（例如 scripts/、reference/）都相对此基础目录。",
        "注意：文件列表仅为抽样。",
        "",
        "<skill_files>",
        *[f"<file>{item}</file>" for item in files],
        "</skill_files>",
        "</skill_content>",
    ]
    return "\n".join(lines)


def execute(name: str, *, location: str | Path | None = None) -> SkillOutput:
    """执行一次 skill 加载。"""
    if not name or not name.strip():
        raise ValueError("name 为必填项")
    root = Path(location or Path.cwd()).resolve()
    skills = discover_skills(root)
    skill = next((item for item in skills if item.name == name), None)
    if skill is None:
        available = ", ".join(item.name for item in skills) or "（无）"
        raise FileNotFoundError(f"无法加载 skill：{name}。可用：{available}")

    directory = skill.location.parent
    files: list[str] = []
    if skill.location.name == "SKILL.md":
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.name == "SKILL.md":
                continue
            files.append(str(path))
            if len(files) >= FILE_LIMIT:
                break

    return SkillOutput(
        name=skill.name,
        directory=str(directory),
        output=_to_model_output(skill, files),
        files=files,
    )


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> SkillOutput:
    return execute(name=str(args["name"]), location=location)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skill_tool", description="OpenCode skill 工具的 Python 移植版")
    parser.add_argument("name", nargs="?", help="skill 名称")
    parser.add_argument("--list", action="store_true", help="列出可用 skill")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区根目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if args.list:
        print(json.dumps(list_skills(args.location), indent=2, ensure_ascii=False))
        return 0
    if not args.name:
        parser.error("除非使用 --schema/--list，否则必须提供 name")
    try:
        result = execute(args.name, location=args.location)
    except (ValueError, FileNotFoundError, OSError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
