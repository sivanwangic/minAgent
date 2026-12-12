"""Tool definitions, schema generation, and registry dispatch."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class ToolSpec:
    """Single tool definition combining OpenAI schema metadata and execution handler."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Registry that exposes OpenAI tool schemas and dispatches tool invocations."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [spec.to_openai_schema() for spec in self._tools.values()]

    def execute(self, name: str, raw_args: str | dict[str, Any] | None) -> str:
        spec = self._tools.get(name)
        if spec is None:
            return f"Error: unknown tool '{name}'"
        try:
            if isinstance(raw_args, dict):
                args = raw_args
            elif isinstance(raw_args, str) and raw_args.strip():
                args = json.loads(raw_args)
            else:
                args = {}
            if not isinstance(args, dict):
                return "Error: tool arguments must be a JSON object"
            return spec.handler(**args)
        except Exception as exc:
            return f"Error executing {name}: {exc}"


def _resolve_path(workspace: Path, raw_path: str) -> Path:
    """Resolve a path relative to workspace and block directory escape."""
    root = workspace.resolve()
    target = (root / raw_path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Path escapes workspace: {raw_path}")
    return target


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def create_default_registry(
    workspace: Path,
    max_output_chars: int = 8000,
    read_default_lines: int = 200,
    cmd_default_timeout: int = 30,
    cmd_max_timeout: int = 120,
) -> ToolRegistry:
    """Create the default coding tool registry bound to a workspace directory."""
    ws = workspace.resolve()
    registry = ToolRegistry()

    def read_file(path: str, start_line: int = 1, end_line: int | None = None) -> str:
        target = _resolve_path(ws, path)
        if not target.is_file():
            return f"Error: file not found: {path}"
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start_line)
        requested_end = end_line if end_line is not None else (start + read_default_lines - 1)
        end = min(len(lines), max(start, requested_end))
        if start > len(lines):
            return f"(file has {len(lines)} lines; requested {start}-{requested_end})"
        numbered = [f"{i} | {lines[i - 1]}" for i in range(start, end + 1)]
        header = f"[{path} lines {start}-{end} of {len(lines)}]\n"
        return _truncate(header + "\n".join(numbered), max_output_chars)

    def write_file(path: str, content: str) -> str:
        target = _resolve_path(ws, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to {path}"

    def edit_file(path: str, old_str: str, new_str: str) -> str:
        target = _resolve_path(ws, path)
        if not target.is_file():
            return f"Error: file not found: {path}"
        text = target.read_text(encoding="utf-8")
        count = text.count(old_str)
        if count == 0:
            return f"Error: old_str not found in {path}"
        if count > 1:
            return f"Error: old_str matched {count} times in {path}; provide more context"
        target.write_text(text.replace(old_str, new_str, 1), encoding="utf-8")
        return f"Edited {path}"

    def run_cmd(command: str, timeout: int | None = None) -> str:
        effective_timeout = max(1, min(timeout or cmd_default_timeout, cmd_max_timeout))
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=ws,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
        except subprocess.TimeoutExpired:
            return f"Error: command timed out after {effective_timeout}s"
        parts = [f"exit_code={proc.returncode}"]
        if proc.stdout:
            parts.append(f"stdout:\n{proc.stdout.rstrip()}")
        if proc.stderr:
            parts.append(f"stderr:\n{proc.stderr.rstrip()}")
        return _truncate("\n".join(parts), max_output_chars)

    registry.register(
        ToolSpec(
            name="read_file",
            description="Read a text file with line numbers.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "end_line": {
                        "type": "integer",
                        "description": f"1-based end line inclusive (default +{read_default_lines - 1} lines).",
                    },
                },
                "required": ["path"],
            },
            handler=read_file,
        )
    )
    registry.register(
        ToolSpec(
            name="write_file",
            description="Create or overwrite a text file.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace."},
                    "content": {"type": "string", "description": "Full file content."},
                },
                "required": ["path", "content"],
            },
            handler=write_file,
        )
    )
    registry.register(
        ToolSpec(
            name="edit_file",
            description="Replace a unique substring in an existing file.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace."},
                    "old_str": {"type": "string", "description": "Exact existing text to replace (must occur once)."},
                    "new_str": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_str", "new_str"],
            },
            handler=edit_file,
        )
    )
    registry.register(
        ToolSpec(
            name="run_cmd",
            description="Run a shell command in the workspace (e.g., ls, rg, python, pytest).",
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute."},
                    "timeout": {
                        "type": "integer",
                        "description": f"Timeout in seconds (default {cmd_default_timeout}, max {cmd_max_timeout}).",
                    },
                },
                "required": ["command"],
            },
            handler=run_cmd,
        )
    )
    return registry
