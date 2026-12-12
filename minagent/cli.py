"""CLI argument parsing and interactive REPL loop."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .api import OpenAICompatibleClient
from .config import AgentConfig, load_config
from .core import CodingAgent
from .tools import create_default_registry
from .tui import AgentUI, TerminalUI

HELP_TEXT = (
    "Commands:\n"
    "  /clear          Reset conversation history\n"
    "  /model <name>   Switch active LLM model\n"
    "  /tools          List registered tools\n"
    "  /config         Show current runtime configuration\n"
    "  /help           Show this help message\n"
    "  /exit           Exit minAgent"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Minimal AI Coding Agent")
    parser.add_argument("prompt", nargs="*", help="One-shot task prompt (omit for interactive REPL).")
    parser.add_argument("-C", "--cwd", dest="workspace", default=None, help="Workspace directory.")
    parser.add_argument("-m", "--model", default=None, help="Model name.")
    parser.add_argument("--base-url", default=None, help="OpenAI-compatible API base URL.")
    parser.add_argument("--api-key", default=None, help="API key (overrides env/.env).")
    parser.add_argument("--max-turns", type=int, default=None, help="Max LLM/tool iterations per turn.")
    parser.add_argument("--temperature", type=float, default=None, help="Sampling temperature.")
    parser.add_argument("--max-tokens", type=int, default=None, help="Max completion tokens.")
    parser.add_argument("--api-timeout", type=int, default=None, help="API request timeout in seconds.")
    parser.add_argument("--max-output-chars", type=int, default=None, help="Tool output truncation limit.")
    parser.add_argument("--color", dest="color_mode", choices=["auto", "always", "never"], default=None)
    parser.add_argument(
        "--show-tool-results",
        action="store_true",
        default=None,
        help="Print a compact summary line for each tool result.",
    )
    return parser


def _mask_key(api_key: str) -> str:
    if len(api_key) <= 8:
        return "****"
    return f"{api_key[:4]}...{api_key[-4:]}"


def create_agent(config: AgentConfig, ui: AgentUI | None = None) -> CodingAgent:
    """Wire together config, API client, tool registry, UI, and core CodingAgent."""
    active_ui = ui or TerminalUI(
        color_mode=config.color_mode,
        tool_preview_chars=config.tool_preview_chars,
        show_tool_results=config.show_tool_results,
    )
    client = OpenAICompatibleClient(
        base_url=config.base_url,
        api_key=config.api_key,
        timeout=config.api_timeout,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
    )
    registry = create_default_registry(
        workspace=config.workspace,
        max_output_chars=config.max_output_chars,
        read_default_lines=config.read_default_lines,
        cmd_default_timeout=config.cmd_default_timeout,
        cmd_max_timeout=config.cmd_max_timeout,
    )
    return CodingAgent(config=config, client=client, registry=registry, ui=active_ui)


def handle_slash_command(raw_input: str, agent: CodingAgent, ui: AgentUI) -> tuple[bool, bool]:
    """Process REPL slash commands. Returns (handled, should_exit)."""
    if not raw_input.startswith("/"):
        return False, False

    cmd, _, arg = raw_input.partition(" ")
    arg = arg.strip()

    if cmd in {"/exit", "/quit"}:
        return True, True
    if cmd == "/clear":
        agent.reset()
        ui.show_info("Conversation cleared.")
        return True, False
    if cmd == "/model":
        if not arg:
            ui.show_info(f"Current model: {agent.config.model}")
        else:
            agent.set_model(arg)
            ui.show_info(f"Switched model to: {agent.config.model}")
        return True, False
    if cmd == "/tools":
        ui.show_info("Registered tools: " + ", ".join(agent.registry.names()))
        return True, False
    if cmd == "/config":
        cfg = agent.config
        summary = (
            f"base_url={cfg.base_url}\n"
            f"api_key={_mask_key(cfg.api_key)}\n"
            f"model={cfg.model}\n"
            f"workspace={cfg.workspace}\n"
            f"max_turns={cfg.max_turns}, api_timeout={cfg.api_timeout}s, "
            f"temperature={cfg.temperature}, max_tokens={cfg.max_tokens}\n"
            f"max_output_chars={cfg.max_output_chars}, color_mode={cfg.color_mode}, "
            f"show_tool_results={cfg.show_tool_results}"
        )
        ui.show_info(summary)
        return True, False
    if cmd == "/help":
        ui.show_info(HELP_TEXT)
        return True, False

    ui.show_error(f"Unknown command: {cmd} (try /help)")
    return True, False


def run_repl(agent: CodingAgent, ui: AgentUI) -> int:
    ui.show_banner(agent.config.model, agent.config.workspace, agent.registry.names())
    while True:
        user_input = ui.read_user_input()
        if user_input is None:
            ui.show_reply("\nBye.")
            break
        if not user_input:
            continue

        handled, should_exit = handle_slash_command(user_input, agent, ui)
        if should_exit:
            break
        if handled:
            continue

        try:
            reply = agent.run_turn(user_input)
            ui.show_reply("\n" + reply)
        except Exception as exc:
            ui.show_error(str(exc))
    return 0


def main(argv: list[str] | None = None, root_dir: Path | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    overrides: dict[str, Any] = vars(args).copy()
    prompt_parts: list[str] = overrides.pop("prompt", [])

    project_root = root_dir or Path(__file__).resolve().parent.parent
    env_files = [project_root / ".env", Path.cwd() / ".env"]
    try:
        config = load_config(overrides=overrides, env_files=env_files)
    except ValueError as exc:
        TerminalUI().show_error(str(exc))
        return 1

    ui = TerminalUI(
        color_mode=config.color_mode,
        tool_preview_chars=config.tool_preview_chars,
        show_tool_results=config.show_tool_results,
    )

    if not config.api_key:
        ui.show_error("OPENAI_API_KEY is not set (use --api-key, env var, or .env).")
        return 1
    if not config.workspace.is_dir():
        ui.show_error(f"Workspace is not a directory: {config.workspace}")
        return 1

    agent = create_agent(config, ui=ui)
    if prompt_parts:
        try:
            reply = agent.run_turn(" ".join(prompt_parts))
            ui.show_reply(reply)
            return 0
        except Exception as exc:
            ui.show_error(str(exc))
            return 1

    return run_repl(agent, ui)
