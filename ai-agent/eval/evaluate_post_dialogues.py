"""Replay the independent routing questions and community scenarios through complete chat turns."""
import json
import sys
from datetime import date
from pathlib import Path
from uuid import UUID

MODULE = Path(__file__).resolve().parents[1]
DATA = MODULE / "profiles" / "meal_ordering" / "eval"
sys.path[:0] = [str(MODULE / "src"), str(MODULE / "tests")]

from agentflow import build_flow
from test_flow import Tools


class Resident(Tools):
    def __init__(self, posts):
        super().__init__()
        self.posts = posts
        self.hits = []

    def today(self):
        return date(2026, 12, 5)

    def visible_posts(self, *, history, since):
        self.calls.append("posts")
        return self.posts


def ask(flow, question, posts=()):
    resident = Resident(posts)
    turn = flow.invoke({"text": question, "context": resident, "memory": {}})
    return "posts" in resident.calls, turn["reply"].get("postReferences", [])


def routing_results(flow, cases):
    errors = []
    for case in cases:
        read, _ = ask(flow, case["question"])
        if read != (case["expected"] == "posts"):
            errors.append(case["question"])
    return {"correct": len(cases) - len(errors), "total": len(cases), "errors": errors}


def community_results(flow, data):
    posts = [{"postId": str(UUID(int=row["id"])), "title": row["title"], "body": row["body"],
              "category": "idle", "state": "open", "createdAt": "2026-12-04T10:00:00+08:00"}
             for row in data["posts"]]
    results = []
    for case in data["results"]:
        read, refs = ask(flow, case["question"], posts)
        ids = [UUID(ref["postId"]).int for ref in refs]
        correct = read and sorted(ids) == sorted(case["expected"])
        results.append({"question": case["question"], "correct": correct, "usedPosts": read,
                        "expected": case["expected"], "returned": ids})
    return {"correct": sum(x["correct"] for x in results), "total": len(results), "cases": results}


if __name__ == "__main__":
    graph = build_flow()
    independent = json.loads((DATA / "post_routing_independent.json").read_text())
    community = json.loads((DATA / "post_community_examples.json").read_text())
    results = {key: routing_results(graph, value["cases"]) for key, value in independent["sets"].items()}
    results["communityExamples"] = community_results(graph, community)
    print(json.dumps(results, ensure_ascii=False, indent=2))
