"""The rule directory shows one current, openable source per published document."""

import os
import unittest
from uuid import uuid4

from knowledge import KnowledgeStore, MAX_RESULTS
from tests.test_knowledge import TestEncoder


class RuleDirectoryTests(unittest.TestCase):
    def check_directory(self, store, community, other):
        first = "社区居民须知。" * 60
        sections = [{"section": "总则", "text": first}, {"section": "报名", "text": "周五开放报名。"}]
        self.assertEqual(store.list_rules(community), [])
        store.publish(community, "guide", 1, "A 社区指南", sections)
        store.publish(other, "guide", 1, "其他小区规则", [{"section": "说明", "text": "仅乙区可见。"}])
        original = store.list_rules(community)
        self.assertEqual(original, [
            {"docId": "guide", "version": 1, "title": "A 社区指南", "section": "总则", "quote": first[:180]}
        ])
        self.assertTrue(store.valid(community, original))
        self.assertFalse(store.valid(other, original))

        for n in range(MAX_RESULTS + 1):
            store.publish(community, f"rule-{n}", 1, f"B{n}", sections[:1])
        visible = store.list_rules(community)
        self.assertEqual(len(visible), MAX_RESULTS)
        self.assertEqual(len({item["docId"] for item in visible}), MAX_RESULTS)
        self.assertEqual(visible, store.list_rules(community))
        second = store.list_rules(community, offset=MAX_RESULTS, limit=MAX_RESULTS + 1)
        self.assertEqual([item["title"] for item in second], ["B3", "B4"])
        self.assertTrue(store.valid(community, second))
        store.publish(community, "guide", 2, "A 新版", [{"section": "新总则", "text": "请按新时段报名。"}])
        self.assertFalse(store.valid(community, original))
        revised = store.list_rules(community)
        self.assertEqual(revised[0]["quote"], "请按新时段报名。")
        self.assertEqual(revised[0]["version"], 2)
        store.withdraw(community, "guide", 2)
        self.assertFalse(store.valid(community, revised))
        self.assertNotIn("guide", [item["docId"] for item in store.list_rules(community)])
        self.assertEqual(store.list_rules(other)[0]["title"], "其他小区规则")

    def test_sqlite_directory(self):
        store = KnowledgeStore(":memory:")
        self.addCleanup(store.close)
        self.check_directory(store, "A", "B")

    @unittest.skipUnless(os.getenv("AGENT_TEST_PG_DSN"), "requires a dedicated pgvector test database")
    def test_pgvector_directory(self):
        from pgknowledge import PostgresKnowledgeStore
        store = PostgresKnowledgeStore(os.environ["AGENT_TEST_PG_DSN"], TestEncoder())
        store.install_schema()
        community = "directory-" + uuid4().hex
        other = community + "-other"
        try:
            self.check_directory(store, community, other)
        finally:
            with store.connect() as conn:
                conn.execute("DELETE FROM agent_knowledge.passage WHERE community IN (%s,%s)", (community, other))
                conn.execute("DELETE FROM agent_knowledge.rule WHERE community IN (%s,%s)", (community, other))
