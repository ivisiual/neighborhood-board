import os
import multiprocessing
import sys
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from confirmation import ConfirmationStore, scoped_thread


def run_worker(database, scope, draft, operation):
    store = ConfirmationStore(database)
    try:
        if operation == "wait":
            return store.wait(scope, draft)
        return store.observed(scope, draft, True)
    finally:
        store.close()


class ConfirmationBehavior:
    def verify_restart(self, database):
        scope, other, draft = uuid4().hex, uuid4().hex, "draft-" + uuid4().hex
        config = {"configurable": {"thread_id": scoped_thread(scope, draft)}}
        store = ConfirmationStore(database)
        try:
            self.assertEqual(store.wait(scope, draft), "waiting")
            state = store.graph.get_state(config)
            self.assertEqual(state.next, ("await_java",))
            self.assertEqual(len(state.interrupts), 1)
            self.assertEqual(state.values, {"draftId": draft, "stage": "waiting"})
            before = len(list(store.graph.get_state_history(config)))
            self.assertEqual(store.wait(scope, draft), "waiting")
            self.assertEqual(store.observed(scope, draft, False), "waiting")
            self.assertEqual(store.observed(other, draft, True), None)
            self.assertEqual(store.observed(scope, "unknown", True), None)
            self.assertEqual(len(list(store.graph.get_state_history(config))), before)
        finally:
            store.close()
        restarted = ConfirmationStore(database)
        try:
            self.assertEqual(restarted.observed(scope, draft, True), "observed")
            self.assertEqual(restarted.graph.get_state(config).next, ())
            after = len(list(restarted.graph.get_state_history(config)))
            self.assertGreater(after, before)
            self.assertEqual(restarted.observed(scope, draft, True), "observed")
            self.assertEqual(restarted.wait(scope, draft), "observed")
            self.assertEqual(len(list(restarted.graph.get_state_history(config))), after)
        finally:
            restarted.close()

    def verify_concurrent_workers(self, database):
        scope, draft = uuid4().hex, "draft-" + uuid4().hex
        with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
            for operation, expected in (("wait", "waiting"), ("observe", "observed")):
                workers = [pool.submit(run_worker, database, scope, draft, operation) for _ in range(2)]
                self.assertEqual([worker.result(timeout=15) for worker in workers], [expected] * 2)
        store = ConfirmationStore(database)
        try:
            cfg = {"configurable": {"thread_id": scoped_thread(scope, draft)}}
            history = list(store.graph.get_state_history(cfg))
            self.assertEqual(sum(state.values.get("stage") == "observed" for state in history), 1)
        finally:
            store.close()


class SQLiteConfirmationTest(ConfirmationBehavior, unittest.TestCase):
    def test_restart_isolation_and_idempotency(self):
        with tempfile.TemporaryDirectory() as directory:
            self.verify_restart(Path(directory) / "checkpoints.sqlite")

    def test_concurrent_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            self.verify_concurrent_workers(Path(directory) / "checkpoints.sqlite")


@unittest.skipUnless(os.getenv("AGENT_TEST_PG_DSN"), "requires a dedicated PostgreSQL test database")
class PostgresConfirmationTest(ConfirmationBehavior, unittest.TestCase):
    def test_restart_isolation_and_idempotency(self):
        self.verify_restart(os.environ["AGENT_TEST_PG_DSN"])

    def test_concurrent_workers(self):
        self.verify_concurrent_workers(os.environ["AGENT_TEST_PG_DSN"])

    def test_schema_isolated(self):
        store = ConfirmationStore(os.environ["AGENT_TEST_PG_DSN"])
        try:
            schema = store.conn.execute("SELECT current_schema() AS name").fetchone()["name"]
            self.assertEqual(schema, "agent_confirmation")
            table = store.conn.execute("SELECT to_regclass('agent_confirmation.checkpoints') AS name").fetchone()["name"]
            self.assertIsNotNone(table)
        finally:
            store.close()
