"""OpenCode bash harness 工具的 Python 重构版（对齐 core V2 形态）。

语义对照源码：
  packages/core/src/tool/bash.ts
  packages/opencode/src/tool/shell.ts  （旧版，解析与权限更完整）

本模块只保留可本地运行的执行边界。
真实 TypeScript 运行时中的权限弹窗、tree-sitter 命令扫描、
以及插件环境变量注入等能力，此处刻意省略。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

TOOL_NAME = "bash"
DEFAULT_TIMEOUT_MS = 2 * 60 * 1_000
MAX_TIMEOUT_MS = 10 * 60 * 1_000
MAX_CAPTURE_BYTES = 1024 * 1024

DESCRIPTION = (
    "在宿主用户的文件系统、进程与网络权限下执行一条 shell 命令字符串。"
    "默认工作目录为当前工作区（active location）；"
    "相对路径的 workdir 会相对该工作区解析。"
    "在真实 harness 中，工作区外的 workdir 需要 external_directory 审批；"
    "本 Python 移植版仅输出提示性警告。"
    f"超时单位为毫秒（默认：{DEFAULT_TIMEOUT_MS}；上限：{MAX_TIMEOUT_MS}）。"
    "若设置了 SHELL 则使用它；否则 POSIX 使用 /bin/sh，Windows 使用 COMSPEC 或 cmd.exe。"
)

_TOKEN_RE = re.compile(r"""(?:[^\s"']+|"[^"]*"|'[^']*')+""")


@dataclass(frozen=True)
class BashInput:
    command: str
    workdir: str | None = None
    timeout: int | None = None

    def resolved_timeout_ms(self) -> int:
        if self.timeout is None:
            return DEFAULT_TIMEOUT_MS
        if self.timeout < 1:
            raise ValueError("timeout 必须是正整数（毫秒）")
        if self.timeout > MAX_TIMEOUT_MS:
            raise ValueError(f"timeout 不得超过 {MAX_TIMEOUT_MS} 毫秒")
        return self.timeout


@dataclass
class BashOutput:
    output: str
    truncated: bool = False
    exit: int | None = None
    timeout: bool | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data["exit"] is None:
            data.pop("exit")
        if data["timeout"] is None:
            data.pop("timeout")
        if not data["warnings"]:
            data.pop("warnings")
        return data

    def model_text(self) -> str:
        """对齐 core 的 toModelOutput：捕获文本 + 状态行。"""
        status = self._status_line()
        if not status:
            return self.output
        return f"{self.output}\n\n{status}"

    def _status_line(self) -> str:
        warning_block = ""
        if self.warnings:
            warning_block = "警告：\n" + "\n".join(f"- {item}" for item in self.warnings)

        if self.timeout:
            body = "命令在完成前超时。"
            return f"{warning_block}\n\n{body}" if warning_block else body

        if self.exit is None:
            return warning_block

        body = f"命令退出码：{self.exit}。"
        return f"{warning_block}\n\n{body}" if warning_block else body


def default_shell() -> str:
    if platform.system() == "Windows":
        return os.environ.get("COMSPEC") or "cmd.exe"
    return os.environ.get("SHELL") or "/bin/sh"


def tool_definition() -> dict[str, Any]:
    """返回可交给模型的工具定义（近似 JSON Schema）。"""
    return {
        "name": TOOL_NAME,
        "description": DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "要执行的 shell 命令字符串",
                },
                "workdir": {
                    "type": "string",
                    "description": (
                        "工作目录。默认使用当前工作区；"
                        "相对路径会相对该工作区解析。"
                    ),
                },
                "timeout": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_TIMEOUT_MS,
                    "description": (
                        f"超时时间（毫秒）。默认 {DEFAULT_TIMEOUT_MS}，"
                        f"不得超过 {MAX_TIMEOUT_MS}。"
                    ),
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    }


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _shell_tokens(command: str) -> list[str]:
    return _TOKEN_RE.findall(command)


def _resolve_workdir(location: Path, workdir: str | None) -> Path:
    root = location.resolve()
    if workdir is None or workdir == ".":
        return root
    candidate = Path(workdir)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"工作目录不存在：{resolved}")
    if not resolved.is_dir():
        raise NotADirectoryError(f"工作目录不是目录：{resolved}")
    return resolved


def _contains(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def advisory_external_directories(command: str, cwd: Path) -> list[str]:
    """尽力扫描：命令参数中落在 cwd 之外的绝对路径，给出提示性警告。"""
    warnings: list[str] = []
    seen: set[str] = set()
    for token in _shell_tokens(command):
        value = _unquote(token).rstrip(";,&|")
        path = Path(value)
        if not path.is_absolute():
            continue
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if _contains(cwd, resolved):
            continue
        directory = str(resolved.parent).replace("\\", "/")
        if directory in seen:
            continue
        seen.add(directory)
        warnings.append(
            f"命令参数引用了工作区外目录 {directory}/*。"
            "Bash 以宿主用户的文件系统、进程与网络权限运行；"
            "该扫描仅作提示，不构成强制拦截。"
        )
    return warnings


def _truncate(text: str, limit: int = MAX_CAPTURE_BYTES) -> tuple[str, bool]:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= limit:
        return text, False
    clipped = raw[:limit].decode("utf-8", errors="replace")
    notice = "[输出已达到内存安全上限，已被截断]"
    return f"{clipped}\n\n{notice}", True


def _invoke_command(command: str, cwd: Path, shell: str, timeout_ms: int) -> BashOutput:
    timeout_s = timeout_ms / 1000.0
    if platform.system() == "Windows":
        argv = [shell, "/d", "/s", "/c", command]
        use_shell = False
    else:
        argv = [shell, "-lc", command]
        use_shell = False

    try:
        completed = subprocess.run(
            argv,
            cwd=str(cwd),
            shell=use_shell,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        partial = ""
        if exc.stdout:
            partial += exc.stdout if isinstance(exc.stdout, str) else exc.stdout.decode("utf-8", "replace")
        if exc.stderr:
            partial += exc.stderr if isinstance(exc.stderr, str) else exc.stderr.decode("utf-8", "replace")
        message = (
            f"命令超过超时时间 {timeout_ms} 毫秒。"
            "若预计会跑更久，请用更大的 timeout 重试。"
        )
        body = f"{partial.rstrip()}\n\n{message}" if partial.strip() else message
        return BashOutput(output=body, truncated=False, timeout=True)

    merged = ""
    if completed.stdout:
        merged += completed.stdout
    if completed.stderr:
        if merged and not merged.endswith("\n"):
            merged += "\n"
        merged += completed.stderr
    text = merged if merged.strip() else "（无输出）"
    text, truncated = _truncate(text)
    return BashOutput(output=text, truncated=truncated, exit=completed.returncode)


def execute(
    command: str,
    *,
    workdir: str | None = None,
    timeout: int | None = None,
    location: str | Path | None = None,
    shell: str | None = None,
) -> BashOutput:
    """执行一次 bash 工具调用。

    参数：
        command: 要执行的 shell 命令（必填）。
        workdir: 可选工作目录；相对路径相对 `location` 解析。
        timeout: 可选超时（毫秒）。
        location: 当前工作区根目录。默认使用进程当前目录。
        shell: 可选 shell 可执行文件。默认使用 SHELL / COMSPEC / 平台默认值。
    """
    if not command or not command.strip():
        raise ValueError("command 为必填项")

    params = BashInput(command=command, workdir=workdir, timeout=timeout)
    root = Path(location or Path.cwd()).resolve()
    cwd = _resolve_workdir(root, params.workdir)
    warnings = advisory_external_directories(params.command, cwd)
    if not _contains(root, cwd):
        external = str(cwd).replace("\\", "/")
        warnings.insert(
            0,
            f"工作目录位于当前工作区之外（{external}）。"
            "在 OpenCode 中这需要通过 external_directory 审批。",
        )

    result = _invoke_command(
        command=params.command,
        cwd=cwd,
        shell=shell or default_shell(),
        timeout_ms=params.resolved_timeout_ms(),
    )
    result.warnings = warnings
    return result


def execute_from_args(args: dict[str, Any], *, location: str | Path | None = None) -> BashOutput:
    """接受模型形态的 tool-call 参数对象并执行。"""
    return execute(
        command=str(args["command"]),
        workdir=args.get("workdir"),
        timeout=args.get("timeout"),
        location=location,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bash_tool",
        description="OpenCode bash harness 工具的 Python 移植版",
    )
    parser.add_argument("command", nargs="?", help="要执行的 shell 命令")
    parser.add_argument("--workdir", help="工作目录（相对 --location，或使用绝对路径）")
    parser.add_argument("--timeout", type=int, help=f"超时毫秒数（默认 {DEFAULT_TIMEOUT_MS}）")
    parser.add_argument("--location", default=str(Path.cwd()), help="当前工作区 / 项目根目录")
    parser.add_argument("--shell", help="覆盖默认 shell 可执行文件")
    parser.add_argument("--json", action="store_true", help="以结构化 JSON 打印结果")
    parser.add_argument("--schema", action="store_true", help="打印工具定义 JSON 后退出")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.schema:
        print(json.dumps(tool_definition(), indent=2, ensure_ascii=False))
        return 0

    if not args.command:
        parser.error("除非使用 --schema，否则必须提供 command")

    try:
        result = execute(
            command=args.command,
            workdir=args.workdir,
            timeout=args.timeout,
            location=args.location,
            shell=args.shell,
        )
    except (ValueError, FileNotFoundError, NotADirectoryError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(result.model_text())

    if result.timeout:
        return 124
    return 0 if (result.exit in (0, None)) else result.exit


if __name__ == "__main__":
    raise SystemExit(main())
