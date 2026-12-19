"""Optional production retrieval using a local BGE model and a dedicated pgvector schema."""

import math

from knowledge import (MAX_RESULTS, MIN_QUERY_COVERAGE, KnowledgeConflict, citation, default_lexicon,
                       existing_publish, index_receipt, prepare_document, public_rule_query,
                       rerank, tokens, valid_shape, validate_version)


# 先对照 knowledge.py 的 SQLite 版本。两条路径共用切片、版本判断和排序，这里把向量比较交给 PostgreSQL。
BGE_MODEL = "BAAI/bge-small-zh-v1.5"
BGE_REVISION = "7999e1d3359715c523056ef9478215996d62a620"
BGE_DIM = 512
BGE_THRESHOLD = 0.50


# 同一个编码器也供本地 SQLite 使用。标识包含模型名称和固定修订，减少不同模型的向量混在一起比较。
class BGEEncoder:
    """The operator preloads the pinned snapshot. No network is used for inference."""

    identifier = BGE_MODEL + "@" + BGE_REVISION

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        # 只加载预先准备好的本地文件。排查初始化失败时先确认依赖和模型缓存，与聊天模型的密钥分开检查。
        self.model = SentenceTransformer(BGE_MODEL, revision=BGE_REVISION, device="cpu",
                                        local_files_only=True, trust_remote_code=False)

    # documents 批量编码候选资料，归一化让向量长度为 1。query 为问题加检索指令，仅取列表中的第一条向量。
    def documents(self, values):
        return self.model.encode(values, normalize_embeddings=True, show_progress_bar=False).tolist()

    def query(self, value):
        return self.documents(["为这个句子生成表示以用于检索相关文章：" + value])[0]


# 向量要和数据库列的 512 维一致。还要排除全零和非有限值，避免产生不可比较的余弦距离。
def vector_literal(values):
    if len(values) != BGE_DIM:
        raise ValueError("向量应为 512 维")
    numbers = [float(v) for v in values]
    if not all(math.isfinite(v) for v in numbers) or not any(numbers):
        raise ValueError("向量包含非有限数或为零向量")
    return "[" + ",".join(str(v) for v in numbers) + "]"


# 这个存储专管知识索引。它不从小区业务订单表里读取数据，也不承担会话检查点的读写。
class PostgresKnowledgeStore:
    """Only the agent_knowledge schema is written. Provision pgvector separately."""

    def __init__(self, dsn, embedder=None, threshold=BGE_THRESHOLD, lexicon=None):
        import psycopg
        # 用函数按需创建连接。测试可传入固定编码器，验证数据库排序与撤回时无需真实模型文件。
        self.connect = lambda: psycopg.connect(dsn, connect_timeout=5)
        self.embedder = BGEEncoder() if embedder is None else embedder
        self.encoder_id = self.embedder.identifier
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("相似度阈值必须介于 0 和 1 之间")
        self.threshold = threshold
        self.lexicon = lexicon

    # 建表前数据库要有 vector 扩展。rule 管理文档元数据，passage 保存切片及与之一一对应的向量。
    def install_schema(self):
        """Run as the schema owner when provisioning, after CREATE EXTENSION vector."""
        with self.connect() as conn:
            conn.execute("CREATE SCHEMA IF NOT EXISTS agent_knowledge")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_knowledge.rule (
                    community text NOT NULL, doc_id text NOT NULL, version bigint NOT NULL,
                    title text NOT NULL, digest text NOT NULL, published boolean NOT NULL,
                    encoder text NOT NULL, PRIMARY KEY (community,doc_id))""")
            # Earlier local installations used int32. Upgrade them once in the provisioning command.
            # 兼容已存在的旧表。仅当旧版本列为 integer 时才扩展成 bigint，避免重复修改已符合要求的表。
            old_type = conn.execute("""
                SELECT data_type FROM information_schema.columns
                WHERE table_schema='agent_knowledge' AND table_name='rule' AND column_name='version'""").fetchone()
            if old_type == ("integer",):
                conn.execute("ALTER TABLE agent_knowledge.rule ALTER COLUMN version TYPE bigint")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_knowledge.passage (
                    community text NOT NULL, doc_id text NOT NULL, seq integer NOT NULL,
                    section text NOT NULL, body text NOT NULL, embedding vector(512) NOT NULL,
                    PRIMARY KEY (community,doc_id,seq),
                    FOREIGN KEY (community,doc_id) REFERENCES agent_knowledge.rule(community,doc_id))""")

    def close(self):
        # Connections are scoped to each index operation / query.
        pass

    # 发布可分为预查版本、锁外编码、锁内复核并更新。两次查版本是为了处理编码期间发生的并发撤回。
    def publish(self, community, doc_id, version, title, sections, *, only_if_new=False):
        chunks, digest = prepare_document(community, doc_id, version, title, sections)
        select = """SELECT version,digest,published,encoder FROM agent_knowledge.rule
                    WHERE community=%s AND doc_id=%s"""

        # 版本 0 是尚未发布的占位行。已有版本的处理沿用 existing_publish，编码器变化时还需要新版本重建。
        def check(row):
            if not row or row[0] == 0:
                return None
            receipt = existing_publish(row[:3], version, digest, only_if_new)
            if receipt and row[2] and row[3] != self.encoder_id and not only_if_new:
                raise KnowledgeConflict("索引模型已变更，须发布新版本")
            return receipt

        # A replay or a tombstone can return immediately even if encoding is offline.
        with self.connect() as conn:
            receipt = check(conn.execute(select, (community, doc_id)).fetchone())
            if receipt:
                return receipt
        # 在外层数据库事务结束后执行耗时计算。数量不一致时停止，不能把第一个片段与第二个片段的向量错配。
        texts = [f"{title} {s} {b}" for s, b in chunks]
        vectors = [vector_literal(v) for v in self.embedder.documents(texts)]
        if len(chunks) != len(vectors):
            raise ValueError("索引返回的向量数与片段数不一致")
        with self.connect() as conn:
            # 先准备一个可加锁的文档行，再用 FOR UPDATE 获取它。若编码期间其他请求已推进版本，此处重新判断。
            conn.execute("""
                INSERT INTO agent_knowledge.rule VALUES (%s,%s,0,'','',false,'')
                ON CONFLICT (community,doc_id) DO NOTHING""", (community, doc_id))
            receipt = check(conn.execute(select + " FOR UPDATE", (community, doc_id)).fetchone())
            if receipt:
                return receipt
            # 旧片段删除、新片段插入、更新发布指针都在同一个事务内完成。中断时不能留下只有半篇的新版本。
            conn.execute("DELETE FROM agent_knowledge.passage WHERE community=%s AND doc_id=%s",
                         (community, doc_id))
            with conn.cursor() as cur:
                cur.executemany("""
                    INSERT INTO agent_knowledge.passage
                    (community,doc_id,seq,section,body,embedding)
                    VALUES (%s,%s,%s,%s,%s,%s::vector)""", [
                    (community, doc_id, idx, section, body, vectors[idx])
                    for idx, (section, body) in enumerate(chunks)])
            conn.execute("""
                UPDATE agent_knowledge.rule SET version=%s,title=%s,digest=%s,published=true,encoder=%s
                WHERE community=%s AND doc_id=%s""", (version, title, digest, self.encoder_id, community, doc_id))
            return index_receipt(version, True)

    # 未见过文档时也记下撤回版本。这样撤回先到、较早的发布后到时，仍可阻止旧内容重新出现。
    def withdraw(self, community, doc_id, version):
        validate_version(version)
        with self.connect() as conn:
            cursor = conn.execute("""
                INSERT INTO agent_knowledge.rule AS previous VALUES (%s,%s,%s,'','',false,'')
                ON CONFLICT(community,doc_id) DO UPDATE SET
                    digest=CASE WHEN EXCLUDED.version=previous.version THEN previous.digest ELSE '' END,
                    version=EXCLUDED.version,published=false
                WHERE previous.version <= EXCLUDED.version""", (community, doc_id, version))
            if cursor.rowcount != 1:
                raise KnowledgeConflict("旧版本撤回请求不能覆盖更新版本")
            conn.execute("DELETE FROM agent_knowledge.passage WHERE community=%s AND doc_id=%s",
                         (community, doc_id))
            return index_receipt(version, False)

    # 目录只需每份文档的开头。过滤小区、发布状态和编码器后稳定分页，不必为“有哪些规则”计算向量。
    def list_rules(self, community, *, offset=0, limit=MAX_RESULTS):
        """List openable documents without embedding a generic directory question."""
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT r.doc_id, r.version, r.title, p.section, p.body
                FROM agent_knowledge.rule r JOIN agent_knowledge.passage p USING (community, doc_id)
                WHERE r.community=%s AND r.published AND r.encoder=%s AND p.seq=0
                ORDER BY r.title, r.doc_id LIMIT %s OFFSET %s""",
                (community, self.encoder_id, limit, offset)).fetchall()
        return [citation(*row) for row in rows]

    # 先检查问题范围并提取检索词，空问题或没有有效词的输入不会触发向量编码。
    def search(self, community, query):
        if not public_rule_query(query):
            return []
        lexicon = self.lexicon or default_lexicon()
        terms = sorted(tokens(query, lexicon))
        if not terms:
            return []
        vector = vector_literal(self.embedder.query(lexicon.normalize(query)))
        # Keep independent candidate lists, even if the nearest neighbours are
        # all from a single long document. Both read the same published snapshot.
        # SQL 分两路生成候选。scoped 先筛选小区和版本可用性，<=> 计算余弦距离，距离越小越相似。
        # pool 一路按距离取候选，另一路按章节和正文的命中词数取候选，各最多 MAX_RESULTS × 6 条。
        # UNION 合并重复项，1 减距离得到相似度。最后在 Python 中统一核对主题和细节，并取最终排名。
        with self.connect() as conn:
            rows = conn.execute("""
                WITH scoped AS (
                    SELECT r.doc_id,r.version,r.title,p.section,p.body,p.seq,
                           p.embedding <=> %s::vector AS distance
                    FROM agent_knowledge.rule r JOIN agent_knowledge.passage p USING (community,doc_id)
                    WHERE r.community=%s AND r.published AND r.encoder=%s
                ), pool AS (
                    (SELECT * FROM scoped ORDER BY distance,doc_id,seq LIMIT %s)
                    UNION
                    (SELECT * FROM scoped ORDER BY
                       (SELECT count(*) FROM unnest(%s::text[]) AS t(term)
                        WHERE strpos(section || ' ' || body, t.term)>0) DESC, distance,doc_id,seq LIMIT %s)
                )
                SELECT doc_id,version,title,section,body,1-distance FROM pool
                WHERE distance IS NOT NULL ORDER BY distance,doc_id,seq""",
                (vector, community, self.encoder_id, MAX_RESULTS*6, terms[:48], MAX_RESULTS*6)).fetchall()
        return [hit["citation"] for hit in rerank(rows, query, lexicon, self.threshold)]

    # 复核引用时用只读、可重复读的事务，同一批引用共享一个数据库快照。每条都要有版本与原文依据。
    def valid(self, community, citations):
        if not citations or len(citations) > MAX_RESULTS or not all(map(valid_shape, citations)):
            return False
        with self.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for c in citations:
                result = conn.execute("""
                    SELECT 1 FROM agent_knowledge.rule r JOIN agent_knowledge.passage p USING(community,doc_id)
                    WHERE r.community=%s AND r.doc_id=%s AND r.version=%s AND r.published AND r.encoder=%s
                      AND r.title=%s AND p.section=%s AND strpos(p.body,%s)>0 LIMIT 1""",
                    (community, c["docId"], c["version"], self.encoder_id, c["title"], c["section"], c["quote"])).fetchone()
                if result is None:
                    return False
        return True
