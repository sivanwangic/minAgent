# minAgent

一个零外部依赖（仅使用 Python 标准库）的模块化最小 AI 编程 Agent，兼容 OpenAI Chat Completions + Tool Calling 接口。

## 模块结构（解耦设计）

- `minagent/config.py`：统一配置中心（`AgentConfig` + `load_config`），集中管理 API、Agent 循环、工具限制、TUI 输出等所有参数（支持 `CLI > 环境变量 > .env > 默认值`）。
- `minagent/api.py`：LLM API 对接层（`LLMClient` 协议与 `OpenAICompatibleClient` 实现）。
- `minagent/tools.py`：工具定义与注册中心（`ToolSpec` + `ToolRegistry`），内置 `read_file`、`write_file`、`edit_file`、`run_cmd`。
- `minagent/tui.py`：TUI 外观与输出层（`AgentUI` 协议、`TerminalUI` 与无头 `SilentUI`）。
- `minagent/core.py`：纯净的 Agent 核心编排循环（`CodingAgent`）。
- `minagent/cli.py` & `agent.py`：CLI 参数解析与交互式 REPL。

更详细的架构说明、模块职责与 **Agent Loop（双层循环）** 原理见：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 快速开始

### 交互式运行

```bash
python3 agent.py
# 或
python3 -m minagent
```

交互模式支持命令：
- `/clear`：清空当前对话上下文
- `/model <name>`：切换模型（如 `qwen3.5`、`deepseek-v4-flash`、`minimax-m27`）
- `/tools`：查看当前已注册的工具
- `/config`：查看当前生效的配置参数（API Key 自动脱敏）
- `/help`：显示帮助
- `/exit`：退出

### 单次任务运行

```bash
python3 agent.py "写一个计算素数的 Python 脚本并运行测试"
python3 agent.py -C /path/to/project -m qwen3.5 --show-tool-results "检查项目并修复测试错误"
```

## 统一配置项

所有参数均可通过 `.env` / 环境变量或 CLI 参数统一控制（完整列表见 `.env.example`）：

- **API**：`OPENAI_BASE_URL`、`OPENAI_API_KEY`、`OPENAI_MODEL`、`MINAGENT_API_TIMEOUT`、`MINAGENT_TEMPERATURE`、`MINAGENT_MAX_TOKENS`
- **Agent 循环**：`MINAGENT_WORKSPACE`、`MINAGENT_MAX_TURNS`、`MINAGENT_SYSTEM_PROMPT`
- **工具限制**：`MINAGENT_MAX_OUTPUT_CHARS`、`MINAGENT_READ_DEFAULT_LINES`、`MINAGENT_CMD_TIMEOUT`、`MINAGENT_CMD_MAX_TIMEOUT`
- **TUI 外观**：`MINAGENT_COLOR`（`auto`/`always`/`never`）、`MINAGENT_TOOL_PREVIEW_CHARS`、`MINAGENT_SHOW_TOOL_RESULTS`

## 运行单元测试

```bash
python3 -m unittest test_agent.py -v
```
