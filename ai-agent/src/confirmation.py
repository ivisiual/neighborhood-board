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


class Confirmation(TypedDict):
    draftId: str
    stage: str


def await_java(state: Confirmation):
    # This node is replayed on resume. Keep all business calls outside the graph.
    evidence = interrupt({"draftId": state["draftId"], "stage": "waiting"})
    if evidence != "java_order_observed":
        raise ValueError("Expected a verified Java order result")
    return {"stage": "observed"}


def scoped_thread(scope: str, draft_id: str) -> str:
    if not scope or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", draft_id):
        raise ValueError("Missing conversation scope or invalid draft identifier")
    data = json.dumps([scope, draft_id], separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


class ConfirmationStore:
    """Only scoped draft identifiers and stages enter native checkpoints.

    wait and observed return the recorded stage; an unknown draft returns None from observed.
    """

    def __init__(self, database):
        database = str(database)
        self.mutex = Lock()
        self.is_postgres = database.startswith(("postgres://", "postgresql://"))
        self.gate = None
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
                gate_path = ":memory:" if database == ":memory:" else database + ".confirmation-lock"
                self.gate = sqlite3.connect(gate_path, timeout=10, check_same_thread=False)
            with self._locked(hashlib.sha256(b"agent-confirmation-schema-v1").hexdigest(), schema_setup=True):
                if self.is_postgres:
                    self.conn.execute("CREATE SCHEMA IF NOT EXISTS agent_confirmation")
                    self.conn.execute("SET search_path TO agent_confirmation")
                saver.setup()
            graph = StateGraph(Confirmation)
            graph.add_node("await_java", await_java)
            graph.add_edge(START, "await_java")
            graph.add_edge("await_java", END)
            self.graph = graph.compile(checkpointer=saver)
        except BaseException:
            self.close()
            raise

    @contextmanager
    def _locked(self, thread_id, *, schema_setup=False):
        # Single connections are shared by FastAPI worker threads. The DB lock also
        # covers independent service processes between get_state and invoke.
        with self.mutex:
            if self.is_postgres:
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
                try:
                    yield
                finally:
                    self.conn.execute("SELECT pg_advisory_unlock(%s)", (key,))
            else:
                self.gate.execute("BEGIN IMMEDIATE")
                try:
                    yield
                finally:
                    self.gate.rollback()

    def wait(self, scope: str, draft_id: str):
        thread = scoped_thread(scope, draft_id)
        config = {"configurable": {"thread_id": thread}}
        with self._locked(thread):
            snapshot = self.graph.get_state(config)
            if not snapshot.values:
                self.graph.invoke({"draftId": draft_id, "stage": "waiting"}, config)
            elif snapshot.next and not snapshot.interrupts:
                # Recover a process stop between persisting the input and the interrupt.
                self.graph.invoke(None, config)
            return self.graph.get_state(config).values["stage"]

    def observed(self, scope: str, draft_id: str, found: bool):
        thread = scoped_thread(scope, draft_id)
        config = {"configurable": {"thread_id": thread}}
        with self._locked(thread):
            snapshot = self.graph.get_state(config)
            stage = snapshot.values.get("stage")
            if found is True and stage == "waiting":
                if snapshot.next and not snapshot.interrupts:
                    self.graph.invoke(None, config)
                snapshot = self.graph.get_state(config)
                if snapshot.interrupts:
                    self.graph.invoke(Command(resume="java_order_observed"), config)
                return self.graph.get_state(config).values["stage"]
            return stage

    def close(self):
        with self.mutex:
            self.conn.close()
            if self.gate is not None:
                self.gate.close()
