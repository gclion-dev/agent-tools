"""zds/tools 公共辅助：路径解析、结果序列化、CLI 小工具。"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any


def resolve_path(location: str | Path, path: str) -> Path:
    """相对路径相对工作区解析；绝对路径原样规范化。"""
    root = Path(location).resolve()
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (root / candidate).resolve()


def contains(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def ensure_within_or_warn(location: Path, target: Path) -> str | None:
    """若目标在工作区外，返回中文警告；否则返回 None。"""
    if contains(location, target):
        return None
    return (
        f"路径位于当前工作区之外（{str(target).replace(chr(92), '/')}）。"
        "在 OpenCode 中这通常需要通过 external_directory 审批。"
    )


def to_plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        data = asdict(value)
        return {key: to_plain(item) for key, item in data.items() if item is not None and item != [] and item != {}}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, list):
        return [to_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: to_plain(item) for key, item in value.items()}
    return value


def print_result(result: Any, *, as_json: bool, text: str | None = None) -> None:
    if as_json:
        print(json.dumps(to_plain(result), indent=2, ensure_ascii=False))
        return
    print(text if text is not None else str(result))


def die(message: str, code: int = 2) -> int:
    print(f"错误：{message}", file=sys.stderr)
    return code
