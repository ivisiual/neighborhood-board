"""邻里集 AI Agent 的开发入口。"""


def main() -> None:
    import sys
    if sys.version_info < (3, 12):
        raise SystemExit("请使用 Python 3.12 环境，并按 ai-agent/README.md 安装依赖。")
    from agent_cli import main as start
    start()


if __name__ == "__main__":
    main()

