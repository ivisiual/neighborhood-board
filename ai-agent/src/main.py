"""邻里集 AI Agent 的开发入口。"""


# 这是开发启动入口。在 ai-agent 下直接运行 .venv/bin/python src/main.py 会走临时演示，
# 加 serve 才提供住户 HTTP 接口，加 studio 则启动独立工作台。分流条件见 agent_cli.main。
def main() -> None:
    import sys
    # sys.version_info 从主版本、次版本开始比较。先检查解释器，再加载依赖新语法或第三方库的模块。
    if sys.version_info < (3, 12):
        raise SystemExit("请使用 Python 3.12 环境，并按 ai-agent/README.md 安装依赖。")
    # as start 给另一个文件的 main 起别名，避免在这里误调自己。导入推迟到版本检查通过之后。
    from agent_cli import main as start
    start()


# 作为脚本运行才会启动。测试只导入 main 时不会占用端口，也不会执行演示问句。
if __name__ == "__main__":
    main()

