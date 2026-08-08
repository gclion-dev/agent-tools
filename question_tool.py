"""OpenCode question harness 工具的 Python 重构版。

对照源码：
  packages/core/src/tool/question.ts
  packages/opencode/src/tool/question.ts

说明：真实工具会把问题抛给 UI/TUI；本移植在命令行交互收集答案。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from typing import Any

from common import die, print_result

TOOL_NAME = "question"
DESCRIPTION = (
    "在执行过程中向用户提问。适合：\n"
    "1. 收集偏好或需求\n"
    "2. 澄清含糊指令\n"
    "3. 在实现过程中做选择\n"
    "4. 提供方向选项供用户决定\n"
    "\n"
    "使用注意：\n"
    "- custom 默认启用时会自动加入「自行输入」选项，不要再手写 Other\n"
    "- 答案以标签数组返回；multiple=true 允许多选\n"
    "- 若有推荐项，把它放在选项第一位，并在标签末尾加「（推荐）」"
)


@dataclass
class QuestionPrompt:
    question: str
    options: list[str] = field(default_factory=list)
    multiple: bool = False
    custom: bool = True


@dataclass
class QuestionOutput:
    answers: list[list[str]]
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
                "questions": {
                    "type": "array",
                    "description": "要询问的问题列表",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string", "description": "问题文本"},
                            "options": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "可选项标签",
                            },
                            "multiple": {"type": "boolean", "description": "是否多选"},
                            "custom": {
                                "type": "boolean",
                                "description": "是否允许自定义输入（默认 true）",
                            },
                        },
                        "required": ["question"],
                    },
                }
            },
            "required": ["questions"],
            "additionalProperties": False,
        },
    }


def _normalize(questions: list[Any]) -> list[QuestionPrompt]:
    normalized: list[QuestionPrompt] = []
    for item in questions:
        if isinstance(item, str):
            normalized.append(QuestionPrompt(question=item))
            continue
        if not isinstance(item, dict):
            raise ValueError("questions 中的每一项必须是字符串或对象")
        question = str(item.get("question") or "").strip()
        if not question:
            raise ValueError("每个问题都必须有 question 字段")
        options = [str(option) for option in item.get("options") or []]
        normalized.append(
            QuestionPrompt(
                question=question,
                options=options,
                multiple=bool(item.get("multiple", False)),
                custom=bool(item.get("custom", True)),
            )
        )
    return normalized


def _ask_one(prompt: QuestionPrompt, *, non_interactive_default: list[str] | None = None) -> list[str]:
    if non_interactive_default is not None:
        return non_interactive_default

    options = list(prompt.options)
    if prompt.custom:
        options = options + ["自行输入"]

    print()
    print(f"问题：{prompt.question}")
    if options:
        for index, option in enumerate(options, start=1):
            print(f"  {index}. {option}")
        hint = "可多选，用逗号分隔编号" if prompt.multiple else "输入编号"
        raw = input(f"请选择（{hint}；直接回车表示暂不回答）：").strip()
        if not raw:
            return []
        chosen: list[str] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            if not part.isdigit():
                raise ValueError(f"无效输入：{part}")
            index = int(part)
            if index < 1 or index > len(options):
                raise ValueError(f"编号越界：{index}")
            label = options[index - 1]
            if label == "自行输入":
                custom = input("请输入自定义答案：").strip()
                if custom:
                    chosen.append(custom)
            else:
                chosen.append(label)
            if not prompt.multiple:
                break
        return chosen

    answer = input("请输入答案（直接回车表示暂不回答）：").strip()
    return [answer] if answer else []


def to_model_output(questions: list[QuestionPrompt], answers: list[list[str]]) -> str:
    formatted = []
    for index, question in enumerate(questions):
        value = ", ".join(answers[index]) if index < len(answers) and answers[index] else "未回答"
        formatted.append(f'"{question.question}"="{value}"')
    return "用户已回答你的问题：" + "，".join(formatted) + "。你可以据此继续。"


def execute(
    questions: list[Any],
    *,
    answers: list[list[str]] | None = None,
) -> QuestionOutput:
    """执行一次 question 调用。

    answers 若传入则走非交互模式（便于脚本/测试）；否则在终端提问。
    """
    prompts = _normalize(questions)
    if not prompts:
        raise ValueError("questions 不能为空")

    collected: list[list[str]] = []
    for index, prompt in enumerate(prompts):
        preset = answers[index] if answers is not None and index < len(answers) else None
        collected.append(_ask_one(prompt, non_interactive_default=preset))

    return QuestionOutput(answers=collected, output=to_model_output(prompts, collected))


def execute_from_args(args: dict[str, Any]) -> QuestionOutput:
    return execute(questions=list(args.get("questions") or []))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="question_tool", description="OpenCode question 工具的 Python 移植版")
    parser.add_argument("--question", action="append", default=[], help="追加一个纯文本问题，可重复")
    parser.add_argument("--questions-json", help="JSON 数组形式的问题列表")
    parser.add_argument("--answers-json", help="非交互模式下的答案 JSON（二维数组）")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0

    questions: list[Any]
    if args.questions_json:
        questions = json.loads(args.questions_json)
    elif args.question:
        questions = args.question
    else:
        parser.error("除非使用 --schema，否则必须提供 --question 或 --questions-json")

    preset = json.loads(args.answers_json) if args.answers_json else None
    try:
        result = execute(questions, answers=preset)
    except (ValueError, json.JSONDecodeError, EOFError) as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
