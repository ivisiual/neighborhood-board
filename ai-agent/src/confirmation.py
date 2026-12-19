"""Durable human-confirmation checkpoints owned by the Agent, with no order-writing tool."""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from threading import Lock
from time import sleep
from typing import TypedDict

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row


# 单独的确认图只记草稿编号和阶段。住户对话图每次问话都能走到 END，这张图则能跨请求等待业务回执。
class Confirmation(TypedDict):
    draftId: str
    stage: str


# 第一次执行到 interrupt 时保存等待位置并交还控制权。恢复时节点会重新执行，暂停前不要做重复写入。
def await_java(state: Confirmation):
    # This node is replayed on resume. Keep all business calls outside the graph.
    evidence = interrupt({"draftId": state["draftId"], "stage": "waiting"})
    # 恢复参数由 observed 在核实 Java 订单后提供。聊天里的“确认了”不会直接成为这个值。
    if evidence != "java_order_observed":
        raise ValueError("Expected a verified Java order result")
    return {"stage": "observed"}


# 同一人可能先后有好几张报价。用会话范围加草稿号构造 thread_id，每个草稿有自己的等待位置。
def scoped_thread(scope: str, draft_id: str) -> str:
    if not scope or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", draft_id):
        raise ValueError("Missing conversation scope or invalid draft identifier")
    data = json.dumps([scope, draft_id], separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


class ConfirmationStore:
    """Only scoped draft identifiers and stages enter native checkpoints.

    wait and observed return the recorded stage; an unknown draft returns None from observed.
    """

    # 这里的数据库是 LangGraph 检查点存储，普通多轮选择和消息重试另外见 turn_store.py。
    def __init__(self, database):
        database = str(database)
        self.mutex = Lock()
        self.is_postgres = database.startswith(("postgres://", "postgresql://"))
        self.gate = None
        # 两种 Saver 让图用相同接口保存和恢复。PostgreSQL 使用独立 schema，SQLite 使用本地文件。
        if self.is_postgres:
            self.conn = psycopg.connect(database, autocommit=True, row_factory=dict_row, prepare_threshold=0)
            saver = PostgresSaver(self.conn)
        else:
            self.conn = sqlite3.connect(database, check_same_thread=False)
            saver = SqliteSaver(self.conn)
        try:
            if not self.is_postgres:
                # The saver commits its own transactions. Use a separate SQLite lock file
                # so two local workers cannot both start or resume the same snapshot.
                # SQLite 的 gate 单独负责协调多个连接。检查点存取使用另一个连接，避免持有同库写锁时相互等待。
                gate_path = ":memory:" if database == ":memory:" else database + ".confirmation-lock"
                self.gate = sqlite3.connect(gate_path, timeout=10, check_same_thread=False)
            # 多个进程可能一起启动，先串行初始化表结构，再让工作线程访问已有检查点。
            with self._locked(hashlib.sha256(b"agent-confirmation-schema-v1").hexdigest(), schema_setup=True):
                if self.is_postgres:
                    self.conn.execute("CREATE SCHEMA IF NOT EXISTS agent_confirmation")
                    self.conn.execute("SET search_path TO agent_confirmation")
                saver.setup()
            # 这张图只有一个业务节点。关键在 compile 时传入 checkpointer，随后每次调用都要给同一 thread_id。
            graph = StateGraph(Confirmation)
            graph.add_node("await_java", await_java)
            graph.add_edge(START, "await_java")
            graph.add_edge("await_java", END)
            self.graph = graph.compile(checkpointer=saver)
        except BaseException:
            self.close()
            raise

    # 进程内互斥锁保护共享连接。再加数据库层的锁，才能协调使用同一存储的其他进程。
    @contextmanager
    def _locked(self, thread_id, *, schema_setup=False):
        # Single connections are shared by FastAPI worker threads. The DB lock also
        # covers independent service processes between get_state and invoke.
        with self.mutex:
            if self.is_postgres:
                # 将线程标识的一部分转换成数据库锁需要的有符号整数。初始化和普通读写使用各自的锁范围。
                key = int.from_bytes(bytes.fromhex(thread_id[:16]), signed=True, byteorder="big")
                if schema_setup:
                    # CREATE INDEX CONCURRENTLY waits for old snapshots. A worker waiting
                    # for this lock must end its statement so the migration can finish.
                    while not self.conn.execute(
                        "SELECT pg_try_advisory_lock(%s) AS acquired", (key,)
                    ).fetchone()["acquired"]:
                        sleep(0.05)
                else:
                    self.conn.execute("SELECT pg_advisory_lock(%s)", (key,))
                # yield 期间调用方可以读取并更新状态。finally 保证即使中途抛异常也会解锁。
                try:
                    yield
                finally:
                    self.conn.execute("SELECT pg_advisory_unlock(%s)", (key,))
            else:
                # SQLite 借用单独连接的事务锁来排队。这个事务没有写业务内容，结束时回滚即可释放锁。
                self.gate.execute("BEGIN IMMEDIATE")
                try:
                    yield
                finally:
                    self.gate.rollback()

    # 拿到草稿时调用 wait。先读快照，只有从未见过这份草稿才新建 waiting 状态。
    def wait(self, scope: str, draft_id: str):
        thread = scoped_thread(scope, draft_id)
        config = {"configurable": {"thread_id": thread}}
        with self._locked(thread):
            snapshot = self.graph.get_state(config)
            if not snapshot.values:
                self.graph.invoke({"draftId": draft_id, "stage": "waiting"}, config)
            # 如果进程上次停在已安排节点但还没写入中断的位置，先补跑到中断点，避免重建已经存在的线程。
            elif snapshot.next and not snapshot.interrupts:
                # Recover a process stop between persisting the input and the interrupt.
                self.graph.invoke(None, config)
            return self.graph.get_state(config).values["stage"]

    # 回查订单时调用 observed。找不到订单就保持现状，未知线程也不会凭空生成一份确认记录。
    def observed(self, scope: str, draft_id: str, found: bool):
        thread = scoped_thread(scope, draft_id)
        config = {"configurable": {"thread_id": thread}}
        with self._locked(thread):
            snapshot = self.graph.get_state(config)
            stage = snapshot.values.get("stage")
            # 只有明确查到订单且仍在等待才恢复。已观察到结果后再收同一回执，会直接返回现有阶段。
            if found is True and stage == "waiting":
                if snapshot.next and not snapshot.interrupts:
                    self.graph.invoke(None, config)
                snapshot = self.graph.get_state(config)
                if snapshot.interrupts:
                    # Command 把本机已核实的结果交给 interrupt，节点随后返回 observed，表示曾查到订单，并不表示已交接。
                    self.graph.invoke(Command(resume="java_order_observed"), config)
                return self.graph.get_state(config).values["stage"]
            return stage

    # 关闭应用时同时释放检查点连接和可选的 SQLite 协调连接。
    def close(self):
        with self.mutex:
            self.conn.close()
            if self.gate is not None:
                self.gate.close()
