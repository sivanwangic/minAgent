"""Centralized configuration loading for minAgent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_SYSTEM_PROMPT = """You are a minimal, precise AI coding assistant working in: {workspace}
Use the provided tools to inspect files, write or edit code, and run commands/tests.
Workflow:
1. Explore the workspace and read relevant files before making changes.
2. Prefer edit_file for surgical edits and write_file for new files.
3. Run tests or verification commands with run_cmd after changes.
4. Keep your final response concise and grounded only in observed tool outputs."""


@dataclass
class AgentConfig:
    """Unified runtime configuration across API, agent loop, tools, and TUI."""

    # API settings
    base_url: str = "https://uni-api.cstcloud.cn/v1"
    api_key: str = ""
    model: str = "deepseek-v4-flash"
    api_timeout: int = 90
    temperature: float | None = None
    max_tokens: int | None = None

    # Agent loop settings
    workspace: Path = Path(".")
    max_turns: int = 20
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    # Tool execution limits
    max_output_chars: int = 8000
    read_default_lines: int = 200
    cmd_default_timeout: int = 30
    cmd_max_timeout: int = 120

    # TUI presentation settings
    color_mode: str = "auto"  # auto | always | never
    tool_preview_chars: int = 100
    show_tool_results: bool = False


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file without overriding existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_optional_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return int(raw.strip())


def _env_optional_float(name: str) -> float | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return float(raw.strip())


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_config(
    overrides: dict[str, Any] | None = None,
    env_files: list[Path] | None = None,
) -> AgentConfig:
    """Build AgentConfig with precedence: overrides > env vars > .env files > defaults."""
    for path in env_files or []:
        load_dotenv(path)

    defaults = AgentConfig()
    cfg = AgentConfig(
        base_url=os.getenv("OPENAI_BASE_URL", defaults.base_url).strip(),
        api_key=os.getenv("OPENAI_API_KEY", defaults.api_key).strip(),
        model=os.getenv("OPENAI_MODEL", defaults.model).strip(),
        api_timeout=_env_int("MINAGENT_API_TIMEOUT", defaults.api_timeout),
        temperature=_env_optional_float("MINAGENT_TEMPERATURE"),
        max_tokens=_env_optional_int("MINAGENT_MAX_TOKENS"),
        workspace=Path(os.getenv("MINAGENT_WORKSPACE", str(defaults.workspace))),
        max_turns=_env_int("MINAGENT_MAX_TURNS", defaults.max_turns),
        system_prompt=os.getenv("MINAGENT_SYSTEM_PROMPT", defaults.system_prompt),
        max_output_chars=_env_int("MINAGENT_MAX_OUTPUT_CHARS", defaults.max_output_chars),
        read_default_lines=_env_int("MINAGENT_READ_DEFAULT_LINES", defaults.read_default_lines),
        cmd_default_timeout=_env_int("MINAGENT_CMD_TIMEOUT", defaults.cmd_default_timeout),
        cmd_max_timeout=_env_int("MINAGENT_CMD_MAX_TIMEOUT", defaults.cmd_max_timeout),
        color_mode=os.getenv("MINAGENT_COLOR", defaults.color_mode).strip().lower(),
        tool_preview_chars=_env_int("MINAGENT_TOOL_PREVIEW_CHARS", defaults.tool_preview_chars),
        show_tool_results=_env_bool("MINAGENT_SHOW_TOOL_RESULTS", defaults.show_tool_results),
    )

    for key, value in (overrides or {}).items():
        if value is not None and hasattr(cfg, key):
            setattr(cfg, key, value)

    cfg.workspace = Path(cfg.workspace).resolve()
    if cfg.color_mode not in {"auto", "always", "never"}:
        raise ValueError(f"Invalid color_mode: {cfg.color_mode}")
    return cfg
