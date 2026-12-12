"""Replay sourced restaurant-dialogue patterns against a fixed, dated neighborhood menu."""
import json
import re
import unittest
from datetime import date
from decimal import Decimal
from itertools import permutations
from pathlib import Path

from agentflow import build_flow
from tests.test_flow import Tools


SUITE = json.loads((Path(__file__).resolve().parents[1] / "profiles" / "meal_ordering"
                    / "eval" / "menu_conversations.json").read_text(encoding="utf-8"))


class MenuConversationTests(unittest.TestCase):
    def test_multiturn_menu_cards_and_prices(self):
        flow = build_flow()
        fixture = {card["offerId"]: card for card in SUITE["menu"]}
        for conversation in SUITE["conversations"]:
            tools = Tools()
            tools.menu = SUITE["menu"]
            tools.today = lambda: date.fromisoformat(SUITE["today"])
            memory = {}
            previous_cards = []
            for number, turn in enumerate(conversation["turns"], 1):
                tools.calls.clear()
                state = flow.invoke({"text": turn["text"], "memory": memory, "context": tools})
                memory = state["memory"]
                reply = state["reply"]
                cards = reply.get("offers", [])
                with self.subTest(case=conversation["id"], turn=number, message=turn["text"]):
                    self.assertEqual(reply["kind"], "offers", reply["text"])
                    self.assertEqual(tools.calls, ["offers"], "browsing only reads the live menu")
                    self.assertNotIn("draft", reply)
                    if "previousPosition" in turn:
                        pos = turn["previousPosition"]
                        self.assertGreaterEqual(len(previous_cards), pos)
                        ids = [previous_cards[pos - 1]["offerId"]]
                    else:
                        ids = turn["ids"]
                    self.assertCountEqual([card["offerId"] for card in cards], ids, reply["text"])
                    for card in cards:
                        self.assertEqual(card, fixture[card["offerId"]])
                    if turn.get("empty"):
                        self.assertRegex(reply["text"], r"没|无|超[出过]|高于|不足|起步|最低|最便宜")
                    if turn.get("quote") or turn.get("detail") == "price":
                        card = fixture[turn.get("quote") or ids[0]]
                        quoted = re.findall(r"(?<![.\d])(\d+(?:\.\d+)?)\s*元", reply["text"])
                        self.assertIn(Decimal(card["unitPriceFen"]) / 100, [Decimal(price) for price in quoted])
                        self.assertIn(card["title"], reply["text"])
                    if turn.get("detail") == "stock":
                        self.assertRegex(reply["text"], rf"{fixture[ids[0]]['remainingQty']}\s*份")
                previous_cards = cards


    def test_constraint_order_does_not_change_the_menu(self):
        flow = build_flow()

        def browse(messages):
            tools = Tools()
            tools.menu = SUITE["menu"]
            tools.today = lambda: date.fromisoformat(SUITE["today"])
            memory = {}
            for message in messages:
                tools.calls.clear()
                state = flow.invoke({"text": message, "memory": memory, "context": tools})
                reply = state["reply"]
                self.assertEqual(reply["kind"], "offers", (message, reply["text"]))
                self.assertEqual(tools.calls, ["offers"], message)
                self.assertNotIn("draft", reply)
                memory = state["memory"]
            return reply["offers"]

        expected = browse(["今天晚餐20元以内的素菜有哪些"])
        self.assertEqual([card["offerId"] for card in expected], ["greens"])
        for changes in permutations(["最多二十块", "不要肉", "那换晚餐呢"]):
            with self.subTest(changes=changes):
                cards = browse(["今天有哪些菜", *changes])
                self.assertCountEqual(cards, expected)


if __name__ == "__main__":
    unittest.main()
