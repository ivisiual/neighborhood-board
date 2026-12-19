"""Conversation checkpoints. The database never stores prompts or credentials."""

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg


# 阅读路线｜一次请求先 begin，可能经过 reserve_draft，最后 finish。出错时 API 会调用 release。
# 区分三个值很重要。scope 区分对话，message 区分一次发送，lease 区分哪次执行仍有权写入。
class TurnConflict(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


# 先把多项组成 JSON 数组再算固定长度摘要。这样参数边界明确，换顺序或换其中一项会改变键。
def digest(*values: str) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


# 小区、住户和对话任何一个变化都要分开存。新助手额外带命名空间，老订餐键继续兼容过去的数据。
def conversation_scope(community, member, conversation, namespace=None):
    """Legacy meal sessions keep the historical key. Other assistants get a namespace."""
    if namespace:
        return digest("profile", namespace, community, member, conversation)
    return digest(community, member, conversation)


# Ticket 是一次执行持有的凭据。memory 是开始时的状态，replay 表示这条消息以前已经成功完成。
@dataclass
class Ticket:
    scope: str
    message: str
    payload: str
    lease: str
    memory: dict
    replay: bool
    # 若中途断网，可能已有 draft_args 而 replay 仍为假。前者记录已选参数，后者记录是否完成整轮。
    draft_args: dict | None


class TurnStore:
    """A short database transaction reserves a turn. Network calls run outside it."""

    # clock 允许测试推进时间。传 PostgreSQL 地址就用服务端数据库，传本地文件名则用 SQLite。
    def __init__(self, database, clock=time.time):
        self.database = str(database)
        self.pg = self.database.startswith(("postgres://", "postgresql://"))
        self.clock = clock
        with self.transaction() as run:
            if self.pg:
                run("CREATE SCHEMA IF NOT EXISTS agent_runtime")
                run("SET LOCAL search_path TO agent_runtime")
            # conversations 每个会话一行。memory 保存最新进度，revision 标记新完成了几轮，until_time 是占用截止时间。
            run("""CREATE TABLE IF NOT EXISTS conversations (
                scope TEXT PRIMARY KEY, memory TEXT NOT NULL DEFAULT '{}',
                lease TEXT NOT NULL DEFAULT '', until_time BIGINT NOT NULL DEFAULT 0, revision BIGINT NOT NULL DEFAULT 0)""")
            # turns 每条消息一行。before_state 是这句话执行前的快照，能让重试仍按当时的菜单理解“第二个”。
            run("""CREATE TABLE IF NOT EXISTS turns (
                scope TEXT NOT NULL, message TEXT NOT NULL, payload TEXT NOT NULL,
                before_state TEXT NOT NULL, draft_args TEXT, draft_id TEXT, revision BIGINT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(scope,message))""")
            # 按会话和草稿号建索引，回查订单时可以快速核对归属。饮食偏好按住户维度存，不随会话结束而清空。
            run("CREATE INDEX IF NOT EXISTS turn_drafts ON turns(scope,draft_id)")
            run("""CREATE TABLE IF NOT EXISTS food_preferences (
                owner TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(owner,name))""")
            run("""CREATE TABLE IF NOT EXISTS member_limits (
                member TEXT PRIMARY KEY, minute BIGINT NOT NULL, used INTEGER NOT NULL)""")

    # 用 with self.transaction() as run 取得临时 SQL 执行函数。yield 把执行权交给 with 内部的代码。
    @contextmanager
    def transaction(self):
        conn = psycopg.connect(self.database) if self.pg else sqlite3.connect(self.database, timeout=5)
        try:
            if self.pg:
                conn.execute("SET LOCAL search_path TO agent_runtime")
            else:
                # SQLite 在事务开始时申请写锁。PostgreSQL 则在需要时通过 FOR UPDATE 锁定对应会话行。
                conn.execute("BEGIN IMMEDIATE")

            # 调用方统一使用问号占位，适配器只转换占位符，参数值仍单独传给驱动。
            def run(sql, args=()):
                return conn.execute(sql.replace("?", "%s") if self.pg else sql, args)

            yield run
            # 正常退出 with 才提交。内部抛出异常会进入回滚分支，最后无论成功与否都关闭本次连接。
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    # 第一阶段，领取本次执行的处理权。下面的检查和修改在一个短事务里完成。
    def begin(self, community, member, conversation, message, payload, *, namespace=None):
        now = int(self.clock())
        scope = conversation_scope(community, member, conversation, namespace)
        # 限流键不含 conversation，因此同一人开两个聊天窗口仍然共享本分钟额度。
        bucket = digest("profile", namespace, community, member) if namespace else digest(community, member)
        with self.transaction() as run:
            # 先确保存在可锁定的会话行。并发首次发言时，主键冲突的请求沿用已有行。
            run("INSERT INTO conversations(scope) VALUES (?) ON CONFLICT DO NOTHING", (scope,))
            lock = " FOR UPDATE" if self.pg else ""
            memory, until, revision = run("SELECT memory,until_time,revision FROM conversations WHERE scope=?" + lock,
                                (scope,)).fetchone()
            # 有尚未到期的处理任务就返回 409，让后来的请求稍等，避免同时拿相同记忆生成两个新进度。
            if until > now:
                raise TurnConflict(409, "TURN_IN_PROGRESS")
            # found 按查询顺序包含内容摘要、旧快照、草稿参数、当时的版本、完成标记。找不到说明是新消息。
            found = run("SELECT payload,before_state,draft_args,revision,done FROM turns WHERE scope=? AND message=?",
                        (scope, message)).fetchone()
            # 比如第一次发“两份”，随后用同一个消息号改发“三份”，就属于内容冲突。修改内容需要新的消息号。
            if found and found[0] != payload:
                raise TurnConflict(409, "IDEMPOTENCY_CONFLICT")
            # 如果之前没做完，期间别的回合已经推进了会话，就不能从旧快照继续写回覆盖新进度。
            if found and not found[4] and revision != found[3]:
                raise TurnConflict(409, "STALE_TURN")
            if not found:
                run("""INSERT INTO turns(scope,message,payload,before_state,revision)
                    VALUES (?,?,?,?,?)""", (scope, message, payload, memory, revision))
            # 以整分钟为单位累计本次尝试。数据库冲突更新把“读取并加一”合成一条语句，跨分钟重置为 1。
            minute = now // 60
            count = run("""INSERT INTO member_limits(member,minute,used) VALUES (?,?,1)
                ON CONFLICT(member) DO UPDATE SET minute=excluded.minute,
                used=CASE WHEN member_limits.minute=excluded.minute THEN member_limits.used+1 ELSE 1 END
                RETURNING used""", (bucket, minute)).fetchone()[0]
            if count > 10:
                raise TurnConflict(429, "RATE_LIMITED")
            # 用随机标记区分此次占用，最长登记 120 秒。超时后别的执行可以接管，原执行提交时仍要核对标记。
            lease = uuid.uuid4().hex
            run("UPDATE conversations SET lease=?,until_time=? WHERE scope=?", (lease, now+120, scope))
            # 已有记录从当时的 before_state 开始。只有完成过才是重放，重放也可能需要重新读取最新业务事实。
            return Ticket(scope, message, payload, lease, json.loads(found[1] if found else memory),
                          bool(found and found[4]), json.loads(found[2]) if found and found[2] else None)

    # 第二阶段，写操作前先单独保存最少参数。此时还不知道 Java 会生成什么草稿号。
    def reserve_draft(self, ticket, arguments):
        """Persist the chosen operation before Java can receive it, including across a crash."""
        # 已有登记只能原样复用。若这是旧的已完成查询且原来没登记写操作，重放也不能变成新写操作。
        if ticket.draft_args:
            if ticket.draft_args != arguments:
                raise TurnConflict(409, "IDEMPOTENCY_CONFLICT")
            return
        if ticket.replay:
            raise TurnConflict(409, "REFRESH_REQUIRED")
        with self.transaction() as run:
            # WHERE 同时检查消息未完成和处理权仍属于自己。rowcount 必须是 1，防止在失去处理权后继续请求 Java。
            changed = run("""UPDATE turns SET draft_args=? WHERE scope=? AND message=? AND done=0
                AND EXISTS (SELECT 1 FROM conversations WHERE scope=? AND lease=?)""",
                (json.dumps(arguments), ticket.scope, ticket.message, ticket.scope, ticket.lease))
            if changed.rowcount != 1:
                raise TurnConflict(409, "TURN_IN_PROGRESS")

    # 第三阶段，核对处理权后才更新结果。网络等待发生在 begin 与 finish 之间，不占用这里的数据库连接。
    def finish(self, ticket, memory, draft_args=None, *, preferences=None):
        with self.transaction() as run:
            lock = " FOR UPDATE" if self.pg else ""
            lease = run("SELECT lease FROM conversations WHERE scope=?" + lock, (ticket.scope,)).fetchone()
            if not lease or lease[0] != ticket.lease:
                raise TurnConflict(409, "TURN_IN_PROGRESS")
            # 已完成消息的重放仍然释放处理权，但不会把旧记忆写成最新进度，也不会重做偏好修改。
            if not ticket.replay:
                if preferences is not None:
                    preferences.save(run)
                # 只有本轮生成报价才保存它与消息的对应关系。插问规则时留在记忆里的旧草稿不算新生成的。
                run("""UPDATE turns SET done=1,draft_args=?,draft_id=? WHERE scope=? AND message=?""",
                    (json.dumps(draft_args) if draft_args else None,
                     memory.get("draftId") if draft_args else None, ticket.scope, ticket.message))
                # 递增版本与保存记忆一起提交。后续请求能看到完整的新状态，避免只更新其中一个字段。
                run("UPDATE conversations SET memory=?,revision=revision+1 WHERE scope=?", (json.dumps(memory), ticket.scope))
            run("UPDATE conversations SET lease='',until_time=0 WHERE scope=?", (ticket.scope,))

    # 异常出口。按 scope 和 lease 一起释放，已经被接管的任务不能误清掉别人的占用标记。
    def release(self, ticket):
        with self.transaction() as run:
            run("UPDATE conversations SET lease='',until_time=0 WHERE scope=? AND lease=?",
                (ticket.scope, ticket.lease))

    # 回执要同时匹配会话、草稿和已完成回合。这里只判断归属，订单是否真的存在还要查 Java。
    def owns_draft(self, scope, draft_id):
        with self.transaction() as run:
            return run("SELECT 1 FROM turns WHERE scope=? AND draft_id=? AND done=1 LIMIT 1",
                       (scope, draft_id)).fetchone() is not None
