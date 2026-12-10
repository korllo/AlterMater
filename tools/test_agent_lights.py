"""Regression tests for the desktop hook collector."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import agent_lights as relay


class AgentLightsTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(temp)
        self.enterContext(patch.object(relay, "HOME", self.directory / "relay"))
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.directory / "codex"),
                                     CLAUDE_CONFIG_DIR=str(self.directory / "claude")))

    def event(self, source, event, session="1", now=1000, **fields):
        relay.record(source, {"hook_event_name": event, "session_id": session,
                              "prompt": "private prompt", **fields}, now)

    def test_waiting_wins_and_stop_only_finishes_a_working_turn(self):
        self.event("claude", "UserPromptSubmit")
        self.assertEqual(relay.aggregate(1000), "working")
        self.event("claude", "PreToolUse", tool_name="AskUserQuestion")
        self.event("claude", "PostToolUse", tool_name="Read")
        self.event("claude", "Stop")
        self.event("codex", "UserPromptSubmit", turn_id="another")
        self.event("codex", "Stop", turn_id="another")
        self.assertEqual(relay.aggregate(1000), "waiting")
        self.event("claude", "PostToolUse", tool_name="AskUserQuestion")
        self.assertEqual(relay.aggregate(1000), "working")
        self.event("claude", "StopFailure")
        self.assertEqual(relay.aggregate(1000), "done")
        self.assertEqual(relay.aggregate(1091), "idle")
        self.assertNotIn(b"private prompt", (relay.HOME / "states.sqlite3").read_bytes())

    def test_old_codex_event_and_update_from_unrelated_tool_do_not_clear_wait(self):
        self.event("codex", "UserPromptSubmit", turn_id="current")
        self.event("codex", "PermissionRequest", turn_id="current", tool_name="Bash")
        self.event("codex", "PostToolUse", turn_id="old", tool_name="Bash")
        self.event("codex", "PostToolUse", turn_id="current", tool_name="Read")
        self.assertEqual(relay.aggregate(1000), "waiting")
        self.event("codex", "PostToolUse", turn_id="current", tool_name="Bash")
        self.assertEqual(relay.aggregate(1000), "working")
        self.event("codex", "Interrupt", turn_id="current")
        self.event("codex", "Stop", turn_id="current")
        self.assertEqual(relay.aggregate(1000), "idle")

    def test_installer_preserves_existing_hooks_and_removes_only_ours(self):
        for name in ("claude", "codex"):
            path = relay.hook_file(name)
            path.parent.mkdir()
            original = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "existing"}]}]}, "custom": True}
            path.write_text(json.dumps(original), encoding="utf-8")
            relay.install(name)
            self.assertEqual(len(json.loads(path.read_text())["hooks"]["Stop"]), 2)
            relay.install(name)
            self.assertEqual(len(list(path.parent.glob("*.bak"))), 1)
            relay.install(name, remove=True)
            self.assertEqual(json.loads(path.read_text()), original)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_windows_setup_uses_saved_pairing_and_retries_revoked_pairing(self):
        config = {"server": relay.PORTAL, "mac": "02:00:00:00:00:01", "token": "a" * 43}
        relay.save_pairing(config)
        with patch.object(relay, "run", side_effect=[relay.PairingRejected(), None]) as run, \
                patch.object(relay, "send") as send, \
                patch("builtins.input", return_value=config["mac"]), \
                patch.object(relay.getpass, "getpass", return_value="b" * 43):
            relay.windows_setup(False)
        self.assertEqual(run.call_count, 2)
        updated = dict(config, token="b" * 43)
        send.assert_called_once_with(updated, "idle")
        self.assertEqual(json.loads((relay.HOME / "pairing.json").read_bytes()), updated)
        for name in ("claude", "codex"):
            self.assertTrue(relay.hook_file(name).is_file())

    def test_pairing_does_not_save_rejected_token(self):
        denied = HTTPError(relay.PORTAL, 403, "Forbidden", None, None)
        with patch.object(relay, "send", side_effect=denied), \
                patch("builtins.input", return_value="02:00:00:00:00:01"), \
                patch.object(relay.getpass, "getpass", return_value="a" * 43):
            with self.assertRaises(relay.PairingRejected):
                relay.pair_with_portal()
        self.assertFalse((relay.HOME / "pairing.json").exists())
