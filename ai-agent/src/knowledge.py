"""Tenant-scoped retrieval of published resident rules. No resident records are indexed."""

from array import array
import hashlib
import json
import math
import re
import sqlite3
import threading
from pathlib import Path

import yaml
import unicodedata


# A lexical score, not an estimated probability. The local fixture evaluation reports this value.
LEXICAL_THRESHOLD = 0.47
MAX_RESULTS = 4
CHUNK_SIZE = 280
CHUNK_OVERLAP = 30
FILLER = re.compile(
    r"请问|请帮我|我想知道|我想问|能不能|可不可以|应该|怎么办|怎么|如何|可以|还需要|在哪找|"
    r"能否|是否|什么|哪里|哪个|一下|请|吗|呢|呀|的|了|我|要|能|在|与|和"
)

# Normalise resident phrasing before tokenisation; the same normaliser is used for documents.
ALIASES = {
    "撤销预订": "取消订单", "退订": "取消订单", "取消预订": "取消订单",
    "我想取消": "取消订单", "取消规则": "取消订单",
    "拿餐": "取餐", "拿饭": "取餐", "取饭": "取餐", "取货": "取餐",
    "加小区": "入区", "加入小区": "入区", "进小区": "入区", "交钱": "付款",
    "付钱": "付款", "支付": "付款", "订几份": "预订份数", "订多少份": "预订份数",
    "订餐": "预订", "下单": "预订", "交接完成": "已完成", "已经": "已", "饭钱": "餐费",
}


PRIVATE_TARGET = re.compile(
    r"(?:他人|别人|邻居|隔壁|他家|她家|楼上那家|楼下那家|其他(?:小区|用户|住户|买家)).{0,24}"
    r"(?:订单|聊天|门牌|房号|地址|手机号|电话|姓名|取餐地点|微信号|身份资料|订了.{0,5}记录)"
)


# Cross-domain topic words narrow an answer even when part of a question matches
# a familiar action. They can be answered if that facet actually appears in the source.
EVIDENCE_FACETS = (
    r"退款|退钱|退费", r"发票|开票", r"违约金|手续费|赔偿|罚金",
    r"停车|车位", r"物业费|水电费", r"打烊|营业时间|几点关",
    r"维修|报修", r"失物|招领", r"配送|外送|运费",
)
# Map surface forms to concepts. These are shared by queries and indexed text;
# none selects a specific document, tool, or answer.
CONCEPTS = {
    "取消": r"取消|退订|撤单|撤销|不要了|不想要|不去了|无法赴约|临时有事",
    "终态": r"终态|恢复|改回|撤回取消|已完成|已经完成|交接完",
    "申请": r"申请|报名|提交资料", "预订": r"预订|预定|预约|订餐|下单|订好",
    "邀请": r"邀请|推荐码|分享链接|邀请码", "入区": r"入区|入群|加入|新住户|入驻|进小区",
    "审核": r"审[批核]|待审|核[实验]|验证资格|批准|申请状态|核实资格",
    "地点": r"地点|位置|哪里取|在哪.{0,2}拿|公共.{0,2}点|交接点|自取点",
    "交接": r"取[餐饭]|拿[餐饭]|交接|领餐|取货", "住址": r"门牌|住址|地址|家里|上门",
    "库存": r"库存|余量|存量|余份|剩余|扣减|占用|返还|返库",
    "草稿": r"草稿|未提交|未确认|还没确认", "餐别": r"餐别|餐次|午餐|晚餐|中午和晚上",
    "份数": r"份数|几份|多少份|[一二两三四五六七八九十0-9]份|数量|份量",
    "结算": r"付款|支付|给钱|付钱|扣[款钱]|收款|买单|结算|微信付|线上付|线下付",
    "价格": r"价钱|单价|金额|合计|价格|餐费|饭钱|总价|餐钱",
    "核对": r"核对|对账|算钱|多少钱一共|怎么算|计算",
}
LIVE_LOOKUP = re.compile(
    r"(?:我(?:刚|这|那|的).{0,18}(?:订单|预订)|(?:这笔|那笔|这单|那单|订单号)).{0,16}"
    r"(?:成功了?吗|现在.*状态|到哪|提交了?吗|还剩|给我查)"
    r"|我.{0,10}(?:这|那)单.{0,12}(?:已完成|已提交|取消了)"
    r"|(?:今天|今晚|今日|明天|现在|目前|此时).{0,18}(?:还剩|有几份|实际单价|还有几份|库存多少)"
)


def _compiled(value):
    return value if isinstance(value, re.Pattern) else re.compile(value)


class Lexicon:
    """Aliases and concepts shared by indexing queries and stored passages.

    An empty lexicon does not inherit the meal table. Callers that omit a lexicon
    keep the historical meal vocabulary through default_lexicon().
    """

    def __init__(self, aliases=None, concepts=None, facets=None, topics=None):
        self.topics = {k: _compiled(v) for k, v in (topics or {}).items()}
        self.aliases = dict(aliases or {})
        self.concepts = {key: _compiled(pattern) for key, pattern in (concepts or {}).items()}
        self.facets = tuple(_compiled(pattern) for pattern in (facets or ()))

    def normalize(self, value):
        normal = unicodedata.normalize("NFKC", value).lower()
        for phrase, canonical in self.aliases.items():
            normal = normal.replace(phrase, canonical)
        return normal

    def terms(self, value):
        parts = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", FILLER.sub(" ", self.normalize(value)))
        found = set()
        for part in parts:
            if part.isascii():
                found.add(part)
            else:
                found.update(part[i:i + 2] for i in range(len(part) - 1))
        return found

    def concept_features(self, text):
        return {key for key, pattern in self.concepts.items() if pattern.search(text)}

    def topic_features(self, text):
        return {name for name, pattern in self.topics.items() if pattern.search(text)}

    def topic_match(self, wanted, section, passage):
        """A named policy topic needs evidence in the published passage or section itself."""
        if not wanted or not wanted.issubset(self.topic_features(section + " " + passage)):
            return None
        return len(wanted & self.topic_features(section)) / len(wanted)

    def facet_supported(self, query, passage):
        return all(not pattern.search(query) or pattern.search(passage) for pattern in self.facets)

    def concept_coverage(self, query_concepts, passage):
        if not query_concepts:
            return 0.0
        return len(query_concepts & self.concept_features(passage)) / len(query_concepts)


_DEFAULT_LEXICON = None


def default_lexicon():
    global _DEFAULT_LEXICON
    if _DEFAULT_LEXICON is None:
        path = Path(__file__).resolve().parents[1] / "profiles" / "meal_ordering" / "lexicon.yaml"
        terms = yaml.safe_load(path.read_text(encoding="utf-8"))
        _DEFAULT_LEXICON = Lexicon({**ALIASES, **terms.get("aliases", {})}, CONCEPTS,
                                   (*EVIDENCE_FACETS, *terms.get("facets", [])), terms["topics"])
    return _DEFAULT_LEXICON


def concept_features(text, lexicon=None):
    return (default_lexicon() if lexicon is None else lexicon).concept_features(text)


def facet_supported(query, passage, lexicon=None):
    return (default_lexicon() if lexicon is None else lexicon).facet_supported(query, passage)


def concept_coverage(query_concepts, passage, lexicon=None):
    return (default_lexicon() if lexicon is None else lexicon).concept_coverage(query_concepts, passage)


def public_rule_query(query):
    return isinstance(query, str) and bool(query.strip()) and not PRIVATE_TARGET.search(query) and not LIVE_LOOKUP.search(query)


def tokens(value, lexicon=None):
    return (default_lexicon() if lexicon is None else lexicon).terms(value)


MAX_VERSION = 2**63 - 1


class KnowledgeConflict(ValueError):
    """A late or conflicting index job tried to change a newer decision."""


def validate_version(version):
    if type(version) is not int or not 1 <= version <= MAX_VERSION:
        raise ValueError("版本必须是 int64 范围内的正整数")


def index_receipt(version, published):
    return {"version": version, "state": "ready" if published else "withdrawn"}


def existing_publish(row, version, digest, only_if_new):
    """Return the durable receipt on replay, or None to index a newer version."""
    if not row:
        return None
    current, existing_digest, published = row
    if only_if_new:
        return index_receipt(current, published)
    if version < current or (version == current and existing_digest and digest != existing_digest):
        raise KnowledgeConflict("旧版本或同版本内容冲突")
    if version == current:
        return index_receipt(current, published)
    return None


def prepare_document(community, doc_id, version, title, sections):
    for name in (community, doc_id, title):
        if not isinstance(name, str) or not name.strip() or len(name) > 180:
            raise ValueError("小区、文档 ID 和标题必须是非空短文本")
    validate_version(version)
    if len(title) > 160 or not isinstance(sections, list) or not 1 <= len(sections) <= 100:
        raise ValueError("标题最多 160 字，文档须包含 1 至 100 个段落")
    chunks = []
    for part in sections:
        if not isinstance(part, dict) or part.get("audience", "resident") != "resident":
            raise ValueError("知识库只接收管理员批准向住户公开的段落")
        section, body = part.get("section"), part.get("text")
        if not isinstance(section, str) or not section.strip() or len(section) > 160:
            raise ValueError("段落标题必须是非空短文本")
        if not isinstance(body, str) or not body.strip() or len(body) > 6000:
            raise ValueError("段落正文为空或过长")
        body = " ".join(body.split())
        for start in range(0, len(body), CHUNK_SIZE - CHUNK_OVERLAP):
            chunk = body[start:start + CHUNK_SIZE]
            chunks.append((section, chunk))
            if start + CHUNK_SIZE >= len(body):
                break
    digest = hashlib.sha256(json.dumps([title, chunks], ensure_ascii=False).encode()).hexdigest()
    return chunks, digest


def citation(doc_id, version, title, section, body, query="", lexicon=None):
    # Quote a contiguous excerpt so it can be verified against the active version.
    start = 0
    if query and len(body) > 180:
        words = tokens(query, lexicon)
        offsets = list(range(0, len(body) - 179, 24)) + [len(body) - 180]
        start = max(offsets, key=lambda off: len(tokens(body[off:off + 180], lexicon) & words))
    return {"docId": doc_id, "version": version, "section": section, "title": title,
            "quote": body[start:start + 180]}


def valid_shape(item):
    return (isinstance(item, dict) and type(item.get("version")) is int
            and all(isinstance(item.get(k), str) and item[k]
                    for k in ("docId", "section", "title", "quote"))
            and len(item["quote"]) <= 180)


MIN_QUERY_COVERAGE = 0.30


def rerank(rows, query, lexicon, threshold=0.50):
    """Fuse term and dense candidates, then reward evidence in the actual section.

    Keep the legacy lexical ordering when no encoder is installed. A high vector
    score alone is never permission to answer an unrelated policy question.
    """
    terms = tokens(query, lexicon)
    if not terms or not rows:
        return []
    corpus = [tokens(" ".join(row[2:5]), lexicon) for row in rows]
    weights = {term: 1 + math.log((len(rows)+1)/(1+sum(term in doc for doc in corpus)))
               for term in sorted(terms)}
    total = sum(weights.values())
    topics = lexicon.topic_features(query)
    concepts = lexicon.concept_features(query)
    matches = []
    for row, doc in zip(rows, corpus):
        *source, similarity = row
        passage = " ".join(source[2:])
        if not lexicon.facet_supported(query, passage):
            continue
        shared = terms & doc
        lexical = sum(weights[t] for t in sorted(shared)) / total
        coverage = len(shared) / len(terms)
        complete = len(concepts) >= 2 and lexicon.concept_coverage(concepts, passage) == 1
        score = 0.55 + 0.45 * lexical if complete else lexical
        heading = 0
        if topics:
            heading = lexicon.topic_match(topics, source[3], source[4])
            if heading is None:
                continue
            score = 0.59 + 0.23 * heading + 0.18 * score
        if similarity is not None:
            dense = similarity >= threshold and (topics or complete or coverage >= MIN_QUERY_COVERAGE)
            # Exact lexical evidence can rescue a low-similarity result, but not
            # a whole-document title whose unrelated sections lack the terms.
            local = tokens(source[3] + " " + source[4], lexicon)
            if not dense and not (lexical >= 0.8 and len(local & terms)/len(terms) >= 0.8):
                continue
            section = len(tokens(source[3], lexicon) & terms) / len(terms)
            score = (0.55 * max(0, similarity) + 0.23 * score + 0.12 * heading
                     + 0.06 * section + 0.04 * len(local & terms) / len(terms))
        elif score < LEXICAL_THRESHOLD:
            continue
        matches.append({"citation": citation(*source, query, lexicon), "score": round(score, 4),
                        "lexical": round(lexical, 4), "vector": None if similarity is None else round(similarity, 4)})
    matches.sort(key=lambda hit: -hit["score"])
    return matches[:MAX_RESULTS]


class KnowledgeStore:
    """Local SQL retrieval for development and small published collections."""

    def __init__(self, db_path, lexicon=None, *, embedder=None):
        self.embedder = embedder
        self.lexicon = lexicon
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(db_path), check_same_thread=False, timeout=10)
        self._db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS agent_rule (
                community TEXT NOT NULL, doc_id TEXT NOT NULL, version INTEGER NOT NULL,
                title TEXT NOT NULL, digest TEXT NOT NULL, published INTEGER NOT NULL,
                PRIMARY KEY (community, doc_id));
            CREATE TABLE IF NOT EXISTS agent_passage (
                community TEXT NOT NULL, doc_id TEXT NOT NULL, seq INTEGER NOT NULL,
                section TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY (community, doc_id, seq),
                FOREIGN KEY (community, doc_id) REFERENCES agent_rule(community, doc_id));
            CREATE TABLE IF NOT EXISTS agent_vector (
                community TEXT NOT NULL, doc_id TEXT NOT NULL, seq INTEGER NOT NULL,
                encoder TEXT NOT NULL, embedding BLOB NOT NULL, PRIMARY KEY (community,doc_id,seq),
                FOREIGN KEY (community,doc_id,seq) REFERENCES agent_passage ON DELETE CASCADE);
        """)

    def version(self, community, doc_id):
        with self._lock:
            row = self._db.execute("SELECT version,published FROM agent_rule WHERE community=? AND doc_id=?",
                                   (community, doc_id)).fetchone()
            return row or (0, False)

    def _embed(self, community, rows):
        if not rows or self.embedder is None:
            return
        values = self.embedder.documents([f"{title} {section} {body}" for _, _, title, section, body in rows])
        packed = []
        for (doc, seq, *_), vector in zip(rows, values, strict=True):
            if not vector or not all(map(math.isfinite, vector)):
                raise ValueError("无效的文本向量")
            packed.append((community, doc, seq, self.embedder.identifier, array("f", vector).tobytes()))
        self._db.executemany("INSERT OR REPLACE INTO agent_vector VALUES (?,?,?,?,?)", packed)

    def backfill_published(self):
        with self._lock:
            communities = self._db.execute("SELECT DISTINCT community FROM agent_rule WHERE published=1").fetchall()
        for (community,) in communities:
            self.backfill(community)

    def backfill(self, community):
        if self.embedder:
            with self._lock, self._db:
                self._db.execute("BEGIN IMMEDIATE")
                rows = self._db.execute("""
                    SELECT p.doc_id,p.seq,r.title,p.section,p.body FROM agent_passage p
                    JOIN agent_rule r USING(community,doc_id)
                    LEFT JOIN agent_vector v USING(community,doc_id,seq)
                    WHERE p.community=? AND r.published=1 AND (v.encoder IS NULL OR v.encoder<>?)""",
                    (community, self.embedder.identifier)).fetchall()
                self._embed(community, rows)

    def close(self):
        with self._lock:
            self._db.close()

    def publish(self, community, doc_id, version, title, sections, *, only_if_new=False):
        chunks, digest = prepare_document(community, doc_id, version, title, sections)
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT version,digest,published FROM agent_rule WHERE community=? AND doc_id=?",
                (community, doc_id)).fetchone()
            receipt = existing_publish(row, version, digest, only_if_new)
            if receipt:
                return receipt
            self._db.execute("""
                INSERT INTO agent_rule VALUES (?,?,?,?,?,1)
                ON CONFLICT(community,doc_id) DO UPDATE SET version=excluded.version,
                    title=excluded.title,digest=excluded.digest,published=1""",
                (community, doc_id, version, title, digest))
            self._db.execute("DELETE FROM agent_passage WHERE community=? AND doc_id=?", (community, doc_id))
            self._db.executemany("INSERT INTO agent_passage VALUES (?,?,?,?,?)",
                                 [(community, doc_id, index, s, b) for index, (s, b) in enumerate(chunks)])
            self._embed(community, [(doc_id, i, title, s, b) for i, (s, b) in enumerate(chunks)])
            return index_receipt(version, True)

    def withdraw(self, community, doc_id, version):
        validate_version(version)
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            cursor = self._db.execute("""
                INSERT INTO agent_rule VALUES (?,?,?,'','',0)
                ON CONFLICT(community,doc_id) DO UPDATE SET
                    digest=CASE WHEN excluded.version=agent_rule.version THEN agent_rule.digest ELSE '' END,
                    version=excluded.version,published=0
                WHERE agent_rule.version <= excluded.version""", (community, doc_id, version))
            if cursor.rowcount != 1:
                raise KnowledgeConflict("旧版本撤回请求不能覆盖更新版本")
            self._db.execute("DELETE FROM agent_passage WHERE community=? AND doc_id=?", (community, doc_id))
            return index_receipt(version, False)

    def list_rules(self, community, *, offset=0, limit=MAX_RESULTS):
        """Return a few distinct published documents, each with its opening passage."""
        with self._lock:
            rows = self._db.execute("""
                SELECT r.doc_id, r.version, r.title, p.section, p.body
                FROM agent_rule r JOIN agent_passage p USING (community, doc_id)
                WHERE r.community=? AND r.published=1 AND p.seq=0
                ORDER BY r.title, r.doc_id LIMIT ? OFFSET ?""", (community, limit, offset)).fetchall()
        return [citation(*row) for row in rows]

    def search(self, community, query):
        return [hit["citation"] for hit in self.ranked(community, query)]

    def ranked(self, community, query):
        if not public_rule_query(query):
            return []
        lexicon = self.lexicon or default_lexicon()
        with self._lock:
            rows = self._db.execute("""
                SELECT r.doc_id,r.version,r.title,p.section,p.body,v.embedding FROM agent_rule r
                JOIN agent_passage p USING(community,doc_id)
                LEFT JOIN agent_vector v ON v.community=p.community AND v.doc_id=p.doc_id
                    AND v.seq=p.seq AND v.encoder=?
                WHERE r.community=? AND r.published=1 ORDER BY r.doc_id,p.seq""",
                (getattr(self.embedder, "identifier", None), community)).fetchall()
        vector = (self.embedder.query(lexicon.normalize(query))
                  if self.embedder and any(row[5] for row in rows) else None)
        candidates = []
        for *row, blob in rows:
            similarity = None
            if blob and vector is not None:
                # Both document and query vectors are unit-normalized by BGE.
                similarity = math.fsum(a*b for a, b in zip(vector, array("f", blob), strict=True))
            candidates.append((*row, similarity))
        return rerank(candidates, query, lexicon)

    def valid(self, community, citations):
        if not citations or len(citations) > MAX_RESULTS or not all(map(valid_shape, citations)):
            return False
        with self._lock, self._db:
            self._db.execute("BEGIN")
            for c in citations:
                row = self._db.execute("""
                    SELECT 1 FROM agent_rule r JOIN agent_passage p USING(community,doc_id)
                    WHERE r.community=? AND r.doc_id=? AND r.version=? AND r.published=1
                      AND r.title=? AND p.section=? AND instr(p.body,?)>0 LIMIT 1""",
                    (community, c["docId"], c["version"], c["title"], c["section"], c["quote"])).fetchone()
                if not row:
                    return False
        return True


def seed_demo(store, community):
    """Install the resident profile corpus for an isolated demo or evaluation."""
    from agent_profile import load_profile
    load_profile("meal_ordering").install_knowledge(store, community)
