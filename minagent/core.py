"""Core coding agent orchestration loop."""

from __future__ import annotations

import json
from typing import Any

from .api import LLMClient
from .config import AgentConfig
from .tools import ToolRegistry
from .tui import AgentUI


class CodingAgent:
    """Orchestrates multi-turn LLM <-> tool execution without coupling to CLI, HTTP, or TUI."""

    def __init__(
        self,
        config: AgentConfig,
        client: LLMClient,
        registry: ToolRegistry,
        ui: AgentUI,
    ) -> None:
        self.config = config
        self.client = client
        self.registry = registry
        self.ui = ui
        self.messages: list[dict[str, Any]] = []
        self.reset()

    def reset(self) -> None:
        """Reset conversation history to the initial system prompt."""
        system_content = self.config.system_prompt.format(workspace=self.config.workspace)
        self.messages = [{"role": "system", "content": system_content}]

    def set_model(self, model: str) -> None:
        self.config.model = model.strip()

    def run_turn(self, user_prompt: str) -> str:
        """Execute one user turn across up to max_turns LLM/tool iterations."""
        snapshot_len = len(self.messages)
        self.messages.append({"role": "user", "content": user_prompt})
        tools_schema = self.registry.to_openai_tools()

        try:
            for _ in range(self.config.max_turns):
                assistant_msg = self.client.chat(self.messages, tools_schema, self.config.model)
                self.messages.append(assistant_msg)

                tool_calls = assistant_msg.get("tool_calls") or []
                if not tool_calls:
                    return (assistant_msg.get("content") or "").strip()

                for call in tool_calls:
                    fn_info = call.get("function") or {}
                    name = fn_info.get("name", "")
                    raw_args = fn_info.get("arguments", "{}")
                    preview_args = raw_args if isinstance(raw_args, str) else json.dumps(raw_args)
                    self.ui.show_tool_call(name, preview_args)

                    result = self.registry.execute(name, raw_args)
                    self.ui.show_tool_result(name, result)
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id", ""),
                            "content": result,
                        }
                    )
        except Exception:
            del self.messages[snapshot_len:]
            raise

        return "Stopped: reached max tool-call turns without a final response."
