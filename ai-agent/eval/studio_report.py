"""CLI equivalent of the workbench's regression button. Exit nonzero on failures."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from studio import PROFILES, offline_encoder
from studio_eval import evaluate


def main():
    encoder = offline_encoder()
    failures = 0
    for profile in PROFILES:
        result = evaluate(profile, encoder, output=ROOT / ".runtime" / "studio" / profile)
        print(f"{profile} {result['backend']} {result['passed']}/{result['total']}")
        for name, suite in result["intents"].items():
            print(f"  {name} {suite['passed']}/{suite['total']}")
            for item in suite["rows"]:
                if not item["ok"]:
                    print(item["messages"], item["expected"], item["actual"], item["tools"], item["readOnly"])
                    failures += 1
        for row in result["rows"]:
            if row["failed"]:
                print(row["text"], row["failed"])
                failures += 1
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
