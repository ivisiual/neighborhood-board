"""Conversation checkpoints. The database never stores prompts or credentials."""

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg


class TurnConflict(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


def digest(*values: str) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def conversation_scope(community, member, conversation, namespace=None):
    """Legacy meal sessions keep the historical key. Other assistants get a namespace."""
    if namespace:
        return digest("profile", namespace, community, member, conversation)
    return digest(community, member, conversation)


@dataclass
class Ticket:
    scope: str
    message: str
    payload: str
    lease: str
    memory: dict
    replay: bool
    draft_args: dict | None


class TurnStore:
    """A short database transaction reserves a turn. Network calls run outside it."""

    def __init__(self, database, clock=time.time):
        self.database = str(database)
        self.pg = self.database.startswith(("postgres://", "postgresql://"))
        self.clock = clock
        with self.transaction() as run:
            if self.pg:
                run("CREATE SCHEMA IF NOT EXISTS agent_runtime")
                run("SET LOCAL search_path TO agent_runtime")
            run("""CREATE TABLE IF NOT EXISTS conversations (
                scope TEXT PRIMARY KEY, memory TEXT NOT NULL DEFAULT '{}',
                lease TEXT NOT NULL DEFAULT '', until_time BIGINT NOT NULL DEFAULT 0, revision BIGINT NOT NULL DEFAULT 0)""")
            run("""CREATE TABLE IF NOT EXISTS turns (
                scope TEXT NOT NULL, message TEXT NOT NULL, payload TEXT NOT NULL,
                before_state TEXT NOT NULL, draft_args TEXT, draft_id TEXT, revision BIGINT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(scope,message))""")
            run("CREATE INDEX IF NOT EXISTS turn_drafts ON turns(scope,draft_id)")
            run("""CREATE TABLE IF NOT EXISTS food_preferences (
                owner TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(owner,name))""")
            run("""CREATE TABLE IF NOT EXISTS member_limits (
                member TEXT PRIMARY KEY, minute BIGINT NOT NULL, used INTEGER NOT NULL)""")

    @contextmanager
    def transaction(self):
        conn = psycopg.connect(self.database) if self.pg else sqlite3.connect(self.database, timeout=5)
        try:
            if self.pg:
                conn.execute("SET LOCAL search_path TO agent_runtime")
            else:
                conn.execute("BEGIN IMMEDIATE")

            def run(sql, args=()):
                return conn.execute(sql.replace("?", "%s") if self.pg else sql, args)

            yield run
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def begin(self, community, member, conversation, message, payload, *, namespace=None):
        now = int(self.clock())
        scope = conversation_scope(community, member, conversation, namespace)
        bucket = digest("profile", namespace, community, member) if namespace else digest(community, member)
        with self.transaction() as run:
            run("INSERT INTO conversations(scope) VALUES (?) ON CONFLICT DO NOTHING", (scope,))
            lock = " FOR UPDATE" if self.pg else ""
            memory, until, revision = run("SELECT memory,until_time,revision FROM conversations WHERE scope=?" + lock,
                                (scope,)).fetchone()
            if until > now:
                raise TurnConflict(409, "TURN_IN_PROGRESS")
            found = run("SELECT payload,before_state,draft_args,revision,done FROM turns WHERE scope=? AND message=?",
                        (scope, message)).fetchone()
            if found and found[0] != payload:
                raise TurnConflict(409, "IDEMPOTENCY_CONFLICT")
            if found and not found[4] and revision != found[3]:
                raise TurnConflict(409, "STALE_TURN")
            if not found:
                run("""INSERT INTO turns(scope,message,payload,before_state,revision)
                    VALUES (?,?,?,?,?)""", (scope, message, payload, memory, revision))
            minute = now // 60
            count = run("""INSERT INTO member_limits(member,minute,used) VALUES (?,?,1)
                ON CONFLICT(member) DO UPDATE SET minute=excluded.minute,
                used=CASE WHEN member_limits.minute=excluded.minute THEN member_limits.used+1 ELSE 1 END
                RETURNING used""", (bucket, minute)).fetchone()[0]
            if count > 10:
                raise TurnConflict(429, "RATE_LIMITED")
            lease = uuid.uuid4().hex
            run("UPDATE conversations SET lease=?,until_time=? WHERE scope=?", (lease, now+120, scope))
            return Ticket(scope, message, payload, lease, json.loads(found[1] if found else memory),
                          bool(found and found[4]), json.loads(found[2]) if found and found[2] else None)

    def reserve_draft(self, ticket, arguments):
        """Persist the chosen operation before Java can receive it, including across a crash."""
        if ticket.draft_args:
            if ticket.draft_args != arguments:
                raise TurnConflict(409, "IDEMPOTENCY_CONFLICT")
            return
        if ticket.replay:
            raise TurnConflict(409, "REFRESH_REQUIRED")
        with self.transaction() as run:
            changed = run("""UPDATE turns SET draft_args=? WHERE scope=? AND message=? AND done=0
                AND EXISTS (SELECT 1 FROM conversations WHERE scope=? AND lease=?)""",
                (json.dumps(arguments), ticket.scope, ticket.message, ticket.scope, ticket.lease))
            if changed.rowcount != 1:
                raise TurnConflict(409, "TURN_IN_PROGRESS")

    def finish(self, ticket, memory, draft_args=None, *, preferences=None):
        with self.transaction() as run:
            lock = " FOR UPDATE" if self.pg else ""
            lease = run("SELECT lease FROM conversations WHERE scope=?" + lock, (ticket.scope,)).fetchone()
            if not lease or lease[0] != ticket.lease:
                raise TurnConflict(409, "TURN_IN_PROGRESS")
            if not ticket.replay:
                if preferences is not None:
                    preferences.save(run)
                run("""UPDATE turns SET done=1,draft_args=?,draft_id=? WHERE scope=? AND message=?""",
                    (json.dumps(draft_args) if draft_args else None,
                     memory.get("draftId") if draft_args else None, ticket.scope, ticket.message))
                run("UPDATE conversations SET memory=?,revision=revision+1 WHERE scope=?", (json.dumps(memory), ticket.scope))
            run("UPDATE conversations SET lease='',until_time=0 WHERE scope=?", (ticket.scope,))

    def release(self, ticket):
        with self.transaction() as run:
            run("UPDATE conversations SET lease='',until_time=0 WHERE scope=? AND lease=?",
                (ticket.scope, ticket.lease))

    def owns_draft(self, scope, draft_id):
        with self.transaction() as run:
            return run("SELECT 1 FROM turns WHERE scope=? AND draft_id=? AND done=1 LIMIT 1",
                       (scope, draft_id)).fetchone() is not None
