"""Terminal UI presentation and output rendering layer."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol, TextIO


class AgentUI(Protocol):
    """Presentation interface decoupled from the core agent loop."""

    def show_banner(self, model: str, workspace: Path, tool_names: list[str]) -> None: ...
    def show_tool_call(self, name: str, raw_args: str) -> None: ...
    def show_tool_result(self, name: str, result: str) -> None: ...
    def show_reply(self, text: str) -> None: ...
    def show_info(self, text: str) -> None: ...
    def show_error(self, text: str) -> None: ...
    def read_user_input(self) -> str | None: ...


class TerminalUI:
    """Configurable ANSI terminal UI for interactive and one-shot modes."""

    def __init__(
        self,
        color_mode: str = "auto",
        tool_preview_chars: int = 100,
        show_tool_results: bool = False,
        out: TextIO | None = None,
        err: TextIO | None = None,
    ) -> None:
        self.color_mode = color_mode
        self.tool_preview_chars = max(20, tool_preview_chars)
        self.show_tool_results = show_tool_results
        self.out = out or sys.stdout
        self.err = err or sys.stderr

    def _use_color(self, stream: TextIO) -> bool:
        if self.color_mode == "always":
            return True
        if self.color_mode == "never":
            return False
        return hasattr(stream, "isatty") and stream.isatty()

    def style(self, text: str, ansi_code: str, stream: TextIO | None = None) -> str:
        target = stream or self.out
        return f"\033[{ansi_code}m{text}\033[0m" if self._use_color(target) else text

    def show_banner(self, model: str, workspace: Path, tool_names: list[str]) -> None:
        tools_str = ", ".join(tool_names)
        print(self.style(f"minAgent | model={model} | workspace={workspace}", "1;32"), file=self.out)
        print(self.style(f"Tools: {tools_str}", "2"), file=self.out)
        print("Commands: /clear, /model <name>, /tools, /config, /help, /exit", file=self.out)

    def show_tool_call(self, name: str, raw_args: str) -> None:
        compact = " ".join(raw_args.split())
        if len(compact) > self.tool_preview_chars:
            compact = compact[: self.tool_preview_chars] + "..."
        print(self.style(f"  [tool] {name}({compact})", "36"), file=self.out)

    def show_tool_result(self, name: str, result: str) -> None:
        if not self.show_tool_results:
            return
        first_line = result.splitlines()[0] if result else ""
        if len(first_line) > self.tool_preview_chars:
            first_line = first_line[: self.tool_preview_chars] + "..."
        print(self.style(f"  [done] {name} -> {first_line}", "2"), file=self.out)

    def show_reply(self, text: str) -> None:
        print(text, file=self.out)

    def show_info(self, text: str) -> None:
        print(self.style(text, "33"), file=self.out)

    def show_error(self, text: str) -> None:
        print(self.style(f"Error: {text}", "31", self.err), file=self.err)

    def read_user_input(self) -> str | None:
        try:
            prompt = self.style("\n> ", "1;34")
            return input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            return None


class SilentUI:
    """No-op UI useful for tests or headless embedding."""

    def show_banner(self, model: str, workspace: Path, tool_names: list[str]) -> None:
        pass

    def show_tool_call(self, name: str, raw_args: str) -> None:
        pass

    def show_tool_result(self, name: str, result: str) -> None:
        pass

    def show_reply(self, text: str) -> None:
        pass

    def show_info(self, text: str) -> None:
        pass

    def show_error(self, text: str) -> None:
        pass

    def read_user_input(self) -> str | None:
        return None
