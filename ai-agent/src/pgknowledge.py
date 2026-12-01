"""Optional production retrieval using a local BGE model and a dedicated pgvector schema."""

import math

from knowledge import (MAX_RESULTS, citation, concept_coverage, concept_features, facet_supported,
                       prepare_document, public_rule_query, tokens, valid_shape)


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

    def __init__(self, dsn, embedder=None, threshold=BGE_THRESHOLD):
        import psycopg
        self.connect = lambda: psycopg.connect(dsn, connect_timeout=5)
        self.embedder = BGEEncoder() if embedder is None else embedder
        self.encoder_id = self.embedder.identifier
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("相似度阈值必须介于 0 和 1 之间")
        self.threshold = threshold

    def install_schema(self):
        """Run as the schema owner when provisioning, after CREATE EXTENSION vector."""
        with self.connect() as conn:
            conn.execute("CREATE SCHEMA IF NOT EXISTS agent_knowledge")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_knowledge.rule (
                    community text NOT NULL, doc_id text NOT NULL, version integer NOT NULL,
                    title text NOT NULL, digest text NOT NULL, published boolean NOT NULL,
                    encoder text NOT NULL, PRIMARY KEY (community,doc_id))""")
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
        texts = [f"{title} {s} {b}" for s, b in chunks]
        vectors = [vector_literal(v) for v in self.embedder.documents(texts)]
        if len(chunks) != len(vectors):
            raise ValueError("索引返回的向量数与片段数不一致")
        with self.connect() as conn:
            conn.execute("""
                INSERT INTO agent_knowledge.rule VALUES (%s,%s,0,'','',false,'')
                ON CONFLICT (community,doc_id) DO NOTHING""", (community, doc_id))
            old_version, old_digest, old_encoder = conn.execute("""
                SELECT version,digest,encoder FROM agent_knowledge.rule
                WHERE community=%s AND doc_id=%s FOR UPDATE""", (community, doc_id)).fetchone()
            if only_if_new and old_version > 0:
                return
            if old_version == version and old_digest == digest and old_encoder == self.encoder_id:
                return
            if version <= old_version:
                raise ValueError("旧版本或同版本内容冲突；请提交递增的新版本")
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

    def withdraw(self, community, doc_id):
        with self.connect() as conn:
            conn.execute("UPDATE agent_knowledge.rule SET published=false WHERE community=%s AND doc_id=%s",
                         (community, doc_id))

    def search(self, community, query):
        if not public_rule_query(query):
            return []
        vector = vector_literal(self.embedder.query(query))
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT r.doc_id,r.version,r.title,p.section,p.body,p.embedding <=> %s::vector AS distance
                FROM agent_knowledge.rule r JOIN agent_knowledge.passage p USING (community,doc_id)
                WHERE r.community=%s AND r.published AND r.encoder=%s
                ORDER BY distance,r.doc_id,p.seq LIMIT %s""", (vector, community, self.encoder_id, MAX_RESULTS)).fetchall()
        # Semantically similar, off-topic questions (e.g. cancelling a parking
        # reservation) are common. Require matching terminology in the passage.
        terms = tokens(query)
        if not terms:
            return []
        hits = []
        concepts = concept_features(query)
        for doc_id, version, title, section, body, distance in rows:
            passage = f"{title} {section} {body}"
            if not facet_supported(query, passage):
                continue
            coverage = len(terms & tokens(passage)) / len(terms)
            corroborated = len(concepts) >= 2 and concept_coverage(concepts, passage) == 1
            if distance is not None and 1 - distance >= self.threshold and (coverage >= MIN_QUERY_COVERAGE or corroborated):
                hits.append(citation(doc_id, version, title, section, body, query))
        return hits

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
