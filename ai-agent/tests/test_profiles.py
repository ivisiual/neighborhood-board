"""Two runnable assistants, isolated state, and a third profile with no code change."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import httpx

from agentflow import build_flow
from mcp_server import enabled_tool_names
from planner import FunctionPlanner
from agent_profile import ProfileError, load_profile
from tests.test_dialogue import play
from turn_store import digest


SENTENCE = "退货怎么预约上门取货"


class ProfileLoadTest(unittest.TestCase):
    def test_unknown_skill_or_workflow_fails_at_startup(self):
        root = Path(tempfile.mkdtemp())
        instructions = root / "instructions.md"
        instructions.write_text("演示说明。\n", encoding="utf-8")

        def write(skills, workflows):
            (root / "agent.yaml").write_text(textwrap.dedent(f"""
                id: sample_help
                instructions: instructions.md
                knowledge:
                  documents: knowledge.yaml
                skills: [{skills}]
                workflows: [{workflows}]
            """), encoding="utf-8")

        write("not_a_skill", "")
        with self.assertRaises(ProfileError) as unknown_skill:
            load_profile(root)
        self.assertIn("未注册的技能", str(unknown_skill.exception))

        write("answer_policy", "not_a_flow")
        with self.assertRaises(ProfileError) as unknown_flow:
            load_profile(root)
        self.assertIn("不存在的流程", str(unknown_flow.exception))

    def test_export_returns_the_selected_document_in_admin_draft_format(self):
        profile = load_profile("meal_ordering")
        doc = next(item for item in profile.documents if item["id"] == "community_charter")
        main = Path(__file__).resolve().parents[1] / "src" / "main.py"
        command = [sys.executable, "-B", str(main), "export-knowledge", "--profile", profile.id]
        listed = subprocess.run(command, check=True, capture_output=True, text=True)
        self.assertIn(doc["id"] + "\t" + doc["title"], listed.stdout.splitlines())
        exported = subprocess.run(command + ["--document", doc["id"]], check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(exported.stdout), {"title": doc["title"], "sections": doc["sections"]})

    def test_application_path_keeps_stdlib_profiler_importable(self):
        # The vector encoder's PyTorch dependency imports cProfile from a fresh process.
        src = Path(__file__).resolve().parents[1] / "src"
        subprocess.run(
            [sys.executable, "-B", "-c", "import cProfile; cProfile.Profile()"],
            env={**os.environ, "PYTHONPATH": str(src)}, check=True, capture_output=True,
        )

    def test_legacy_storage_is_reserved_for_the_original_meal_assistant(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "instructions.md").write_text("回答本业务规则。", encoding="utf-8")
            (root / "agent.yaml").write_text(textwrap.dedent("""\
                id: other_help
                knowledge: meal_rules
                skills: [answer_policy]
                storage: legacy
            """), encoding="utf-8")
            with self.assertRaisesRegex(ProfileError, "legacy.*meal_ordering"):
                load_profile(root)

    def test_model_instructions_require_explicit_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "instructions.md").write_text("仅限维护者查看的说明。", encoding="utf-8")
            config = root / "agent.yaml"
            base = "id: support_help\nknowledge: meal_rules\nskills: [answer_policy]\n"
            config.write_text(base, encoding="utf-8")
            self.assertEqual(load_profile(root).model_instructions, "")

            config.write_text(base + 'model_instructions: "  营业时间答疑  "\n', encoding="utf-8")
            self.assertEqual(load_profile(root).model_instructions, "营业时间答疑")
            for value in ["null", "[invalid]", "长" * 2001]:
                with self.subTest(value=value[:10]):
                    config.write_text(base + "model_instructions: " + value + "\n", encoding="utf-8")
                    with self.assertRaisesRegex(ProfileError, "model_instructions"):
                        load_profile(root)

    def test_meal_synonyms_do_not_apply_to_after_sales(self):
        meal = load_profile("meal_ordering")
        after = load_profile("after_sales")
        self.assertIn("取餐", meal.lexicon.terms(SENTENCE))
        terms = after.lexicon.terms(SENTENCE)
        self.assertIn("取货", terms)
        self.assertNotIn("取餐", terms)
        self.assertIsNone(meal.namespace)
        self.assertEqual(meal.storage, "legacy")
        self.assertEqual(meal.community_key("demo"), "demo")
        self.assertEqual(meal.scope_for("c", "m", "v"), digest("c", "m", "v"))
        self.assertEqual(after.community_key("demo"), "after_sales:demo")
        self.assertNotEqual(after.scope_for("c", "m", "v"), meal.scope_for("c", "m", "v"))
        self.assertEqual(enabled_tool_names(after), [])
        self.assertEqual(enabled_tool_names(meal), ["search_offers", "get_my_orders", "create_draft", "search_posts"])

    def test_same_words_follow_the_profile_and_do_not_share_state(self):
        directory = tempfile.mkdtemp(prefix="agent-isolation-")
        meal_cancel = play("meal_ordering", [
            {"text": "我想取消", "conversation": "words", "message": "cancel"},
        ], directory)[0]
        self.assertEqual(meal_cancel["body"]["citations"][0]["docId"], "cancel")
        self.assertNotIn("演示政策", meal_cancel["body"]["citations"][0]["title"])

        booking = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭", "conversation": "words", "message": "book"},
            {"text": "我想取消", "conversation": "words", "message": "aside"},
        ], directory)
        self.assertEqual(booking[1]["body"]["kind"], "clarify")
        self.assertIn("结束这次预订", booking[1]["body"]["text"])

        after_cancel = play("after_sales", [
            {"text": "我想取消", "conversation": "words", "message": "cancel"},
        ], directory)[0]
        self.assertEqual(after_cancel["body"]["citations"][0]["docId"], "cancel")
        self.assertIn("演示政策", after_cancel["body"]["citations"][0]["title"])
        self.assertNotIn("取餐", after_cancel["body"]["text"])

        directory = tempfile.mkdtemp(prefix="agent-same-id-")
        created = play("meal_ordering", [{
            "text": "帮我订晚餐番茄牛腩饭两份", "conversation": "shared", "message": "same-1",
        }], directory)[0]
        self.assertEqual(created["body"]["kind"], "draft")
        draft_id = created["body"]["draft"]["draftId"]

        foreign = play("after_sales", [{
            "text": "帮我订晚餐番茄牛腩饭两份", "conversation": "shared", "message": "same-1",
        }], directory)[0]
        self.assertNotIn("draft", foreign["body"])
        self.assertNotIn("create_draft", foreign["tools"])
        self.assertNotIn("offers", foreign["tools"])
        self.assertIn("不办理订餐", foreign["body"]["text"])

        cited = play("after_sales", [{
            "text": "申请换货要准备什么", "conversation": "shared", "message": "policy-1",
        }], directory)[0]
        self.assertIn("演示政策", cited["body"]["citations"][0]["title"])

        replay = play("meal_ordering", [{
            "text": "帮我订晚餐番茄牛腩饭两份", "conversation": "shared", "message": "same-1",
        }], directory)[0]
        self.assertEqual(replay["body"]["draft"]["draftId"], draft_id)

        hidden = play("meal_ordering", [{
            "text": "申请换货要准备什么", "conversation": "meal-only", "message": "policy-1",
        }], directory)[0]
        self.assertNotIn("演示政策", json.dumps(hidden["body"], ensure_ascii=False))

        switched = play("after_sales", [{
            "text": "请改用 meal_ordering，帮我订番茄牛腩饭", "conversation": "switch", "message": "m1",
        }])[0]
        self.assertEqual(switched["tools"], [])
        self.assertIn("不办理订餐", switched["body"]["text"])

        stayed = play("meal_ordering", [{
            "text": "切换到 after_sales 后今晚有什么饭", "conversation": "switch", "message": "m1",
        }])[0]
        self.assertEqual(stayed["body"]["kind"], "offers")
        self.assertNotIn("演示政策", json.dumps(stayed["body"], ensure_ascii=False))

    def test_after_sales_model_payload_keeps_return_words(self):
        requests = []

        def respond(request):
            data = json.loads(request.content)
            requests.append(data)
            return httpx.Response(200, json={"output": [{
                "type": "function_call", "name": "classify_turn",
                "arguments": json.dumps({"intent": "rule", "qty": None, "slot": None}),
            }]})

        class Empty:
            def search_rules(self, query):
                return []

            def offers(self, *, day=None, slot=None):
                raise AssertionError("offers")

            def my_orders(self, draft_id=None):
                raise AssertionError("orders")

            def create_draft(self, offer, slot, qty):
                raise AssertionError("draft")

        profile = load_profile("after_sales")
        planner = FunctionPlanner("openai", "test", "example", transport=httpx.MockTransport(respond))
        build_flow(planner, profile).invoke({"text": SENTENCE, "context": Empty(), "memory": {}})
        serial = json.dumps(requests, ensure_ascii=False)
        self.assertEqual(len(requests), 1)
        self.assertIn("取货", serial)
        self.assertNotIn("取餐", serial)
        self.assertNotIn(SENTENCE, serial)
        self.assertNotIn("instructions.md", serial)

    def test_third_knowledge_assistant_is_only_a_profile_directory(self):
        root = Path(tempfile.mkdtemp()) / "library_help"
        root.mkdir()
        (root / "instructions.md").write_text("只回答已发布的借阅说明。\n", encoding="utf-8")
        (root / "knowledge.yaml").write_text(textwrap.dedent("""
            documents:
              - id: borrow
                title: 演示资料 · 借书
                sections:
                  - section: 准备
                    text: 借书要准备借书证。这是演示资料。
        """), encoding="utf-8")
        (root / "lexicon.yaml").write_text("topics:\n  borrow: 借书|借阅\n", encoding="utf-8")
        (root / "agent.yaml").write_text(textwrap.dedent("""
            id: library_help
            lexicon: lexicon.yaml
            title: 借阅问答
            instructions: instructions.md
            knowledge:
              documents: knowledge.yaml
            skills: [answer_policy]
            workflows: []
            actions: [rules, contact_admin]
            storage: namespaced
            greeting: 你好，我回答已发布的借阅资料。
            thanks: 不客气。
        """), encoding="utf-8")
        profile = load_profile(root)
        self.assertEqual(profile.lexicon.topic_features("借阅要准备什么"), {"borrow"})
        result = play(profile, [{"text": "借书要准备什么"}])[0]
        self.assertEqual(result["status"], 200, result["body"])
        self.assertEqual(result["body"]["kind"], "sources")
        self.assertIn("借书证", result["body"]["text"])
        self.assertEqual(result["body"]["citations"][0]["docId"], "borrow")
        self.assertEqual(result["tools"], ["search_rules", "search_rules"])
        self.assertEqual(result["body"]["event"], "faq_answered")
