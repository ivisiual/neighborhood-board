import unittest

from agentflow import build_flow
from test_flow import Tools


def offer(key, title, price, slot="lunch", day="2026-12-02", left=3):
    return dict(offerId=key, title=title, unitPriceFen=price, slots=[slot],
                serviceDate=day, remainingQty=left)


class FilteredMenuTest(unittest.TestCase):
    def setUp(self):
        self.graph = build_flow()
        self.tools = Tools()
        self.memory = {}
        # Matching items appear after the first ten and the earliest service
        # does not appear first in the backend's response.
        self.tools.menu = [
            *(offer(f"meat{i}", "番茄牛腩饭", 1000) for i in range(11)),
            offer("tomorrow", "清炒时蔬", 1500, "dinner", "2026-12-03"),
            offer("lunch", "杏鲍菇素炒面", 1450),
            offer("dinner", "清炒时蔬", 1600, "dinner"),
            offer("sold", "素炒青菜", 1000, left=0),
        ]

    def ask(self, question):
        state = self.graph.invoke({"text": question, "context": self.tools, "memory": self.memory})
        self.memory = state["memory"]
        return state["reply"]

    def ids(self, reply):
        self.assertEqual(reply["kind"], "offers", reply)
        return [item["offerId"] for item in reply["offers"]]

    def test_today_menu_then_resident_filters_by_diet_and_price(self):
        self.assertEqual(len(self.ids(self.ask("今天有什么菜"))), 10)
        reply = self.ask("有什么好吃的素菜 15元以下的")
        self.assertEqual(self.ids(reply), ["lunch"])
        for value in ("杏鲍菇素炒面", "14.50", "今天午餐", "菜名"):
            self.assertIn(value, reply["text"])
        for value in ("清炒时蔬", "番茄牛腩饭", "素炒青菜"):
            self.assertNotIn(value, reply["text"])
        self.assertEqual(self.memory["candidateIds"], ["lunch"])
        self.assertEqual(self.tools.calls, ["offers", "offers"])

    def test_filter_all_live_rows_then_sort_and_cap_only_matches(self):
        self.tools.menu += [offer(f"extra{i}", "素炒青菜", 1100, day="2026-12-04") for i in range(12)]
        reply = self.ask("有什么好吃的素菜，15元以下的？")
        ids = self.ids(reply)
        self.assertEqual(len(ids), 10)
        self.assertEqual(ids[:2], ["lunch", "tomorrow"])
        self.assertEqual(self.memory["candidateIds"], ids)
        self.assertIn("15.00", reply["text"])
        self.assertIn("明天晚餐", reply["text"])
        self.assertEqual(self.tools.calls, ["offers"])

    def test_refine_empty_search_without_forgetting_diet_date_or_slot(self):
        self.ask("今天有什么菜")
        self.ask("15元以下的素菜")
        dinner = self.ask("那晚餐呢")
        self.assertEqual(self.ids(dinner), [])
        self.assertIn("晚餐", dinner["text"])
        self.assertIn("最低每份 16.00 元", dinner["text"])
        self.assertIn("超过了你定的 15.00 元", dinner["text"])
        self.assertEqual(self.memory["candidateIds"], [])
        self.assertEqual(self.ask("第一份")["kind"], "clarify")
        self.assertEqual(self.ids(self.ask("那20元呢")), ["dinner"])
        self.assertEqual(self.ids(self.ask("那明天呢")), ["tomorrow"])
        self.assertIn("meat0", self.ids(self.ask("查看全部菜单")))
        self.assertNotIn("menuFilters", self.memory)
        self.assertNotIn("menuScope", self.memory)
        self.assertTrue(all(call == "offers" for call in self.tools.calls))

    def test_no_vegetarian_evidence_or_no_live_dinner_never_suggests_raising_budget(self):
        other_meals = [offer("sold", "杏鲍菇素炒面", 1100, "dinner", left=0),
                       offer("later", "清炒时蔬", 1100, "dinner", "2026-12-03"),
                       offer("lunch", "素炒青菜", 1100)]
        for dinner, reason in (([], "暂时没有可订的餐食"),
                               ([offer("meat", "番茄牛腩饭", 1200, "dinner")], "看菜名还无法确认")):
            with self.subTest(reason=reason):
                self.tools.menu = other_meals + dinner
                self.memory = {}
                self.tools.calls.clear()
                result = self.ask("今天晚餐有什么15元以下的素菜")
                self.assertEqual(self.ids(result), [])
                self.assertIn("今天晚餐", result["text"])
                self.assertIn(reason, result["text"])
                self.assertNotIn("预算", result["text"])
                self.assertEqual(self.tools.calls, ["offers"])
                revised = self.ask("预算改成20元呢")
                self.assertIn("不超过20元", revised["text"])
                self.assertIn(reason, revised["text"])
                self.assertEqual(self.ids(revised), [])

    def test_next_page_uses_seen_ids_when_live_menu_changes(self):
        self.tools.menu = [offer(str(i), "素炒青菜", 1100) for i in range(13)]
        first = self.ids(self.ask("20元以内有哪些素菜"))
        self.assertEqual(first, [str(i) for i in range(10)])
        self.assertEqual(self.ids(self.ask("第二道多少钱")), ["1"])
        self.tools.menu.reverse()
        self.tools.menu[0]["remainingQty"] = 0
        self.tools.menu.append(offer("expensive", "素炒青菜", 2400))
        self.assertEqual(self.ids(self.ask("还有什么别的")), ["11", "10"])
        self.assertEqual(self.ids(self.ask("下一页")), [])
        self.assertEqual(self.tools.calls, ["offers"] * 4)

    def test_ordinal_selects_displayed_id_then_requires_the_quantity(self):
        self.ask("15元以下的素菜有哪些")
        reply = self.ask("第一份")
        self.assertEqual(reply["kind"], "clarify")
        self.assertIn("几份", reply["text"])
        self.assertEqual(self.tools.calls, ["offers", "offers"])
        draft = self.ask("两份")
        self.assertEqual(draft["kind"], "draft", draft)
        self.assertEqual(self.tools.calls[-1], ("draft", "lunch", "lunch", 2))

    def test_unavailable_or_replaced_first_item_does_not_order_the_new_first(self):
        for change in ({"unitPriceFen": 1501}, {"remainingQty": 0}, {"offerId": "replacement"}):
            with self.subTest(change=change):
                self.tools.menu = [offer("a", "杏鲍菇素炒面", 1450), offer("b", "素炒青菜", 1300)]
                self.memory = {}
                self.assertEqual(self.ids(self.ask("15元以下的素菜有哪些")), ["a", "b"])
                self.tools.menu[0].update(change)
                result = self.ask("第一个，午餐两份")
                self.assertNotEqual(result["kind"], "draft", result)
                self.assertFalse(any(isinstance(call, tuple) for call in self.tools.calls))
                self.assertEqual([row["offerId"] for row in result["offers"]], ["b"])


if __name__ == "__main__":
    unittest.main()
