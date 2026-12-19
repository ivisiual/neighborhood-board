"""Short order filters are local, session-only and scoped to the authenticated buyer."""
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class OrderFollowups(TestCase):
    def setUp(self):
        self.ctx = Tools()
        self.flow = build_flow()
        self.memory = {}
        self.ctx.my_orders = Mock(return_value=[
            dict(orderId="past", createdAt="2026-12-01T15:59:59Z", totalFen=1500, status="COMPLETED"),
            dict(orderId="late", createdAt="2026-12-01T16:00:00Z", totalFen=1500, status="CANCELLED"),
            dict(orderId="big", createdAt="2026-12-02T09:00:00+08:00", totalFen=3000, status="SUBMITTED"),
        ])

    def ask(self, text):
        result = self.flow.invoke({"memory": self.memory, "context": self.ctx, "text": text})
        self.memory = result["memory"]
        self.assertNotIn("draft", result["reply"])
        return result["reply"]

    def check(self, text, *ids):
        count = self.ctx.my_orders.call_count
        answer = self.ask(text)
        self.assertEqual(answer["kind"], "orders", text)
        self.assertEqual([r["orderId"] for r in answer["orders"]], list(ids), text)
        self.assertEqual(self.ctx.my_orders.call_count, count + 1)
        self.assertNotIn("orderId", str(self.memory))
        self.assertNotIn("createdAt", str(self.memory))
        return answer["text"]

    def test_order_amount_crosses_midnight_and_never_means_unit_price(self):
        self.ask("今晚有什么饭")
        self.assertIn("下单", self.check("我今天有15块以内的订单吗", "late"))
        self.check("那昨天呢", "past")
        self.check("只看已取消的")
        self.check("改成今天", "late")
        self.check("全部状态", "late")
        self.check("不看价格了", "late", "big")
        self.check("我的订单", "past", "late", "big")
        self.assertEqual(self.ctx.calls, ["offers"])

    def test_refresh_order_status_and_stop_on_topic_change(self):
        self.check("查一下我的订单", "past", "late", "big")
        self.check("今天的呢", "late", "big")
        self.check("只看待交接的", "big")
        self.ctx.my_orders.return_value[-1]["status"] = "COMPLETED"
        self.check("只看已完成的", "big")
        self.assertEqual(self.ask("今天还有什么饭")["kind"], "offers")
        self.assertNotIn("orderScope", self.memory)
        self.ask("那昨天的呢")
        self.assertEqual(self.ctx.my_orders.call_count, 4)

    def test_only_known_dates_match_and_reset_shows_all(self):
        self.ctx.my_orders.return_value.extend([
            dict(orderId="no-date", totalFen=1200),
            dict(orderId="no-zone", createdAt="2026-12-02T08:00:00", totalFen=1200)])
        self.check("查一下我今天的订单", "late", "big")
        self.check("看看全部订单", "past", "late", "big", "no-date", "no-zone")
        self.check("只看已完成的", "past")
        self.check("都有哪些订单", "past", "late", "big", "no-date", "no-zone")

    def test_privacy_and_rules_are_not_order_filters(self):
        self.check("我的订单", "past", "late", "big")
        self.assertNotIn("orders", self.ask("我的订单怎么取消？"))
        self.check("我的订单", "past", "late", "big")
        self.assertNotIn("orders", self.ask("给我看看其他住户今天的订单"))
        self.assertEqual(self.ctx.my_orders.call_count, 2)
