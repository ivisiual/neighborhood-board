"""Optional production retrieval using a local BGE model and a dedicated pgvector schema."""

import math

from knowledge import (MAX_RESULTS, KnowledgeConflict, citation, concept_coverage, concept_features,
                       default_lexicon, existing_publish, facet_supported, index_receipt, prepare_document, public_rule_query,
                       tokens, valid_shape, validate_version)


BGE_MODEL = "BAAI/bge-small-zh-v1.5"
BGE_REVISION = "7999e1d3359715c523056ef9478215996d62a620"
BGE_DIM = 512
BGE_THRESHOLD = 0.50
MIN_QUERY_COVERAGE = 0.30


class BGEEncoder:
    """The operator preloads the pinned snapshot. No network is used for inference."""

    identifier = BGE_MODEL + "@" + BGE_REVISION

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(BGE_MODEL, revision=BGE_REVISION, device="cpu",
                                        local_files_only=True, trust_remote_code=False)

    def documents(self, values):
        return self.model.encode(values, normalize_embeddings=True, show_progress_bar=False).tolist()

    def query(self, value):
        return self.documents(["为这个句子生成表示以用于检索相关文章：" + value])[0]


def vector_literal(values):
    if len(values) != BGE_DIM:
        raise ValueError("向量应为 512 维")
    numbers = [float(v) for v in values]
    if not all(math.isfinite(v) for v in numbers) or not any(numbers):
        raise ValueError("向量包含非有限数或为零向量")
    return "[" + ",".join(str(v) for v in numbers) + "]"


class PostgresKnowledgeStore:
    """Only the agent_knowledge schema is written. Provision pgvector separately."""

    def __init__(self, dsn, embedder=None, threshold=BGE_THRESHOLD, lexicon=None):
        import psycopg
        self.connect = lambda: psycopg.connect(dsn, connect_timeout=5)
        self.embedder = BGEEncoder() if embedder is None else embedder
        self.encoder_id = self.embedder.identifier
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("相似度阈值必须介于 0 和 1 之间")
        self.threshold = threshold
        self.lexicon = lexicon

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

    def publish(self, community, doc_id, version, title, sections, *, only_if_new=False):
        chunks, digest = prepare_document(community, doc_id, version, title, sections)
        select = """SELECT version,digest,published,encoder FROM agent_knowledge.rule
                    WHERE community=%s AND doc_id=%s"""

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
        texts = [f"{title} {s} {b}" for s, b in chunks]
        vectors = [vector_literal(v) for v in self.embedder.documents(texts)]
        if len(chunks) != len(vectors):
            raise ValueError("索引返回的向量数与片段数不一致")
        with self.connect() as conn:
            conn.execute("""
                INSERT INTO agent_knowledge.rule VALUES (%s,%s,0,'','',false,'')
                ON CONFLICT (community,doc_id) DO NOTHING""", (community, doc_id))
            receipt = check(conn.execute(select + " FOR UPDATE", (community, doc_id)).fetchone())
            if receipt:
                return receipt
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

    def search(self, community, query):
        if not public_rule_query(query):
            return []
        lexicon = self.lexicon or default_lexicon()
        topics = lexicon.topic_features(query)
        vector = vector_literal(self.embedder.query(lexicon.normalize(query)))
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT r.doc_id,r.version,r.title,p.section,p.body,p.embedding <=> %s::vector AS distance
                FROM agent_knowledge.rule r JOIN agent_knowledge.passage p USING (community,doc_id)
                WHERE r.community=%s AND r.published AND r.encoder=%s
                ORDER BY distance,r.doc_id,p.seq LIMIT %s""", (vector, community, self.encoder_id, MAX_RESULTS * 6 if topics else MAX_RESULTS)).fetchall()
        # Semantically similar, off-topic questions (e.g. cancelling a parking
        # reservation) are common. Require matching terminology in the passage.
        terms = tokens(query, lexicon)
        if not terms:
            return []
        hits = []
        concepts = concept_features(query, lexicon)
        for doc_id, version, title, section, body, distance in rows:
            passage = f"{title} {section} {body}"
            if not facet_supported(query, passage, lexicon):
                continue
            coverage = len(terms & tokens(passage, lexicon)) / len(terms)
            corroborated = len(concepts) >= 2 and concept_coverage(concepts, passage, lexicon) == 1
            if distance is None or 1 - distance < self.threshold:
                continue
            score = 1 - distance
            if topics:
                heading = lexicon.topic_match(topics, section, body)
                if heading is None:
                    continue
                score += 0.25 * heading + 0.12 * coverage
            elif coverage < MIN_QUERY_COVERAGE and not corroborated:
                continue
            hits.append((score, citation(doc_id, version, title, section, body, query, lexicon)))
        hits.sort(key=lambda pair: -pair[0])
        return [hit for _, hit in hits[:MAX_RESULTS]]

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
