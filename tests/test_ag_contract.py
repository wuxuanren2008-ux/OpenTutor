"""Contract tests for the local Antigravity CLI parser layer (all test data is synthetic)."""
from __future__ import annotations
from datetime import datetime, timezone
import json
import unittest

import antigravity as ag
from subscription import ModelError


def _sample_limits_envelope() -> dict:
    return {
        "account": {
            "email": "fictional.teacher@example.invalid",
            "workspace": r"C:\Users\fictional_teacher\private",
        },
        "command": {
            "data": {
                "user_email": "fictional.teacher@example.invalid",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {
                                "name": "Weekly Limit Remaining",
                                "window": "WEEKLY",
                                "remaining_fraction": 0.75,
                                "reset_time": "2027-01-04T11:06:38Z",
                            }
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {
                                "name": "Weekly Limit Remaining",
                                "window": "WEEKLY",
                                "remaining_fraction": 0.20,
                                "reset_time": "2027-01-05T08:30:00Z",
                            }
                        ],
                    },
                ],
            }
        },
    }


def _ndjson(*events: dict) -> bytes:
    return ("\n".join(json.dumps(ev, ensure_ascii=False) for ev in events) + "\n").encode("utf-8")


class AntigravityContractTests(unittest.TestCase):
    def test_parse_limits_selects_matching_group_and_normalizes_weekly_bucket(self):
        envelope = _sample_limits_envelope()
        gemini_reset = int(datetime(2027, 1, 4, 11, 6, 38, tzinfo=timezone.utc).timestamp())
        claude_reset = int(datetime(2027, 1, 5, 8, 30, 0, tzinfo=timezone.utc).timestamp())

        gemini_windows = ag.parse_limits(envelope, "gemini-4-carbon-medium")
        self.assertEqual(len(gemini_windows), 1)
        g_win = gemini_windows[0]
        self.assertEqual(g_win["left"], 75)
        self.assertTrue(0 <= g_win["left"] <= 100)
        self.assertEqual(g_win["minutes"], 10080)
        self.assertEqual(g_win["reset"], gemini_reset)

        claude_windows = ag.parse_limits(envelope, "claude-sonnet-5-5-low")
        self.assertEqual(len(claude_windows), 1)
        c_win = claude_windows[0]
        self.assertEqual(c_win["left"], 20)
        self.assertTrue(0 <= c_win["left"] <= 100)
        self.assertEqual(c_win["minutes"], 10080)
        self.assertEqual(c_win["reset"], claude_reset)

    def test_parse_limits_tolerates_invalid_inputs_and_omits_private_fields(self):
        bad_inputs = [
            None,
            "",
            [],
            {},
            {"command": None},
            {"command": {"data": {"groups": "not-a-list"}}},
            {"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [None, "bad"]}]}}},
        ]
        for broken in bad_inputs:
            self.assertEqual(ag.parse_limits(broken, "gemini-4-carbon-medium"), [])

        serialized = json.dumps(
            ag.parse_limits(_sample_limits_envelope(), "gemini-4-carbon-medium"),
            ensure_ascii=False,
        )
        self.assertNotIn("fictional.teacher@example.invalid", serialized)
        self.assertNotIn("fictional_teacher", serialized)

    def test_parse_result_takes_only_last_success_result_event(self):
        early_text = '{"title":"Draft Ignore"}'
        final_text = '{"title":"Synthetic Matrix Lesson"}'
        stream = _ndjson(
            {"event": "system", "state": "init"},
            {
                "event": "result",
                "result": {"status": "SUCCESS", "response": early_text, "usage": {"total_tokens": 12}},
                "response": early_text,
                "usage": {"total_tokens": 12},
            },
            {"event": "message", "delta": "thinking"},
            {
                "event": "result",
                "result": {"status": "SUCCESS", "response": final_text, "usage": {"total_tokens": 345}},
                "response": final_text,
                "usage": {"total_tokens": 345},
            },
        )
        answer, usage = ag.parse_result(stream)
        self.assertEqual(answer, final_text)
        self.assertIsInstance(usage, dict)
        self.assertEqual(usage.get("total_tokens"), 345)

    def test_parse_result_raises_sanitized_error_on_failure_or_empty_response(self):
        secret_resp = "SYNTHETIC_LESSON_BODY_DO_NOT_ECHO_402"
        secret_path = r"C:\Users\fictional_user\Documents\private_deck.pptx"
        unix_path = "/home/fictional_user/.agy/credentials.json"

        failing_streams = [
            b"",
            b"not-json-at-all\n",
            _ndjson({"event": "system", "path": secret_path}),
            _ndjson(
                {
                    "event": "result",
                    "result": {
                        "status": "ERROR",
                        "response": secret_resp,
                        "error": f"Failed reading {secret_path} and {unix_path}",
                    },
                    "response": secret_resp,
                }
            ),
            _ndjson(
                {
                    "event": "result",
                    "result": {"status": "SUCCESS", "response": "   \n\t  ", "usage": {"total_tokens": 5}},
                    "response": "   \n\t  ",
                    "usage": {"total_tokens": 5},
                }
            ),
        ]
        for raw in failing_streams:
            with self.assertRaises(ModelError) as ctx:
                ag.parse_result(raw)
            msg = str(ctx.exception)
            self.assertNotIn(secret_resp, msg)
            self.assertNotIn("fictional_user", msg)
            self.assertNotIn("private_deck.pptx", msg)
            self.assertNotIn("credentials.json", msg)

    def test_parse_result_rejects_tool_events_without_echoing_payload(self):
        secret_resp = "SYNTHETIC_POST_TOOL_ANSWER_889"
        secret_path = r"D:\fictional_campus\student_roster.csv"
        stream = _ndjson(
            {"event": "tool_call", "name": "run_command", "arguments": {"path": secret_path}},
            {"event": "tool_use", "id": "call-1", "name": "read_file", "input": {"path": secret_path}},
            {"event": "tool_result", "id": "call-1", "output": secret_path},
            {
                "event": "result",
                "result": {"status": "SUCCESS", "response": secret_resp, "usage": {"total_tokens": 99}},
                "response": secret_resp,
                "usage": {"total_tokens": 99},
            },
        )
        with self.assertRaises(ModelError) as ctx:
            ag.parse_result(stream)
        msg = str(ctx.exception)
        self.assertNotIn(secret_resp, msg)
        self.assertNotIn("fictional_campus", msg)
        self.assertNotIn("student_roster.csv", msg)

    def test_parse_models_parses_supported_entries_and_deduplicates(self):
        raw = (
            b"gemini-4-carbon-medium\tGemini Carbon (Medium)\r\n"
            b"claude-sonnet-5-5-low\tClaude Sonnet (Low)\n"
            b"gemini-4-carbon-medium\tGemini Carbon (Medium)\n"
        )
        self.assertEqual(
            ag.parse_models(raw),
            [
                {"id": "gemini-4-carbon-medium", "name": "Gemini Carbon (Medium)"},
                {"id": "claude-sonnet-5-5-low", "name": "Claude Sonnet (Low)"},
            ],
        )

    def test_parse_models_filters_missing_tab_flags_urls_and_injections(self):
        raw = "\n".join(
            [
                "Available Models:",
                "gemini-without-tab Gemini Carbon",
                "--sandbox=off\tFlag Override",
                "-p\tShort Flag",
                "https://models.example.invalid/v1\tRemote URL ID",
                "custom-model\thttps://evil.example.invalid/callback",
                "gemini;calc.exe\tShell Semicolon",
                "gemini$(whoami)\tCommand Substitution",
                "../traversal-model\tRelative Path",
                "xss-model<script>\t<script>alert(1)</script>",
                "gemini-4-carbon-medium\tGemini Carbon (Medium)",
                "claude-sonnet-5-5-low\tClaude Sonnet (Low)",
            ]
        ).encode("utf-8")
        self.assertEqual(
            ag.parse_models(raw),
            [
                {"id": "gemini-4-carbon-medium", "name": "Gemini Carbon (Medium)"},
                {"id": "claude-sonnet-5-5-low", "name": "Claude Sonnet (Low)"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
