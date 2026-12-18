"""Model calls are mocked here. eval/local_answers.py requires a running local model."""
import json
import tempfile
import os
import unittest
from unittest.mock import patch

import httpx

from grounded_answer import allowed, model_status, render


class LocalAnswerTests(unittest.TestCase):
    def test_unpublished_topics_stay_without_citations(self):
        from studio import Lab
        with tempfile.TemporaryDirectory() as root:
            lab = Lab(root, "meal_ordering")
            try:
                with patch("grounded_answer.httpx.Client") as client:
                    for question, hint in [
                        ("取餐点有冷藏柜可以寄存到第二天吗？", "代放"),
                        ("拼单人数不够，平台会垫付差价吗？", "差价由谁承担"),
                        ("有人违反社区公约的话要罚多少钱？", "处罚标准"),
                        ("迟到一小时扣多少钱？", "迟到取餐"),
                    ]:
                        reply = lab.chat(question, "test", generate=True)["reply"]
                        self.assertIn(hint, reply["text"])
                        self.assertEqual(reply["citations"], [])
                        self.assertEqual(reply["event"], "faq_unanswered")
                    client.assert_not_called()
                lab.kb.publish(lab.community, "storage", 1, "寄存安排",
                               [{"section":"冷藏柜寄存", "text":"取餐点没有冷藏柜，不能寄存到第二天。"}])
                answer = lab.chat("取餐点有冷藏柜可以寄存到第二天吗？", "test")["reply"]
                self.assertEqual(answer["citations"][0]["docId"], "storage")
                self.assertNotIn("代放", answer["text"])
            finally:
                lab.kb.close()

    def test_conditions_identity_and_ui_labels(self):
        self.assertFalse(allowed("本小区你可以看到。","本小区住户可以看到。"))
        self.assertTrue(allowed("已审核的住户能看到。","已审核的住户可以看到。"))
        self.assertTrue(allowed("先点开「我的订单」。\n如果碰到问题，请找帖主。","先打开「我的订单」。若遇到问题，请联系帖主。"))
        for answer in ["先点开「订单」。", "请提交。", "最多六份。", "请先交押金。", "联系帖主。"]:
            self.assertFalse(allowed(answer, "先打开「我的订单」。最多五份。"))
        self.assertFalse(allowed("请选择「先点开」。", "请选择「先打开」。"))
        self.assertFalse(allowed("不可直接发。", "可直接发。"))
        self.assertFalse(allowed("不可\n直接发。", "不可直接发。"))

    @patch("grounded_answer.httpx.Client")
    def test_disabled_missing_and_remote_model(self, client):
        tags = client.return_value.__enter__.return_value.get.return_value.raise_for_status.return_value
        with patch.dict(os.environ, STUDIO_LOCAL_MODEL="local:4b", STUDIO_AUTO_PHRASE="1"):
            tags.json.return_value = {"models":[{"name":"local:4b","remote_host":"example.invalid"}]}
            self.assertFalse(model_status()["ready"])
            tags.json.return_value = {"models":[{"name":"local:4b"}]}
            self.assertTrue(model_status()["enabled"])
            with patch.dict(os.environ, STUDIO_AUTO_PHRASE="0"):
                self.assertFalse(model_status()["enabled"])
            tags.json.side_effect = httpx.ConnectError("unavailable")
            self.assertFalse(model_status()["ready"])

    @patch("grounded_answer.httpx.Client")
    def test_generation_metrics_and_truncation(self, client):
        post = client.return_value.__enter__.return_value.post
        data = post.return_value.raise_for_status.return_value
        reply = "先打开「我的订单」。"
        trace = {}
        result = {"prompt_eval_count":30,"eval_count":12,"message":{"content":json.dumps({"answer":"先点开「我的订单」。"})}}
        data.json.return_value = result
        self.assertEqual(render(reply, {}, trace), "先点开「我的订单」。")
        self.assertEqual(trace["mode"], "rewritten")
        self.assertEqual(trace["tokens"], 42)
        self.assertGreaterEqual(trace["ms"], 0)
        self.assertEqual(post.call_args.args[0],"http://127.0.0.1:11434/api/chat")
        self.assertFalse(client.call_args.kwargs["trust_env"])
        data.json.return_value = dict(result, done_reason="length")
        self.assertEqual(render(reply, {}, trace), reply)
        self.assertEqual(trace["mode"], "rejected")
        data.json.side_effect = httpx.ReadTimeout("timeout")
        self.assertEqual(render(reply, {}, trace), reply)
        self.assertNotIn("tokens", trace)
        self.assertEqual(trace["mode"], "offline")
