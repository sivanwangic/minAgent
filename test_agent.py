"""Unit tests for the modular minAgent architecture."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from minagent.api import OpenAICompatibleClient
from minagent.cli import build_parser, handle_slash_command
from minagent.config import AgentConfig, load_config, load_dotenv
from minagent.core import CodingAgent
from minagent.tools import ToolRegistry, ToolSpec, create_default_registry
from minagent.tui import SilentUI, TerminalUI


class TestConfig(unittest.TestCase):
    def test_load_dotenv_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            env_file = ws / ".env"
            env_file.write_text(
                'OPENAI_API_KEY="from-dotenv"\nMINAGENT_MAX_TURNS=12\nMINAGENT_COLOR=always\n',
                encoding="utf-8",
            )
            saved = {k: os.environ.get(k) for k in ("OPENAI_API_KEY", "MINAGENT_MAX_TURNS", "MINAGENT_COLOR")}
            try:
                for k in saved:
                    os.environ.pop(k, None)
                os.environ["MINAGENT_MAX_TURNS"] = "15"  # env overrides .env
                cfg = load_config(
                    overrides={"model": "qwen3.5", "workspace": ws},
                    env_files=[env_file],
                )
                self.assertEqual(cfg.api_key, "from-dotenv")
                self.assertEqual(cfg.max_turns, 15)
                self.assertEqual(cfg.color_mode, "always")
                self.assertEqual(cfg.model, "qwen3.5")
                self.assertEqual(cfg.workspace, ws.resolve())
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_invalid_color_mode_raises(self) -> None:
        with self.assertRaises(ValueError):
            load_config(overrides={"color_mode": "rainbow"})


class TestApiClient(unittest.TestCase):
    def test_client_payload_and_response(self) -> None:
        captured = {}

        def fake_transport(req, timeout):
            captured["url"] = req.full_url
            captured["timeout"] = timeout
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode("utf-8")

        client = OpenAICompatibleClient(
            base_url="https://example.com/v1/",
            api_key="secret",
            timeout=45,
            temperature=0.2,
            max_tokens=512,
            transport=fake_transport,
        )
        msg = client.chat([{"role": "user", "content": "hi"}], tools=[], model="m1")
        self.assertEqual(msg["content"], "ok")
        self.assertEqual(captured["url"], "https://example.com/v1/chat/completions")
        self.assertEqual(captured["timeout"], 45)
        self.assertEqual(captured["body"]["temperature"], 0.2)
        self.assertEqual(captured["body"]["max_tokens"], 512)


class TestTools(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.registry = create_default_registry(self.ws, max_output_chars=200)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_write_read_edit_cycle(self) -> None:
        self.assertIn("Wrote", self.registry.execute("write_file", '{"path": "a.py", "content": "x = 1\\n"}'))
        self.assertIn("1 | x = 1", self.registry.execute("read_file", '{"path": "a.py"}'))
        self.assertEqual(
            self.registry.execute("edit_file", '{"path": "a.py", "old_str": "x = 1", "new_str": "x = 42"}'),
            "Edited a.py",
        )
        self.assertEqual((self.ws / "a.py").read_text(encoding="utf-8"), "x = 42\n")

    def test_edit_rejects_missing_or_ambiguous(self) -> None:
        (self.ws / "dup.txt").write_text("foo\nfoo\n", encoding="utf-8")
        self.assertIn("not found", self.registry.execute("edit_file", '{"path": "dup.txt", "old_str": "bar", "new_str": "baz"}'))
        self.assertIn("matched 2 times", self.registry.execute("edit_file", '{"path": "dup.txt", "old_str": "foo", "new_str": "baz"}'))

    def test_path_escape_blocked(self) -> None:
        self.assertIn("escapes workspace", self.registry.execute("read_file", '{"path": "../etc/passwd"}'))

    def test_run_cmd_and_custom_tool(self) -> None:
        res = self.registry.execute("run_cmd", '{"command": "python3 -c \'print(2 + 3)\'"}')
        self.assertIn("exit_code=0", res)
        self.assertIn("5", res)

        custom = ToolRegistry()
        custom.register(ToolSpec(name="ping", description="Ping", parameters={"type": "object"}, handler=lambda: "pong"))
        self.assertEqual(custom.execute("ping", "{}"), "pong")
        self.assertEqual(custom.to_openai_tools()[0]["function"]["name"], "ping")


class TestTuiAndCoreAndCli(unittest.TestCase):
    def test_tui_color_and_preview(self) -> None:
        out = io.StringIO()
        ui_plain = TerminalUI(color_mode="never", tool_preview_chars=20, show_tool_results=True, out=out)
        ui_plain.show_tool_call("read_file", '{"path": "very_long_filename_here.py"}')
        ui_plain.show_tool_result("read_file", "line1\nline2")
        rendered = out.getvalue()
        self.assertNotIn("\033[", rendered)
        self.assertIn("...", rendered)
        self.assertIn("[done] read_file -> line1", rendered)

        out_color = io.StringIO()
        ui_color = TerminalUI(color_mode="always", out=out_color)
        ui_color.show_info("hello")
        self.assertIn("\033[33mhello\033[0m", out_color.getvalue())

    def test_core_agent_loop_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cfg = AgentConfig(workspace=ws, api_key="k", model="mock")
            registry = create_default_registry(ws)

            class FakeClient:
                def __init__(self) -> None:
                    self.step = 0

                def chat(self, messages, tools, model):
                    self.step += 1
                    if self.step == 1:
                        return {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "write_file", "arguments": '{"path": "ok.txt", "content": "hi"}'},
                                }
                            ],
                        }
                    if self.step == 2:
                        return {"role": "assistant", "content": "done"}
                    raise RuntimeError("boom")

            agent = CodingAgent(cfg, FakeClient(), registry, SilentUI())
            self.assertEqual(agent.run_turn("write ok.txt"), "done")
            self.assertEqual((ws / "ok.txt").read_text(encoding="utf-8"), "hi")

            msg_count_before = len(agent.messages)
            with self.assertRaises(RuntimeError):
                agent.run_turn("trigger error")
            self.assertEqual(len(agent.messages), msg_count_before)

    def test_cli_parser_and_slash_commands(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["-m", "qwen3.5", "--temperature", "0.1", "--color", "never", "hello"])
        self.assertEqual(args.model, "qwen3.5")
        self.assertEqual(args.temperature, 0.1)
        self.assertEqual(args.color_mode, "never")
        self.assertEqual(args.prompt, ["hello"])

        out = io.StringIO()
        ui = TerminalUI(color_mode="never", out=out)
        cfg = AgentConfig(api_key="1234567890abcdef")
        agent = CodingAgent(cfg, OpenAICompatibleClient(cfg.base_url, cfg.api_key), create_default_registry(Path(".")), ui)
        self.assertEqual(handle_slash_command("/model qwen3.5", agent, ui), (True, False))
        self.assertEqual(agent.config.model, "qwen3.5")
        self.assertEqual(handle_slash_command("/config", agent, ui), (True, False))
        self.assertIn("1234...cdef", out.getvalue())
        self.assertEqual(handle_slash_command("/exit", agent, ui), (True, True))


if __name__ == "__main__":
    unittest.main()
