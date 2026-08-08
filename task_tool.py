"""OpenCode task harness 工具的 Python 重构版。

对照源码：
  packages/opencode/src/tool/task.ts
  packages/opencode/src/tool/task.txt

说明：真实 task 会创建子 session 并调度 subagent。
本移植只模拟任务登记与结果包装，便于学习输入/输出形状；
不会真正拉起 OpenCode 子代理。
"""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from common import die, print_result

TOOL_NAME = "task"
DESCRIPTION = (
    "启动一个专门的子代理（subagent）去处理复杂、多步骤任务。"
    "必须指定 subagent_type。"
    "默认前台运行并等待结果；background=true 时异步启动并立即返回。"
    "本 Python 版仅模拟任务生命周期，不会真正执行子代理。"
)

BACKGROUND_STARTED = (
    "任务已在后台运行。完成后会自动通知你。\n"
    "不要 sleep、轮询进度、向该任务询问状态，也不要重复做它正在做的工作。\n"
    "去做不重叠的任务，或简短告诉用户你启动了什么后结束回复。"
)


@dataclass
class TaskOutput:
    task_id: str
    state: str
    description: str
    subagent_type: str
    background: bool
    output: str
    prompt: str
    notes: list[str] = field(default_factory=list)

    def model_text(self) -> str:
        return self.output


# 可选：外部注入真正的执行器。签名：(prompt, subagent_type) -> 文本结果
Runner = Callable[[str, str], str]


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "description": {"type": "string", "description": "任务短描述（3-5 个词）"},
                "prompt": {"type": "string", "description": "交给子代理执行的完整任务说明"},
                "subagent_type": {"type": "string", "description": "要使用的专用代理类型"},
                "task_id": {
                    "type": "string",
                    "description": "仅在恢复此前任务时填写；传入后会续跑同一子会话而非新建",
                },
                "command": {"type": "string", "description": "触发该任务的命令（可选）"},
                "background": {
                    "type": "boolean",
                    "description": "是否后台运行；完成后会通知。不要 sleep/轮询",
                },
            },
            "required": ["description", "prompt", "subagent_type"],
            "additionalProperties": False,
        },
    }


def _render(task_id: str, state: str, text: str, summary: str | None = None) -> str:
    tag = "task_error" if state == "error" else "task_result"
    lines = [f'<task id="{task_id}" state="{state}">']
    if summary:
        lines.append(f"<summary>{summary}</summary>")
    lines.extend([f"<{tag}>", text, f"</{tag}>", "</task>"])
    return "\n".join(lines)


def execute(
    description: str,
    prompt: str,
    subagent_type: str,
    *,
    task_id: str | None = None,
    command: str | None = None,
    background: bool = False,
    runner: Runner | None = None,
    store_dir: str | Path | None = None,
) -> TaskOutput:
    """执行一次 task 调用（模拟）。"""
    if not description or not description.strip():
        raise ValueError("description 为必填项")
    if not prompt or not prompt.strip():
        raise ValueError("prompt 为必填项")
    if not subagent_type or not subagent_type.strip():
        raise ValueError("subagent_type 为必填项")

    current_id = task_id or f"task_{uuid.uuid4().hex[:12]}"
    notes = [
        "这是 Python 学习用模拟实现，不会创建真实 OpenCode 子 session。",
        f"时间：{datetime.now().isoformat(timespec='seconds')}",
    ]
    if command:
        notes.append(f"触发命令：{command}")

    record = {
        "task_id": current_id,
        "description": description,
        "prompt": prompt,
        "subagent_type": subagent_type,
        "background": background,
        "command": command,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    if store_dir:
        root = Path(store_dir)
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{current_id}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    if background:
        text = BACKGROUND_STARTED
        state = "running"
        wrapped = _render(current_id, state, text, summary=description)
        return TaskOutput(
            task_id=current_id,
            state=state,
            description=description,
            subagent_type=subagent_type,
            background=True,
            output=wrapped,
            prompt=prompt,
            notes=notes,
        )

    if runner is not None:
        try:
            result_text = runner(prompt, subagent_type)
            state = "completed"
        except Exception as exc:  # noqa: BLE001 - 模拟边界，转成任务错误文本
            result_text = f"子代理执行失败：{exc}"
            state = "error"
    else:
        result_text = (
            f"[模拟完成] subagent_type={subagent_type}\n"
            f"description={description}\n"
            f"prompt=\n{prompt}\n\n"
            "如需真实执行，请在 OpenCode 会话中调用原生 task 工具，"
            "或通过 execute(..., runner=你的回调) 注入执行器。"
        )
        state = "completed"
        notes.append("未注入 runner，返回模拟完成结果。")

    wrapped = _render(current_id, state, result_text, summary=description)
    return TaskOutput(
        task_id=current_id,
        state=state,
        description=description,
        subagent_type=subagent_type,
        background=False,
        output=wrapped,
        prompt=prompt,
        notes=notes,
    )


def execute_from_args(args: dict[str, Any], *, runner: Runner | None = None) -> TaskOutput:
    return execute(
        description=str(args["description"]),
        prompt=str(args["prompt"]),
        subagent_type=str(args["subagent_type"]),
        task_id=args.get("task_id"),
        command=args.get("command"),
        background=bool(args.get("background", False)),
        runner=runner,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="task_tool", description="OpenCode task 工具的 Python 移植版（模拟）")
    parser.add_argument("--description", help="短描述")
    parser.add_argument("--prompt", help="任务说明")
    parser.add_argument("--subagent-type", help="子代理类型")
    parser.add_argument("--task-id", help="恢复已有任务 ID")
    parser.add_argument("--command", help="触发命令")
    parser.add_argument("--background", action="store_true", help="后台模式")
    parser.add_argument("--store-dir", help="把任务记录写到目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义后退出")
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0
    if not args.description or not args.prompt or not args.subagent_type:
        parser.error("除非使用 --schema，否则必须提供 --description/--prompt/--subagent-type")
    try:
        result = execute(
            args.description,
            args.prompt,
            args.subagent_type,
            task_id=args.task_id,
            command=args.command,
            background=args.background,
            store_dir=args.store_dir,
        )
    except ValueError as exc:
        return die(str(exc))
    print_result(result, as_json=args.json, text=result.model_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
