from __future__ import annotations

import copy
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from tests.helpers import base_board
from revcheck.diff import diff_snapshots, number_facts
from revcheck.llm import (
    LLMConfig, LLMConfigError, LLMError, _post_with_retry, config_from_env,
    degraded_result, parse_json_loose, run_ai_review,
)


class LLMTests(unittest.TestCase):
    def setUp(self):
        self.base = base_board()
        self.head = copy.deepcopy(self.base)
        self.head["bom"]["R1"]["Comment"] = "33R"
        self.head["project"] = "demo-param"
        self.facts = number_facts(diff_snapshots(self.base, self.head))
        self.cfg = LLMConfig(api_key="sk-unit-test", base_url="https://example.invalid/v1", model="fake-model", provider="fake-vendor")

    def test_config_missing_vars_raises_helpful_error(self):
        with self.assertRaises(LLMConfigError) as cm:
            config_from_env({})
        self.assertIn("REVCHECK_LLM_API_KEY", str(cm.exception))
        self.assertIn("--offline", str(cm.exception))

    def test_config_from_env_and_overrides(self):
        cfg = config_from_env({
            "REVCHECK_LLM_API_KEY": " k ", "REVCHECK_LLM_BASE_URL": "https://x/v1",
            "REVCHECK_LLM_MODEL": "m", "REVCHECK_LLM_PROVIDER": "vendor", "REVCHECK_LLM_TIMEOUT": "30",
        })
        self.assertEqual((cfg.api_key, cfg.base_url, cfg.model, cfg.provider, cfg.timeout_s), ("k", "https://x/v1", "m", "vendor", 30.0))

    def test_parse_json_loose(self):
        self.assertEqual(parse_json_loose('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_json_loose('```json\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(parse_json_loose('说明文字。\n{"a": {"b": ["c"]}}\n谢谢'), {"a": {"b": ["c"]}})
        with self.assertRaises(ValueError):
            parse_json_loose("not json at all")

    @patch("revcheck.llm._post_with_retry")
    def test_run_ai_review_accepts_grounded_finding(self, post):
        content = json.dumps({
            "overall_risk": "high",
            "summary": "R1 减小到 33R，可能使 LED 电流显著增加。",
            "findings": [{
                "title": "R1 限流电阻由 330R 降至 33R",
                "severity": "high", "evidence_ids": ["E001"], "basis": "inference",
                "impact": "在相同驱动电压下，LED 电流可能约为原来的 10 倍，存在过流风险。",
                "action": "核对 LED 额定电流与驱动能力，复测 R1 电流。",
            }],
            "open_questions": ["LED 的正向压降和驱动源电压是多少？"],
            "regression_checks": ["复测 LED 电流"],
        }, ensure_ascii=False)
        post.return_value = (content, "fake-model-v2", {"total_tokens": 123})
        res = run_ai_review(self.cfg, self.base, self.head, self.facts, "测试改版说明")
        self.assertEqual(res["status"], "ok")
        self.assertEqual((res["rule_risk"], res["ai_overall_risk"], res["overall_risk"]), ("medium", "high", "high"))
        self.assertEqual(len(res["findings"]), 1)
        self.assertEqual(res["rejected"], [])
        self.assertEqual(res["model"], "fake-model-v2")
        self.assertEqual(post.call_count, 1)
        payload = post.call_args[0][1]
        self.assertEqual(payload["model"], self.cfg.model)
        self.assertEqual(payload["messages"][0]["role"], "system")
        user_msg = payload["messages"][1]["content"]
        self.assertIn("E001", user_msg)
        self.assertIn("测试改版说明", user_msg)
        self.assertIn("330R", user_msg)
        self.assertNotIn("sk-unit-test", user_msg)  # API key never enters the prompt

    @patch("revcheck.llm._post_with_retry")
    def test_rule_risk_floor_cannot_be_silently_lowered(self, post):
        post.return_value = (json.dumps({"overall_risk": "low", "summary": "看起来没问题", "findings": []}), "fake-model", {})
        res = run_ai_review(self.cfg, self.base, self.head, self.facts)
        self.assertEqual((res["rule_risk"], res["overall_risk"]), ("medium", "medium"))
        self.assertIsNone(res["ai_overall_risk"])  # ungrounded AI headline rating is not used

    @patch("revcheck.llm._post_with_retry")
    def test_unsupported_designator_is_rejected(self, post):
        content = json.dumps({
            "overall_risk": "high",
            "findings": [{"title": "R1 变更导致 C1 风险", "severity": "high", "evidence_ids": ["E001"],
                          "impact": "C1 可能过压。", "action": "检查 C1。"}],
        }, ensure_ascii=False)
        post.return_value = (content, "fake-model", {})
        res = run_ai_review(self.cfg, self.base, self.head, self.facts)
        self.assertEqual(res["findings"], [])
        self.assertEqual(len(res["rejected"]), 1)
        self.assertIn("C1", res["rejected"][0]["reason"])
        self.assertEqual(res["overall_risk"], "medium")  # floor retained

    @patch("revcheck.llm._post_with_retry")
    def test_invalid_json_triggers_one_repair_round(self, post):
        good = json.dumps({"overall_risk": "medium", "summary": "ok", "findings": []})
        post.side_effect = [("这不是 JSON", "fake-model", {}), (good, "fake-model", {})]
        res = run_ai_review(self.cfg, self.base, self.head, self.facts)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(post.call_count, 2)
        repair_payload = post.call_args_list[1][0][1]
        self.assertEqual(repair_payload["messages"][-1]["role"], "user")
        self.assertIn("无法解析为 JSON", repair_payload["messages"][-1]["content"])

    @patch("revcheck.llm._post_with_retry")
    def test_invalid_json_twice_raises(self, post):
        post.side_effect = [("no", "fake-model", {}), ("still no", "fake-model", {})]
        with self.assertRaises(LLMError):
            run_ai_review(self.cfg, self.base, self.head, self.facts)
        self.assertEqual(post.call_count, 2)

    def test_degraded_result_keeps_rule_floor(self):
        res = degraded_result("模拟网络失败", self.facts)
        self.assertEqual((res["status"], res["overall_risk"], res["findings"]), ("degraded", "medium", []))
        self.assertIn("模拟网络失败", res["error"])


class _Handler(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        type(self).calls.append((self.path, self.headers.get("Authorization"), body))
        if self.path.startswith("/bad/"):
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"invalid key"}}')
            return
        if self.path.startswith("/retry/") and sum(1 for c in type(self).calls if c[0].startswith("/retry/")) == 1:
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b"busy")
            return
        data = json.dumps({"model": "mock-model-returned", "choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"total_tokens": 9}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class HTTPClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Handler.calls.clear()

    def test_http_roundtrip_path_auth_and_payload(self):
        cfg = LLMConfig(api_key="sk-local", base_url=f"http://127.0.0.1:{self.port}/v1", model="mock-model")
        content, model, usage = _post_with_retry(cfg, {"model": "mock-model", "messages": []})
        self.assertEqual((content, model, usage), ('{"ok": true}', "mock-model-returned", {"total_tokens": 9}))
        path, auth, body = _Handler.calls[-1]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer sk-local")
        self.assertEqual(json.loads(body)["model"], "mock-model")

    def test_http_401_is_not_retried(self):
        cfg = LLMConfig(api_key="sk-bad", base_url=f"http://127.0.0.1:{self.port}/bad", model="mock-model")
        with self.assertRaises(LLMError) as cm:
            _post_with_retry(cfg, {"model": "mock-model", "messages": []})
        self.assertIn("401", str(cm.exception))
        self.assertEqual(len(_Handler.calls), 1)

    def test_http_503_is_retried_once(self):
        cfg = LLMConfig(api_key="sk-local", base_url=f"http://127.0.0.1:{self.port}/retry", model="mock-model")
        with patch("revcheck.llm.time.sleep"):
            content, _, _ = _post_with_retry(cfg, {"model": "mock-model", "messages": []})
        self.assertEqual(content, '{"ok": true}')
        self.assertEqual(len(_Handler.calls), 2)


if __name__ == "__main__":
    unittest.main()
