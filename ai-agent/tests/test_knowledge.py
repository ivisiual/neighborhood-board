import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval"))
from evaluate import evaluate
from knowledge import KnowledgeStore, seed_demo


def section(text):
    return [{"section": "取餐地点", "text": text}]


def exercise_out_of_order(test, store, community):
    from knowledge import KnowledgeConflict
    version = 2**32 + 17  # shared int64 contract
    doc = "out-of-order"
    withdrawn = {"version": version, "state": "withdrawn"}
    test.assertEqual(store.withdraw(community, doc, version), withdrawn)
    test.assertEqual(store.withdraw(community, doc, version), withdrawn)
    test.assertEqual(store.publish(community, doc, version, "取餐", section("东门取餐。")), withdrawn)
    test.assertEqual(store.search(community, "取餐地点"), [])
    with test.assertRaises(KnowledgeConflict):
        store.publish(community, doc, version - 1, "取餐", section("东门取餐。"))
    live = {"version": version + 1, "state": "ready"}
    test.assertEqual(store.publish(community, doc, version + 1, "取餐", section("东门取餐。")), live)
    with test.assertRaises(KnowledgeConflict):
        store.withdraw(community, doc, version)
    hits = store.search(community, "取餐地点")
    test.assertTrue(store.valid(community, hits))
    test.assertEqual(store.publish(community, doc, version + 1, "取餐", section("东门取餐。")), live)
    with test.assertRaises(KnowledgeConflict):
        store.publish(community, doc, version + 1, "取餐", section("西门取餐。"))
    next_withdrawn = {"version": version + 3, "state": "withdrawn"}
    test.assertEqual(store.withdraw(community, doc, version + 3), next_withdrawn)
    test.assertFalse(store.valid(community, hits))
    with test.assertRaises(KnowledgeConflict):
        store.publish(community, doc, version + 2, "取餐", section("西门取餐。"))


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "knowledge.sqlite"
        self.kb = KnowledgeStore(self.db)

    def tearDown(self):
        self.kb.close()
        self.temp.cleanup()

    def test_out_of_order_events(self):
        exercise_out_of_order(self, self.kb, "C")

    def test_declared_retrieval_acceptance(self):
        cases = json.loads((ROOT / "eval" / "faq_cases.json").read_text(encoding="utf-8"))
        self.assertEqual((len(cases["supported"]), len(cases["unsupported"])), (20, 10))
        result = evaluate(self.kb, cases)
        self.assertGreaterEqual(result["source_top1"]["passed"], 18, result)
        self.assertEqual(result["no_evidence"]["passed"], 10, result)
        self.assertTrue(result["withdrawal_effective"])

    def test_no_automatic_seed_and_tenant_scoping(self):
        self.assertEqual([], self.kb.search("A", "怎么取消订单"))
        self.kb.publish("A", "pickup", 1, "公共取餐", section("甲区取餐地点为甲区北门。"))
        self.kb.publish("B", "pickup", 1, "公共取餐", section("乙区取餐地点为乙区南门。"))
        first = self.kb.search("A", "取餐地点")
        self.assertEqual([s["quote"] for s in first], ["甲区取餐地点为甲区北门。"])
        self.assertFalse(self.kb.valid("B", first))
        self.assertTrue(self.kb.valid("A", first))

    def test_republication_and_late_jobs(self):
        old = section("取餐地点在北门。")
        new = section("取餐地点在南门。")
        self.kb.publish("A", "map", 1, "取餐", old)
        citations = self.kb.search("A", "取餐地点")
        self.kb.publish("A", "map", 1, "取餐", old)
        with self.assertRaises(ValueError):
            self.kb.publish("A", "map", 1, "取餐", new)
        with self.assertRaises(ValueError):
            self.kb.publish("A", "map", 2, "取餐", [{"section": "公开", "text": "内容", "audience": "admin"}])
        self.assertTrue(self.kb.valid("A", citations))
        self.kb.publish("A", "map", 2, "取餐", new)
        self.assertFalse(self.kb.valid("A", citations))
        with self.assertRaises(ValueError):
            self.kb.publish("A", "map", 1, "取餐", old)
        self.kb.withdraw("A", "map", 2)
        self.kb.publish("A", "map", 2, "取餐", new)
        self.assertEqual([], self.kb.search("A", "取餐地点"))
        self.kb.publish("A", "map", 3, "取餐", new)
        self.assertEqual(self.kb.search("A", "取餐地点")[0]["version"], 3)

    def test_persistence_and_forged_citations(self):
        seed_demo(self.kb, "test")
        second = KnowledgeStore(self.db)
        try:
            hits = second.search("test", "取消订单")
            self.assertTrue(self.kb.valid("test", hits))
            for field in ("docId", "title", "section", "quote", "version"):
                self.assertFalse(second.valid("test", [{**hits[0], field: "伪造"}]))
            self.assertFalse(second.valid("test", []))
            self.kb.withdraw("test", "cancel", 1)
            self.assertFalse(second.valid("test", hits))
        finally:
            second.close()

    def test_demo_bootstrap_preserves_admin_edits_and_withdrawal(self):
        seed_demo(self.kb, "test")
        self.kb.publish("test", "pickup", 2, "新版", section("取餐地点改为东门。"))
        self.kb.withdraw("test", "cancel", 1)
        seed_demo(self.kb, "test")
        self.assertEqual(self.kb.search("test", "取餐地点")[0]["version"], 2)
        self.assertNotIn("cancel", [c["docId"] for c in self.kb.search("test", "怎么取消订单")])

    def test_long_section_retrieves_contiguous_evidence_from_tail(self):
        body = "这段开发背景用于说明试运行流程。" * 40 + "取餐地点改为西门，详见现场指示牌。"
        self.kb.publish("A", "map", 1, "开发说明", section(body))
        hits = self.kb.search("A", "西门现场指示牌")
        self.assertTrue(hits)
        self.assertTrue(any("西门" in hit["quote"] for hit in hits))
        self.assertTrue(self.kb.valid("A", hits))
        self.assertTrue(all(len(hit["quote"]) <= 180 and hit["quote"] in body for hit in hits))


class TestEncoder:
    identifier = "fixture-vector-v1"

    @staticmethod
    def query(text):
        # Two known directions make pgvector ranking and the cutoff deterministic.
        return ([1.0, 0.0] if "取餐" in text else [0.0, 1.0]) + [0.0] * 510

    def documents(self, values):
        return [self.query(v) for v in values]


class PostgresKnowledgeTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("AGENT_TEST_PG_DSN"), "Set AGENT_TEST_PG_DSN to a disposable pgvector database")
    def test_withdraw_during_embedding_wins(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from uuid import uuid4
        from pgknowledge import PostgresKnowledgeStore
        started, release = Event(), Event()

        class SlowEncoder(TestEncoder):
            def documents(self, values):
                started.set()
                if not release.wait(timeout=8):
                    raise TimeoutError("Expected withdrawal during index calculation")
                return super().documents(values)

        store = PostgresKnowledgeStore(os.environ["AGENT_TEST_PG_DSN"], SlowEncoder())
        store.install_schema()
        community = "knowledge-race-" + uuid4().hex
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                put = executor.submit(store.publish, community, "pickup", 7, "取餐", section("东门取餐。"))
                try:
                    self.assertTrue(started.wait(timeout=8))
                    self.assertEqual(store.withdraw(community, "pickup", 7), {"version": 7, "state": "withdrawn"})
                finally:
                    release.set()
                self.assertEqual(put.result(timeout=8), {"version": 7, "state": "withdrawn"})
            self.assertEqual(store.search(community, "取餐地点"), [])
        finally:
            with store.connect() as conn:
                conn.execute("DELETE FROM agent_knowledge.passage WHERE community=%s", (community,))
                conn.execute("DELETE FROM agent_knowledge.rule WHERE community=%s", (community,))

    @unittest.skipUnless(os.environ.get("AGENT_TEST_PG_DSN"), "Set AGENT_TEST_PG_DSN to a disposable pgvector database")
    def test_real_vector_ranking_scope_withdrawal_and_atomic_publish(self):
        import uuid
        from pgknowledge import PostgresKnowledgeStore
        store = PostgresKnowledgeStore(os.environ["AGENT_TEST_PG_DSN"], TestEncoder(), threshold=0.8)
        store.install_schema()
        community = "knowledge-it-" + uuid.uuid4().hex
        other = community + "-b"
        try:
            exercise_out_of_order(self, store, community)
            store.publish(community, "pickup", 1, "交接说明", section("取餐地点为东门"))
            store.publish(community, "refund", 1, "取消规则", [{"section":"取消","text":"取消成功后返库存。"}])
            store.publish(other, "pickup", 1, "交接说明", section("取餐地点为西门"))
            hits = store.search(community, "取餐地点")
            self.assertEqual([c["quote"] for c in hits], ["取餐地点为东门"])
            self.assertTrue(store.valid(community, hits))
            self.assertFalse(store.valid(other, hits))
            with self.assertRaises(ValueError):
                store.publish(community, "pickup", 1, "修改", section("取餐地点为南门"))
            self.assertTrue(store.valid(community, hits))
            store.publish(community, "pickup", 2, "修改", section("取餐地点为南门"))
            self.assertFalse(store.valid(community, hits))
            new = store.search(community, "取餐地点")
            self.assertEqual([c["version"] for c in new], [2])
            store.withdraw(community, "pickup", 2)
            self.assertFalse(store.valid(community, new))
            store.publish(community, "pickup", 2, "修改", section("取餐地点为南门"))
            self.assertEqual(store.search(community, "取餐地点"), [])
        finally:
            with store.connect() as conn:
                conn.execute("DELETE FROM agent_knowledge.passage WHERE community IN (%s,%s)", (community, other))
                conn.execute("DELETE FROM agent_knowledge.rule WHERE community IN (%s,%s)", (community, other))


if __name__ == "__main__":
    unittest.main()
