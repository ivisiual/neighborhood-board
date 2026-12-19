"""Start the loopback Agent for the IDEA dev profile, respecting ai-agent/.env."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    java = ROOT.parent / "idea-app"
    config = java / ".env.local.properties"
    settings = dict(line.strip().split("=", 1) for line in config.read_text().splitlines()
                    if "=" in line and not line.lstrip().startswith(("#", "!")))
    if settings["app.agent.base-url"].rstrip("/") != "http://127.0.0.1:8010":
        raise SystemExit("本机启动脚本仅用于 127.0.0.1:8010。")
    # Derive only the verification key. The Agent never needs signing credentials.
    with TemporaryDirectory() as folder:
        public = Path(folder) / "delegation-public.pem"
        subprocess.run(["openssl", "pkey", "-in", str(java / settings["app.delegation.private-key-file"]),
                        "-pubout", "-out", str(public)], check=True, stdin=subprocess.DEVNULL)
        port = os.getenv("LOCAL_JAVA_PORT", "8080")
        if port not in ("8080", "8081"):
            raise SystemExit("请使用本机开发服务 8080 或 8081。")
        os.environ.update(
            AGENT_MODE="java", JAVA_BASE_URL="http://127.0.0.1:" + port,
            AGENT_SERVICE_TOKEN=settings["app.agent.service-token"],
            AGENT_INDEX_TOKEN=settings["app.agent.index-token"],
            JAVA_SERVICE_TOKEN=settings["app.agent.java-service-token"],
            JAVA_DELEGATION_ISSUER=settings["app.delegation.issuer"],
            AGENT_DELEGATION_AUDIENCE=settings["app.delegation.agent-audience"],
            JAVA_DELEGATION_PUBLIC_KEY_FILE=str(public),
            HF_HUB_OFFLINE="1",
        )
        os.environ.setdefault("HF_HOME", str(ROOT / ".runtime/hf"))
        sys.path.insert(0, str(ROOT / "src"))
        from pgknowledge import BGE_MODEL, BGE_REVISION
        from importlib.util import find_spec
        snapshot = Path(os.environ["HF_HOME"]) / "hub" / ("models--" + BGE_MODEL.replace("/", "--"))
        if (snapshot / "snapshots" / BGE_REVISION).is_dir() and find_spec("sentence_transformers"):
            os.environ.setdefault("AGENT_SQLITE_VECTORS", "1")
        from agent_cli import service_app
        import uvicorn
        uvicorn.run(service_app(), host="127.0.0.1", port=8010)


if __name__ == "__main__":
    main()
