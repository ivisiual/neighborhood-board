"""Check Java's six I01 Swagger operations, then optionally exercise chat on a local dev service."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import yaml

from verify_b03_openapi import (
    METHODS, differing_fields, operation_shape, referenced_schemes, resolve, security,
)

GROUPS = {"public-admin": 2, "internal": 4}
DEFAULT_DESIGNS = Path(__file__).resolve().parents[1] / "openapi"


def compare_group(group, design, runtime):
    operations = [(path, method) for path, item in design["paths"].items() for method, op in item.items()
                  if method in METHODS and op.get("x-stage") == "I01" and op.get("x-owner") == "java"]
    if len(operations) != GROUPS[group]:
        raise ValueError(f"{group}: expected {GROUPS[group]} Java I01 operations in the design")
    problems = []
    if not runtime.get("openapi", "").startswith("3.0."):
        problems.append("OpenAPI 3.0.x required")
    for path in runtime["paths"]:
        if (group == "internal" and not path.startswith("/internal/tools/")) or (
            group == "public-admin" and path.startswith("/internal/")
        ):
            problems.append(f"wrong group: {path}")
    schemes = set()
    for path, method in operations:
        label = f"{method.upper()} {path}"
        op = design["paths"][path][method]
        schemes.update(name for option in security(design, op) for name in option)
        found, _ = resolve(runtime, runtime["paths"].get(path, {}))
        if method not in found:
            problems.append(f"MISSING {label}")
            continue
        differences = differing_fields(operation_shape(design, path, method), operation_shape(runtime, path, method))
        problems.extend(f"{label} {issue}" for issue in differences)
    problems.extend(differing_fields(referenced_schemes(design, schemes),
                                     referenced_schemes(runtime, schemes), "securitySchemes"))
    return problems


def response_json(response, label):
    if response.status_code == 404:
        raise ValueError(f"{label}: HTTP 404 (unavailable route or resource)")
    if response.status_code == 501:
        raise ValueError(f"{label}: HTTP 501 (not implemented)")
    if response.status_code != 200:
        raise ValueError(f"{label}: HTTP {response.status_code}")
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError(f"{label}: expected a JSON object")
    return data


def probe_chat(client):
    session = response_json(client.post("/api/v1/dev/sessions", json={"persona": "approved"}), "dev session")
    headers = {"Authorization": "Bearer " + session["accessToken"]}
    day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    offers = response_json(client.get("/api/v1/offers", headers=headers,
                                      params={"serviceDate": day, "slot": "dinner", "limit": 100}), "offers")
    current = {offer["offerId"]: offer for offer in offers["items"]}
    message_id = str(uuid4())
    answer = response_json(client.post("/api/v1/chat/messages", headers=headers,
                                       json={"messageId": message_id, "text": "今晚有什么饭？"}), "chat")
    if not current:
        raise ValueError(f"chat inconclusive: no orderable dinner on {day} in the dev fixture")
    if answer.get("messageId") != message_id or not answer.get("conversationId") or "event" in answer:
        raise ValueError("chat: incorrect public reply metadata")
    if answer.get("kind") != "offers" or not isinstance(answer.get("offers"), list) or not answer["offers"]:
        raise ValueError("chat: expected a nonempty offers reply; verify Python availability or placeholder response")
    for card in answer["offers"]:
        offer = current.get(card["offerId"])
        if not offer or any(card.get(key) != offer.get(key) for key in ("title", "unitPriceFen", "serviceDate")):
            raise ValueError("chat: card does not match the approved resident's live dinner list")
    print(f"PASS chat: {len(answer['offers'])} dinner cards matched Java's live data ({day}, Asia/Shanghai)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--base-url", help="dev Spring service URL, e.g. http://127.0.0.1:8080")
    source.add_argument("--exports", type=Path, help="directory with public-admin.json and internal.json")
    parser.add_argument("--design-dir", type=Path, default=DEFAULT_DESIGNS)
    parser.add_argument("--verbose", action="store_true", help="print complete schema differences")
    parser.add_argument("--probe-chat", action="store_true", help="create a dev session and send one read-only dinner query")
    args = parser.parse_args()
    if args.probe_chat and not args.base_url:
        parser.error("--probe-chat needs --base-url")
    if args.base_url and httpx.URL(args.base_url).host not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("--base-url must point to a loopback dev service")
    failed = False
    with httpx.Client(base_url=args.base_url or "", trust_env=False, timeout=25) as client:
        for group in GROUPS:
            try:
                design = yaml.safe_load((args.design_dir / f"{group}.yaml").read_text(encoding="utf-8"))
                if args.exports:
                    runtime = json.loads((args.exports / f"{group}.json").read_text(encoding="utf-8"))
                else:
                    runtime = response_json(client.get("/v3/api-docs/" + group), group)
                issues = compare_group(group, design, runtime)
                if issues:
                    failed = True
                    print(f"FAIL {group} ({GROUPS[group]} expected operations)")
                    for issue in issues if args.verbose else issues[:10]:
                        print(" ", issue if args.verbose else issue[:240])
                    if not args.verbose and (len(issues) > 10 or any(len(issue) > 240 for issue in issues)):
                        print("  … use --verbose for full differences")
                else:
                    print(f"PASS {group}: {GROUPS[group]} I01 operations match the contract")
            except (OSError, httpx.HTTPError, ValueError, TypeError, KeyError, yaml.YAMLError) as error:
                failed = True
                print(f"ERROR {group}: {error}")
        if args.probe_chat:
            try:
                probe_chat(client)
            except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
                failed = True
                print(f"FAIL {error}")
        else:
            print("Scope: Swagger only. Actual handler and Java/Python/PostgreSQL behavior need live verification.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
