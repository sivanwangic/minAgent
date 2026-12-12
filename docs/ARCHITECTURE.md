# minAgent 架构与 Agent Loop 设计文档

`minAgent` 是一个仅依赖 Python 3 标准库的轻量级 AI 编程 Agent，兼容 OpenAI Chat Completions + Tool Calling 协议。本文档详细说明当前版本的模块化分层设计、核心执行链路，以及 **Agent Loop（双层循环）** 的实现细节。

---

## 1. 整体分层与解耦设计

重构后的代码采用**端口-适配器（Ports & Adapters）**思路，将“编排循环”与“配置、网络、工具、终端渲染、CLI 入口”解耦：

```mermaid
flowchart TD
    Entry["agent.py / minagent/__main__.py"] --> CLI["minagent/cli.py (CLI & REPL)"]
    CLI --> Config["minagent/config.py (AgentConfig)"]
    CLI --> Core["minagent/core.py (CodingAgent)"]
    CLI --> API["minagent/api.py (OpenAICompatibleClient)"]
    CLI --> Tools["minagent/tools.py (ToolRegistry)"]
    CLI --> TUI["minagent/tui.py (TerminalUI)"]

    Core -->|"LLMClient Protocol"| API
    Core -->|"ToolRegistry"| Tools
    Core -->|"AgentUI Protocol"| TUI
```

### 各模块职责一览

| 模块 | 核心类型/函数 | 职责 | 对外部的依赖 |
| :--- | :--- | :--- | :--- |
| [minagent/config.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/config.py) | `AgentConfig`, `load_config`, `load_dotenv` | 集中管理所有可调参数，按优先级合并配置 | Python stdlib (`os`, `dataclasses`, `pathlib`) |
| [minagent/api.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/api.py) | `LLMClient`, `OpenAICompatibleClient` | 对接 `/chat/completions`，组装请求体并处理 HTTP/网络错误 | Python stdlib (`urllib`, `json`) |
| [minagent/tools.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/tools.py) | `ToolSpec`, `ToolRegistry`, `create_default_registry` | 统一维护工具 Schema、工作区安全边界校验与执行分发 | Python stdlib (`subprocess`, `json`, `pathlib`) |
| [minagent/tui.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/tui.py) | `AgentUI`, `TerminalUI`, `SilentUI` | 控制 ANSI 配色、工具调用预览、摘要展示与用户输入读取 | Python stdlib (`sys`, `pathlib`) |
| [minagent/core.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/core.py) | `CodingAgent` | 维护对话历史 `messages`，驱动 `LLM <-> Tool` 核心循环 | 仅依赖抽象接口与配置 |
| [minagent/cli.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/cli.py) | `build_parser`, `create_agent`, `run_repl`, `main` | 解析命令行参数、装配依赖、运行单次任务或交互式 REPL | 协调上述各模块 |
| [agent.py](file:///home/w00949819/Documents/Proj/minAgent/agent.py) | `__main__` 包装入口 | 保持 `python3 agent.py` 的直接执行方式 | 调用 `minagent.cli.main` |

---

## 2. 核心重点：Agent Loop 设计详解

`minAgent` 的运行由**外层交互循环（REPL Loop）**和**内层自主执行循环（Agent Loop）**共同构成。

### 2.1 双层循环协作关系

- **外层循环 — 用户会话循环**：位于 [minagent/cli.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/cli.py#L124-L145) 的 `run_repl()`。负责“人 -> Agent”的逐轮对话，处理 `/clear`、`/model`、`/tools`、`/config`、`/help`、`/exit` 等控制命令；若是单次命令行模式（传入位置参数 `prompt`），则跳过外层循环，直接执行一次内层循环后退出。
- **内层循环 — 自主编码循环**：位于 [minagent/core.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/core.py#L39-L74) 的 `CodingAgent.run_turn()`。负责“Agent -> LLM <-> Tools”的多步推理、代码读写与验证，直到任务完成或触达步数上限。

### 2.2 内层 Agent Loop 时序流程

```mermaid
sequenceDiagram
    participant User as "User / REPL"
    participant Agent as "CodingAgent.run_turn"
    participant LLM as "LLMClient.chat"
    participant Tools as "ToolRegistry.execute"
    participant UI as "AgentUI"

    User->>Agent: "run_turn(user_prompt)"
    Note over Agent: "记录 snapshot_len = len(messages)"
    Note over Agent: "追加 {role: user, content: user_prompt}"

    loop "最多 max_turns 次 (默认 20)"
        Agent->>LLM: "chat(messages, tools_schema, model)"
        LLM-->>Agent: "assistant_msg"
        Note over Agent: "追加 assistant_msg 到 messages"

        alt "assistant_msg 没有 tool_calls"
            Agent-->>User: "返回 assistant_msg.content (循环结束)"
        else "assistant_msg 包含 tool_calls"
            loop "遍历本次返回的每个 call"
                Agent->>UI: "show_tool_call(name, preview_args)"
                Agent->>Tools: "execute(name, raw_args)"
                Tools-->>Agent: "result 字符串 (含错误信息)"
                Agent->>UI: "show_tool_result(name, result)"
                Note over Agent: "追加 {role: tool, tool_call_id, content: result}"
            end
        end
    end

    Agent-->>User: "返回 max_turns 到达提示"
```

### 2.3 上下文 `messages` 的演进结构

一次典型的编码任务（例如“写一个脚本并测试”）中，`CodingAgent.messages` 在内存中的实际演进如下：

1. **初始化（`CodingAgent.reset`）**：
   - `[0] {"role": "system", "content": "...工作区路径与工作流约束..."}`
2. **用户发起任务**：
   - `[1] {"role": "user", "content": "写一个 fib.py 并运行测试"}`
3. **第 1 轮 LLM 决策（请求写文件）**：
   - `[2] {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "write_file", ...}}]}`
   - `[3] {"role": "tool", "tool_call_id": "call_1", "content": "Wrote 87 chars to fib.py"}`
4. **第 2 轮 LLM 决策（请求执行命令）**：
   - `[4] {"role": "assistant", "tool_calls": [{"id": "call_2", "function": {"name": "run_cmd", ...}}]}`
   - `[5] {"role": "tool", "tool_call_id": "call_2", "content": "exit_code=0\nstdout:\n13"}`
5. **第 3 轮 LLM 收尾（无 `tool_calls`，Loop 退出）**：
   - `[6] {"role": "assistant", "content": "已创建 fib.py 并验证通过。"}`

### 2.4 循环中的三个关键工程保障

1. **异常快照回滚（原子性保护）**
   - 在 `run_turn()` 开头记录 `snapshot_len = len(self.messages)`（[minagent/core.py#L41](file:///home/w00949819/Documents/Proj/minAgent/minagent/core.py#L41)）。
   - 如果在第 2 轮调用 LLM 时网络超时或返回 HTTP 4xx/5xx，`except Exception:` 会执行 `del self.messages[snapshot_len:]`（[minagent/core.py#L70-L72](file:///home/w00949819/Documents/Proj/minAgent/minagent/core.py#L70-L72)），整轮回滚到调用前的状态。
   - **原因**：OpenAI 协议要求每条包含 `tool_calls` 的 `assistant` 消息后面必须紧跟对应的 `tool` 响应消息；如果中途失败不回滚，后续继续对话会因消息序列残缺而持续报错。
2. **错误内化为工具结果（Self-Correction）**
   - `ToolRegistry.execute()` 捕获参数 JSON 解析失败、未知工具名、文件不存在、`edit_file` 匹配次数不为 1、路径越界或命令超时等异常，统一转为 `"Error: ..."` 字符串返回给模型（[minagent/tools.py#L47-L62](file:///home/w00949819/Documents/Proj/minAgent/minagent/tools.py#L47-L62)）。
   - 模型在下一轮 Loop 中看到错误提示后，可以自主修正参数（例如先 `read_file` 查看上下文再重新 `edit_file`），而不会让整个程序崩溃退出。
3. **上限防死循环（`max_turns`）**
   - 通过 `for _ in range(self.config.max_turns):` 严格限制单次用户请求最多迭代 `max_turns` 轮（默认 20），防止模型在反复试错时陷入无限消耗 Token 的死循环。

---

## 3. 各解耦层实现细节

### 3.1 统一配置中心（[minagent/config.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/config.py)）

所有运行参数集中定义在 `AgentConfig` 数据类中，加载优先级为：

$$\text{CLI 命令行参数} > \text{进程环境变量} > \text{.env 文件} > \text{AgentConfig 默认值}$$

| 分类 | 配置字段 | 环境变量 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **API** | `base_url` | `OPENAI_BASE_URL` | `https://uni-api.cstcloud.cn/v1` | OpenAI 兼容接口地址 |
| **API** | `api_key` | `OPENAI_API_KEY` | `""` | API 密钥（必填） |
| **API** | `model` | `OPENAI_MODEL` | `deepseek-v4-flash` | 模型名称 |
| **API** | `api_timeout` | `MINAGENT_API_TIMEOUT` | `90` | 单次 HTTP 请求超时（秒） |
| **API** | `temperature` | `MINAGENT_TEMPERATURE` | `None` | 采样温度（未设置时不传） |
| **API** | `max_tokens` | `MINAGENT_MAX_TOKENS` | `None` | 最大生成 Token（未设置时不传） |
| **Loop** | `workspace` | `MINAGENT_WORKSPACE` | `.`（自动 `resolve()`） | Agent 允许操作的工作目录 |
| **Loop** | `max_turns` | `MINAGENT_MAX_TURNS` | `20` | 单次任务最大 Loop 轮数 |
| **Loop** | `system_prompt` | `MINAGENT_SYSTEM_PROMPT` | `DEFAULT_SYSTEM_PROMPT` | 系统提示词模板（含 `{workspace}`） |
| **Tools** | `max_output_chars` | `MINAGENT_MAX_OUTPUT_CHARS` | `8000` | 工具输出截断上限（防撑爆上下文） |
| **Tools** | `read_default_lines` | `MINAGENT_READ_DEFAULT_LINES` | `200` | `read_file` 默认最大读取行数 |
| **Tools** | `cmd_default_timeout` | `MINAGENT_CMD_TIMEOUT` | `30` | `run_cmd` 默认超时（秒） |
| **Tools** | `cmd_max_timeout` | `MINAGENT_CMD_MAX_TIMEOUT` | `120` | `run_cmd` 允许的最大超时上限 |
| **TUI** | `color_mode` | `MINAGENT_COLOR` | `auto` | 终端着色模式：`auto` / `always` / `never` |
| **TUI** | `tool_preview_chars` | `MINAGENT_TOOL_PREVIEW_CHARS` | `100` | 工具调用参数与摘要的单行截断长度 |
| **TUI** | `show_tool_results` | `MINAGENT_SHOW_TOOL_RESULTS` | `false` | 是否打印 `[done] tool -> 首行摘要` |

### 3.2 API 对接层（[minagent/api.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/api.py)）

- 通过 `LLMClient` Protocol 约定唯一方法 `chat(messages, tools, model) -> dict`。
- `OpenAICompatibleClient` 使用标准库 `urllib.request` 发送 `POST {base_url}/chat/completions`，并支持注入自定义 `transport`（方便单元测试在不启动 HTTP 服务的情况下校验完整请求体和 URL）。

### 3.3 工具注册与安全隔离（[minagent/tools.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/tools.py)）

- **单一数据源设计**：每个工具由 `ToolSpec(name, description, parameters, handler)` 描述，`ToolRegistry` 自动从同一份注册表生成 OpenAI `tools` Schema 并完成调用分发，避免 Schema 与执行字典不同步。
- **内置 4 个核心工具**：
  - `read_file(path, start_line=1, end_line=None)`：带行号读取文件。
  - `write_file(path, content)`：创建或覆盖文件（自动创建父目录）。
  - `edit_file(path, old_str, new_str)`：精确唯一子串替换（匹配 0 次或多次都会报错要求补充上下文）。
  - `run_cmd(command, timeout=None)`：在工作目录执行 Shell 命令并返回 `exit_code`、`stdout`、`stderr`。
- **路径逃逸拦截**：`_resolve_path()` 将路径相对 `workspace` 解析后校验是否仍在工作目录子树内，阻止通过 `../` 访问工作区外的文件。

### 3.4 TUI 外观与输出层（[minagent/tui.py](file:///home/w00949819/Documents/Proj/minAgent/minagent/tui.py)）

- 核心循环通过 `AgentUI` 协议报告生命周期事件（`show_tool_call`、`show_tool_result`、`show_reply`、`show_info`、`show_error`），完全不直接调用 `print()` 或拼接 ANSI 转义码。
- `TerminalUI` 根据 `color_mode` 和 `isatty()` 决定是否输出 ANSI 颜色；`SilentUI` 则用于单元测试或无头脚本嵌入。

---

## 4. 扩展方式

1. **新增一个工具**：构造一个 `ToolSpec` 并调用 `registry.register(spec)`，无需修改 `CodingAgent` 或 API 层。
2. **接入自定义 UI（如 WebSocket / GUI / 日志收集器）**：实现 `AgentUI` 协议的 7 个方法并传给 `create_agent(config, ui=custom_ui)`。
3. **接入非 OpenAI 格式的模型后端**：实现 `LLMClient.chat(messages, tools, model)` 并直接传入 `CodingAgent(config, client, registry, ui)`。
4. **程序内无头调用示例**：
   ```python
   from pathlib import Path
   from minagent import AgentConfig, CodingAgent, OpenAICompatibleClient, SilentUI, create_default_registry

   cfg = AgentConfig(api_key="...", workspace=Path(".").resolve())
   agent = CodingAgent(
       config=cfg,
       client=OpenAICompatibleClient(cfg.base_url, cfg.api_key),
       registry=create_default_registry(cfg.workspace),
       ui=SilentUI(),
   )
   answer = agent.run_turn("检查当前目录并总结项目结构")
   ```
