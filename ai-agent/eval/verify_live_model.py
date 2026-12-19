"""Run the I02 live-provider acceptance against synthetic data in a temporary database."""
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from workflows import PATH, body, observe_skills  # Also makes the Agent sources importable.
from agent_cli import service_app
from dialogue import MODEL_FALLBACK
from planner import DEFAULT_OPENAI_MODEL, FunctionPlanner, ModelUnavailable


def check_turn(client, headers, scenario, question, functions, skills, expected_kind, check_reply):
    calls = []
    original = FunctionPlanner.call_tool

    def observed(planner, name, *args, **kwargs):
        call = {"function": name}
        calls.append(call)
        try:
            result = original(planner, name, *args, **kwargs)
        except ModelUnavailable as exc:
            cause = exc.__cause__
            call["error"] = type(cause).__name__
            if isinstance(cause, httpx.HTTPStatusError):
                call["http"] = cause.response.status_code
            raise
        call["ok"] = True
        return result

    start = monotonic()
    with patch.object(FunctionPlanner, "call_tool", observed), observe_skills() as used:
        response = client.post(PATH, headers=headers, json=body(question, scenario, scenario))
    result = response.json()
    observed_skills = [item["name"] for item in used]
    valid = (response.status_code == 200 and result.get("kind") == expected_kind
             and [item["function"] for item in calls] == functions and observed_skills == skills
             and all(item["ok"] for item in used) and check_reply(result))
    if scenario == "timeout":
        valid = valid and len(calls) == 1 and calls[0].get("error") in {
            "TimeoutError", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"
        }
    else:
        valid = valid and all(item.get("ok") for item in calls)
    print(json.dumps({"case": scenario, "ok": valid, "kind": result.get("kind"),
                      "modelCalls": calls, "skills": observed_skills,
                      "elapsedSeconds": round(monotonic() - start, 2)}, ensure_ascii=False), flush=True)
    return valid


def main():
    module = Path(__file__).resolve().parents[1]
    settings = os.environ if "LLM_PROVIDER" in os.environ else dotenv_values(module / ".env", interpolate=False)
    provider = settings.get("LLM_PROVIDER")
    model = settings.get("LLM_MODEL") or (DEFAULT_OPENAI_MODEL if provider == "openai" else None)
    key = (settings.get("LLM_API_KEY") or "").strip()
    if provider not in FunctionPlanner.URLS or not model or not key:
        raise SystemExit("Set a supported live provider, model and key in the Agent environment or .env.")
    print(json.dumps({"provider": provider, "model": model, "businessData": "temporary demo"}, ensure_ascii=False),
          flush=True)
    with TemporaryDirectory(prefix="i02-live-agent-") as directory:
        token = token_urlsafe(24)
        headers = {"Authorization": "Bearer " + token}
        environment = {"LLM_PROVIDER": provider, "LLM_MODEL": model, "LLM_API_KEY": key,
                       "LLM_TIMEOUT": settings.get("LLM_TIMEOUT") or "12",
                       "AGENT_PROFILE": "meal_ordering", "AGENT_MODE": "demo", "AGENT_DATA_DIR": directory,
                       "AGENT_SERVICE_TOKEN": token, "AGENT_INDEX_TOKEN": "",
                       "AGENT_KNOWLEDGE_BACKEND": "sqlite", "AGENT_CHECKPOINT_DSN": ""}
        with patch.dict(os.environ, environment), TestClient(service_app()) as client:
            # Direct menu requests bypass the model. Use a policy turn to exercise real timeouts.
            menu = check_turn(client, headers, "menu", "今晚有什么饭", [], ["offers"], "offers",
                              lambda r: {row["offerId"]: row["unitPriceFen"] for row in r["offers"]}
                              == {"m01": 1800, "m02": 1200})
            rule = check_turn(client, headers, "policy", "订单怎么取消？", ["classify_turn", "cite_rule"],
                              ["search_rules", "search_rules"], "sources",
                              lambda r: bool(r["citations"]) and r["citations"][0]["docId"] == "cancel"
                              and r["citations"][0]["quote"] == r["text"] and r.get("event") == "faq_answered")

        environment["LLM_TIMEOUT"] = "0.05"  # Exercise the real transport with a deliberately short deadline.
        with patch.dict(os.environ, environment), TestClient(service_app()) as client:
            timeout = check_turn(client, headers, "timeout", "订单怎么取消？", ["classify_turn"], [], "fallback",
                                 lambda r: r["text"] == MODEL_FALLBACK and not r["citations"]
                                 and "draft" not in r and "event" not in r)
    return 0 if menu and rule and timeout else 1


if __name__ == "__main__":
    raise SystemExit(main())
