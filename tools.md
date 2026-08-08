# OpenCode harness 工具 Python 重构 — 使用说明

本目录把 OpenCode agent harness 的常用内置工具抽成可本地运行的 Python 版本，便于阅读输入/输出形状与执行边界。注释、提示词、说明一律中文。

公共辅助：[`common.py`](common.py)

## 目录

- [总览](#总览)
- [bash](#bash)
- [read](#read)
- [write](#write)
- [edit](#edit)
- [grep](#grep)
- [webfetch](#webfetch)
- [websearch](#websearch)
- [task](#task)
- [skill](#skill)
- [question](#question)

---

## 总览

| 工具 | 实现 |
|---|---|
| `bash` | [`bash_tool.py`](bash_tool.py) |
| `read` | [`read_tool.py`](read_tool.py) |
| `write` | [`write_tool.py`](write_tool.py) |
| `edit` | [`edit_tool.py`](edit_tool.py) |
| `grep` | [`grep_tool.py`](grep_tool.py) |
| `webfetch` | [`webfetch_tool.py`](webfetch_tool.py) |
| `websearch` | [`websearch_tool.py`](websearch_tool.py) |
| `task` | [`task_tool.py`](task_tool.py) |
| `skill` | [`skill_tool.py`](skill_tool.py) |
| `question` | [`question_tool.py`](question_tool.py) |

### 统一用法

```bash
python zds/tools/<name>_tool.py --schema   # 打印工具定义
python zds/tools/<name>_tool.py --help     # 查看 CLI
python zds/tools/<name>_tool.py ... --json # 结构化输出
```

### 与原版差异（共性）

- 不含真实权限弹窗 / PermissionV2
- 不含 Effect 运行时、Session、插件钩子
- `task` 仅模拟子代理生命周期
- `websearch` 需要配置 Exa/Parallel 密钥
- `question` 在终端交互（也可用 `--answers-json` 非交互）

对照源码入口：

- V2：`packages/core/src/tool/`
- V1：`packages/opencode/src/tool/`
- 注册：`packages/opencode/src/tool/registry.ts`

---

## bash

实现：[`bash_tool.py`](bash_tool.py)  
对照：`packages/core/src/tool/bash.ts`、`packages/opencode/src/tool/shell.ts`

> 本移植**不含**真实 harness 里的权限弹窗、tree-sitter 命令解析、插件 `shell.env` 注入。重点是：输入形状、执行边界、超时与输出截断。

### 作用

给 agent 一条「在宿主用户权限下跑 shell」的能力：

- 默认在当前工作区（active location）下执行
- 可用 `workdir` 指定工作目录（优先于 `cd && ...`）
- 可选 `timeout`（毫秒）
- 合并标准输出与标准错误，超限截断，返回退出码 / 超时状态

### 参数

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `command` | string | 是 | 要执行的 shell 命令字符串 |
| `workdir` | string | 否 | 工作目录；相对路径相对当前工作区解析 |
| `timeout` | int | 否 | 超时毫秒数；默认 `120000`，上限 `600000` |

默认值：

- `DEFAULT_TIMEOUT_MS = 120_000`（2 分钟）
- `MAX_TIMEOUT_MS = 600_000`（10 分钟）
- `MAX_CAPTURE_BYTES = 1_048_576`（1 MiB）

### 命令行

```bash
python zds/tools/bash_tool.py --schema
python zds/tools/bash_tool.py 'git status'
python zds/tools/bash_tool.py --workdir packages/opencode 'bun test'
python zds/tools/bash_tool.py --timeout 30000 'sleep 5; echo done'
python zds/tools/bash_tool.py --json 'echo hello'
```

超时退出码为 `124`。改目录请用 `workdir`，不要 `cd && command`。

### 库调用

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("zds/tools").resolve()))
from bash_tool import execute, execute_from_args, tool_definition

result = execute("ls -la", workdir="packages/opencode")
print(result.model_text())
print(tool_definition()["name"])  # bash
```

### 返回值

| 字段 | 含义 |
|---|---|
| `output` | 捕获文本（无输出时为 `（无输出）`） |
| `truncated` | 是否触达 1 MiB 上限 |
| `exit` | 退出码；超时场景通常省略 |
| `timeout` | 是否超时 |
| `warnings` | 外部目录等提示 |

### Agent 习惯

1. 改目录用 `workdir`，不要 `cd && command`
2. 有依赖的多步命令用 `&&` 串一次调用；互不依赖可并行多次
3. 不要用 bash 替代 glob / grep / read / edit / write
4. 路径含空格要加引号
5. 不要自己用 `head`/`tail` 截断输出

### 与原版差异

| 项目 | OpenCode | 本 Python 版 |
|---|---|---|
| 权限审批 | 有 | 无（仅 warnings） |
| tree-sitter / BashArity | 有（旧版 shell） | 无 |
| 插件 `shell.env` | 有 | 无 |
| Windows 特化 | 旧版更完整 | `COMSPEC` + `cmd /c` 简化 |
| 输出托管落盘 | V1/V2 有 | 仅内存截断 |

---

## read

实现：[`read_tool.py`](read_tool.py)  
对照：`packages/core/src/tool/read.ts`、`packages/opencode/src/tool/read.ts`

### 作用

读取文件或列出目录；文本支持按行分页。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `filePath` | 是 | 文件/目录路径 |
| `offset` | 否 | 起始行/条目（从 1 开始） |
| `limit` | 否 | 最多读取条数（默认 2000） |

### 命令行

```bash
python zds/tools/read_tool.py --schema
python zds/tools/read_tool.py zds/README.md
python zds/tools/read_tool.py zds/README.md --offset 1 --limit 20
python zds/tools/read_tool.py zds --json
```

### 库调用

```python
from read_tool import execute
print(execute("zds/README.md", limit=30).model_text())
```

### 注意

- 二进制文件会报错；常见图片只返回元信息（不回传 base64）
- 工作区外路径在真实 harness 需审批；本版只给警告

---

## write

实现：[`write_tool.py`](write_tool.py)  
对照：`packages/core/src/tool/write.ts`、`packages/opencode/src/tool/write.ts`

### 作用

把完整内容写入一个文件；已存在则覆盖。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `filePath` | 是 | 目标文件路径 |
| `content` | 是 | 文件完整内容 |

### 命令行

```bash
python zds/tools/write_tool.py --schema
python zds/tools/write_tool.py /tmp/demo.txt --content 'hello'
python zds/tools/write_tool.py notes.md --content-file zds/README.md --json
```

### 库调用

```python
from write_tool import execute
print(execute("demo.txt", "你好\n", location=".").model_text())
```

### 注意

- 真实 OpenCode 权限动作是 `edit`，不是 `write`
- 本版会自动创建缺失的父目录

---

## edit

实现：[`edit_tool.py`](edit_tool.py)  
对照：`packages/core/src/tool/edit.ts`、`packages/opencode/src/tool/edit.ts`

### 作用

对单文件做**精确**字符串替换。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `filePath` | 是 | 目标文件 |
| `oldString` | 是 | 要替换的精确原文 |
| `newString` | 是 | 新文本（必须不同于 oldString） |
| `replaceAll` | 否 | 是否替换全部（默认 false） |

### 命令行

```bash
python zds/tools/edit_tool.py --schema
python zds/tools/edit_tool.py demo.txt --old 'foo' --new 'bar'
python zds/tools/edit_tool.py demo.txt --old 'foo' --new 'bar' --replace-all --json
```

### 库调用

```python
from edit_tool import execute
print(execute("demo.txt", "旧文本", "新文本").model_text())
```

### 注意

- 编辑前应先 `read`
- 多处匹配且未开 `replaceAll` 会失败
- 本版不含 V1 模糊匹配纠错

---

## grep

实现：[`grep_tool.py`](grep_tool.py)  
对照：`packages/core/src/tool/grep.ts`、`packages/opencode/src/tool/grep.ts`

### 作用

按正则搜索文件内容，返回路径、行号、行预览。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `pattern` | 是 | 正则 |
| `path` | 否 | 搜索目录，默认工作区 |
| `include` | 否 | 文件 glob，如 `*.ts` / `*.{ts,tsx}` |
| `limit` | 否 | 最大匹配数（默认 100） |

### 命令行

```bash
python zds/tools/grep_tool.py --schema
python zds/tools/grep_tool.py 'ToolRegistry' --path packages/opencode/src/tool
python zds/tools/grep_tool.py 'export const name' --include '*.ts' --limit 20 --json
```

### 库调用

```python
from grep_tool import execute
print(execute(r"bash", path="zds/tools", include="*.py").model_text())
```

### 注意

- 真实实现用 ripgrep；本版是 Python 正则近似
- 会跳过 `.git`、`node_modules` 等常见目录

---

## webfetch

实现：[`webfetch_tool.py`](webfetch_tool.py)  
对照：`packages/core/src/tool/webfetch.ts`、`packages/opencode/src/tool/webfetch.ts`

### 作用

抓取 URL，返回 text / markdown / html（默认 markdown）。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `url` | 是 | HTTP/HTTPS URL |
| `format` | 否 | `text` / `markdown` / `html` |
| `timeout` | 否 | 秒，默认 30，最大 120 |

### 命令行

```bash
python zds/tools/webfetch_tool.py --schema
python zds/tools/webfetch_tool.py 'https://example.com' --format markdown
python zds/tools/webfetch_tool.py 'https://example.com' --timeout 10 --json
```

### 库调用

```python
from webfetch_tool import execute
print(execute("https://example.com", format="text").model_text()[:500])
```

### 注意

- HTML→Markdown 为轻量近似，非完整 turndown
- 响应体超过 5MiB 会截断

---

## websearch

实现：[`websearch_tool.py`](websearch_tool.py)  
对照：`packages/core/src/tool/websearch.ts`、`packages/opencode/src/tool/mcp-websearch.ts`

### 作用

通过本地 Exa / Parallel MCP 做网页搜索，获取时效信息。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `query` | 是 | 搜索词 |
| `numResults` | 否 | 结果数，默认 8，最大 20 |
| `livecrawl` | 否 | `fallback` / `preferred` |
| `type` | 否 | `auto` / `fast` / `deep` |
| `contextMaxCharacters` | 否 | 上下文最大字符数 |

### 环境变量

- `EXA_API_KEY`，可选 `OPENCODE_ENABLE_EXA=1`
- 或 `PARALLEL_API_KEY`，可选 `OPENCODE_ENABLE_PARALLEL=1`
- 可选 `OPENCODE_WEBSEARCH_PROVIDER=exa|parallel`

### 命令行

```bash
python zds/tools/websearch_tool.py --schema
EXA_API_KEY=xxx python zds/tools/websearch_tool.py 'opencode ai'
EXA_API_KEY=xxx python zds/tools/websearch_tool.py 'rust async' --num-results 5 --json
```

### 库调用

```python
from websearch_tool import execute
print(execute("当前年份科技新闻", num_results=5).model_text())
```

### 注意

未配置密钥时会给出中文错误提示，不会静默失败。

---

## task

实现：[`task_tool.py`](task_tool.py)  
对照：`packages/opencode/src/tool/task.ts`

### 作用

启动专用子代理处理复杂任务。本 Python 版**只模拟**输入/输出与生命周期，不真正拉起 OpenCode 子 session。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `description` | 是 | 短描述（3-5 词） |
| `prompt` | 是 | 任务说明 |
| `subagent_type` | 是 | 子代理类型 |
| `task_id` | 否 | 恢复旧任务 |
| `command` | 否 | 触发命令 |
| `background` | 否 | 后台运行 |

### 命令行

```bash
python zds/tools/task_tool.py --schema
python zds/tools/task_tool.py \
  --description '探索工具注册' \
  --prompt '总结 ToolRegistry 如何注册内置工具' \
  --subagent-type explore
python zds/tools/task_tool.py \
  --description '后台调研' \
  --prompt '...' \
  --subagent-type general \
  --background --json
```

### 库调用 / 注入执行器

```python
from task_tool import execute

def runner(prompt: str, subagent_type: str) -> str:
    return f"假执行：{subagent_type} <- {prompt[:40]}"

print(execute("短描述", "完整任务", "explore", runner=runner).model_text())
```

### 注意

- 后台模式返回「已启动」提示，不轮询
- 可用 `--store-dir` 把任务 JSON 落盘便于观察

---

## skill

实现：[`skill_tool.py`](skill_tool.py)  
对照：`packages/core/src/tool/skill.ts`、`packages/opencode/src/tool/skill.ts`

### 作用

按名称加载 skill（`SKILL.md`），把指令与相关文件列表注入上下文。

### 参数

| 字段 | 必填 | 说明 |
|---|---|---|
| `name` | 是 | skill 名称（须在可用列表中） |

### 扫描路径

- `.opencode/skills/**/SKILL.md`
- `.opencode/skill/**/SKILL.md`
- `skills/**/SKILL.md`

### 命令行

```bash
python zds/tools/skill_tool.py --schema
python zds/tools/skill_tool.py --list
python zds/tools/skill_tool.py effect
python zds/tools/skill_tool.py effect --json
```

### 库调用

```python
from skill_tool import execute, list_skills
print(list_skills("."))
print(execute("effect").model_text()[:500])
```

### 注意

- 同目录最多抽样 10 个附属文件
- frontmatter 里的 `name` 优先，否则用父目录名

---

## question

实现：[`question_tool.py`](question_tool.py)  
对照：`packages/core/src/tool/question.ts`、`packages/opencode/src/tool/question.ts`

### 作用

执行中向用户提问，收集偏好、澄清歧义、做实现选择。

### 参数

`questions`：问题数组。每项可含：

| 字段 | 说明 |
|---|---|
| `question` | 问题文本 |
| `options` | 选项标签列表 |
| `multiple` | 是否多选 |
| `custom` | 是否允许自行输入（默认 true） |

### 命令行

```bash
python zds/tools/question_tool.py --schema

# 交互提问
python zds/tools/question_tool.py --question '要用哪个包管理器？'

# 非交互（脚本/测试）
python zds/tools/question_tool.py \
  --questions-json '[{"question":"选框架","options":["React（推荐）","Vue"],"custom":true}]' \
  --answers-json '[["React（推荐）"]]' \
  --json
```

### 库调用

```python
from question_tool import execute
result = execute(
    [{"question": "部署到哪？", "options": ["本地", "云端（推荐）"]}],
    answers=[["云端（推荐）"]],
)
print(result.model_text())
```

### 注意

- 推荐选项应放第一位，并在标签加「（推荐）」
- `custom=true` 时不要再手写 Other；本版会自动加「自行输入」
