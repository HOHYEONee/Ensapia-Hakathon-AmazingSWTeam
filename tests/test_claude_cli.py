import json
import os
import subprocess
import unittest
from unittest.mock import patch

from agents.run_pilot import ClaudeCLITransport, MODELS


def envelope(model=MODELS["opus"], **overrides):
    result = {"type":"result", "subtype":"success", "is_error":False,
              "num_turns":1, "permission_denials":[],
              "result":json.dumps({"evaluations":[]}),
              "modelUsage":{model:{"inputTokens":2}},
              "usage":{"input_tokens":2,"output_tokens":10,
                       "server_tool_use":{"web_search_requests":0,"web_fetch_requests":0}},
              "total_cost_usd":0.03}
    result.update(overrides)
    return subprocess.CompletedProcess([], 0, json.dumps(result), "")


class ClaudeCLITransportTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.which = patch("agents.run_pilot.shutil.which", return_value="/tmp/claude.exe")
        self.which.start()
        self.addCleanup(self.which.stop)

    @patch("agents.run_pilot.subprocess.run")
    def test_native_args_utf8_and_model(self, run):
        run.return_value = envelope(MODELS["sonnet"])
        transport = ClaudeCLITransport("sonnet", effort="medium")
        self.assertEqual(json.loads(transport("판단 규칙", '{"item":"나무"}')), {"evaluations":[]})
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--tools")+1], "")
        self.assertIn("--strict-mcp-config", args)
        self.assertIn("--no-chrome", args)
        self.assertEqual(args[args.index("--disallowedTools")+1], "*")
        self.assertEqual(args[args.index("--model")+1], MODELS["sonnet"])
        self.assertEqual(run.call_args.kwargs["input"], '{"item":"나무"}')
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(transport.usage[0]["reported_models"], [MODELS["sonnet"]])
        self.assertEqual(transport.usage[0]["estimated_cost_usd"], 0.03)

    @patch("agents.run_pilot.subprocess.run")
    def test_wrong_model_rejected(self, run):
        run.return_value = envelope(MODELS["haiku"])
        with self.assertRaises(RuntimeError):
            ClaudeCLITransport("opus")("s","p")

    @patch("agents.run_pilot.subprocess.run")
    def test_tool_use_rejected(self, run):
        run.return_value = envelope(usage={"server_tool_use":{"web_search_requests":1}})
        with self.assertRaises(RuntimeError):
            ClaudeCLITransport()("s","p")

    @patch("agents.run_pilot.subprocess.run")
    def test_auth_override_stops_before_call(self, run):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY":"not-a-real-key"}):
            with self.assertRaises(RuntimeError):
                ClaudeCLITransport()("s","p")
        run.assert_not_called()

    @patch("agents.run_pilot.subprocess.run")
    def test_failure_and_invalid_json(self, run):
        for output in (subprocess.CompletedProcess([],1,"","error"),
                       subprocess.CompletedProcess([],0,"not json",""),
                       envelope(is_error=True), envelope(num_turns=2)):
            run.return_value = output
            with self.assertRaises(RuntimeError):
                ClaudeCLITransport()("s","p")

    @patch("agents.run_pilot.subprocess.run")
    def test_no_retry_on_timeout(self, run):
        run.side_effect = subprocess.TimeoutExpired("claude", 300)
        with self.assertRaises(RuntimeError):
            ClaudeCLITransport()("s","p")
        run.assert_called_once()
