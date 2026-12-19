package com.neighborhood.board.admin;

import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Array;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Types;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

@Repository
public class AdminRepository {

    static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    private final NamedParameterJdbcTemplate jdbc;

    public AdminRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<SessionAccount> authenticate(byte[] tokenHash, OffsetDateTime now) {
        var params = new MapSqlParameterSource()
                .addValue("hash", tokenHash, Types.BINARY)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE);
        return one(jdbc.query("""
                SELECT a.id, a.community_id, a.member_id, a.role, a.auth_version
                  FROM board.admin_session s
                  JOIN board.admin_account a
                    ON a.community_id = s.community_id AND a.id = s.account_id
                  JOIN board.member m
                    ON m.community_id = a.community_id AND m.id = a.member_id
                 WHERE s.token_hash = :hash
                   AND s.revoked_at IS NULL
                   AND s.expires_at > :now
                   AND s.auth_version = a.auth_version
                   AND a.enabled
                   AND m.status = 'approved'
                """, params, (rs, row) -> new SessionAccount(
                rs.getObject("id", UUID.class),
                rs.getObject("community_id", UUID.class),
                rs.getObject("member_id", UUID.class),
                rs.getString("role"),
                rs.getLong("auth_version"))));
    }

    public void insertSession(UUID communityId, UUID accountId, byte[] tokenHash, byte[] csrfHash,
                              long authVersion, OffsetDateTime issuedAt, OffsetDateTime expiresAt) {
        jdbc.update("""
                INSERT INTO board.admin_session (
                    community_id, account_id, token_hash, csrf_hash, auth_version, issued_at, expires_at)
                VALUES (:communityId, :accountId, :tokenHash, :csrfHash, :authVersion, :issuedAt, :expiresAt)
                """, community(communityId)
                .addValue("accountId", accountId, Types.OTHER)
                .addValue("tokenHash", tokenHash, Types.BINARY)
                .addValue("csrfHash", csrfHash, Types.BINARY)
                .addValue("authVersion", authVersion)
                .addValue("issuedAt", issuedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expiresAt", expiresAt, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void revokeToken(byte[] tokenHash, OffsetDateTime now) {
        jdbc.update("""
                UPDATE board.admin_session SET revoked_at = :now
                 WHERE token_hash = :hash AND revoked_at IS NULL
                """, new MapSqlParameterSource()
                .addValue("hash", tokenHash, Types.BINARY)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void revokeAccountSessions(UUID accountId, OffsetDateTime now) {
        jdbc.update("""
                UPDATE board.admin_session SET revoked_at = :now
                 WHERE account_id = :accountId AND revoked_at IS NULL
                """, new MapSqlParameterSource()
                .addValue("accountId", accountId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public List<LoginRow> findLogins(String loginName) {
        return jdbc.query("""
                SELECT a.id, a.community_id, a.member_id, a.login_name, a.password_hash, a.role, a.enabled,
                       a.auth_version, m.status AS member_status
                  FROM board.admin_account a
                  JOIN board.member m ON m.community_id = a.community_id AND m.id = a.member_id
                 WHERE a.login_name = :loginName
                """, new MapSqlParameterSource("loginName", loginName), (rs, row) -> new LoginRow(
                rs.getObject("id", UUID.class),
                rs.getObject("community_id", UUID.class),
                rs.getObject("member_id", UUID.class),
                rs.getString("login_name"),
                rs.getString("password_hash"),
                rs.getString("role"),
                rs.getBoolean("enabled"),
                rs.getLong("auth_version"),
                rs.getString("member_status")));
    }

    public List<AccountRow> listAccounts(UUID communityId, String role, Boolean enabled, String query,
                                         String cursorName, UUID cursorId, int limit) {
        var sql = new StringBuilder("""
                SELECT id, login_name, role, enabled, auth_version
                  FROM board.admin_account
                 WHERE community_id = :communityId
                """);
        var params = community(communityId).addValue("limit", limit);
        if (role != null) {
            sql.append(" AND role = :role");
            params.addValue("role", role);
        }
        if (enabled != null) {
            sql.append(" AND enabled = :enabled");
            params.addValue("enabled", enabled);
        }
        if (query != null) {
            sql.append(" AND login_name ILIKE :query ESCAPE '\\'");
            params.addValue("query", like(query));
        }
        if (cursorName != null) {
            sql.append(" AND (login_name, id) > (:cursorName, :cursorId)");
            params.addValue("cursorName", cursorName).addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY login_name, id LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> account(rs));
    }

    public void lockCommunity(UUID communityId) {
        jdbc.query("""
                SELECT id FROM board.community WHERE id = :communityId FOR UPDATE
                """, community(communityId), (rs, row) -> rs.getObject("id", UUID.class));
    }

    public Optional<AccountRow> lockAccount(UUID communityId, UUID accountId) {
        return one(jdbc.query("""
                SELECT id, login_name, role, enabled, auth_version
                  FROM board.admin_account
                 WHERE community_id = :communityId AND id = :accountId
                 FOR UPDATE
                """, community(communityId).addValue("accountId", accountId, Types.OTHER), (rs, row) -> account(rs)));
    }

    public int countOtherEnabledSupers(UUID communityId, UUID accountId) {
        Long count = jdbc.queryForObject("""
                SELECT count(*) FROM board.admin_account
                 WHERE community_id = :communityId AND role = 'super' AND enabled AND id <> :accountId
                """, community(communityId).addValue("accountId", accountId, Types.OTHER), Long.class);
        return count == null ? 0 : count.intValue();
    }

    public int updateAccount(UUID communityId, UUID accountId, String role, boolean enabled, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.admin_account
                   SET role = :role, enabled = :enabled, auth_version = auth_version + 1
                 WHERE community_id = :communityId AND id = :accountId AND auth_version = :expected
                """, community(communityId)
                .addValue("accountId", accountId, Types.OTHER)
                .addValue("role", role)
                .addValue("enabled", enabled)
                .addValue("expected", expectedVersion));
    }

    public List<MemberView> listMembers(UUID communityId, String status, String query,
                                        OffsetDateTime cursorAt, UUID cursorId, int limit) {
        var sql = new StringBuilder("""
                SELECT id, nickname, building, status, source, created_at, version
                  FROM board.member
                 WHERE community_id = :communityId
                """);
        var params = timePage(communityId, query, cursorAt, cursorId, limit, "nickname");
        if (status != null) {
            sql.append(" AND status = :status");
            params.addValue("status", status);
        }
        appendSearch(sql, params, query, "nickname");
        appendTimeCursor(sql, params, cursorAt, cursorId);
        sql.append(" ORDER BY created_at DESC, id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> member(rs));
    }

    public Optional<MemberView> lockMember(UUID communityId, UUID memberId) {
        return one(jdbc.query("""
                SELECT id, nickname, building, status, source, created_at, version
                  FROM board.member
                 WHERE community_id = :communityId AND id = :memberId
                 FOR UPDATE
                """, community(communityId).addValue("memberId", memberId, Types.OTHER), (rs, row) -> member(rs)));
    }

    public int updateMember(UUID communityId, UUID memberId, String status, String reason,
                            OffsetDateTime reviewedAt, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.member
                   SET status = :status, review_reason = :reason, reviewed_at = :reviewedAt, version = version + 1
                 WHERE community_id = :communityId AND id = :memberId AND version = :expected
                """, community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("status", status)
                .addValue("reason", reason)
                .addValue("reviewedAt", reviewedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion));
    }

    public void revokeMemberSessions(UUID communityId, UUID memberId, OffsetDateTime now) {
        jdbc.update("""
                UPDATE board.member_session SET revoked_at = :now
                 WHERE community_id = :communityId AND member_id = :memberId AND revoked_at IS NULL
                """, community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public List<PostView> listPosts(UUID communityId, String category, String state, String query,
                                    OffsetDateTime cursorAt, UUID cursorId, int limit) {
        var sql = new StringBuilder(postSelect()).append(" WHERE p.community_id = :communityId");
        var params = timePage(communityId, query, cursorAt, cursorId, limit, "p.title");
        if (category != null) {
            sql.append(" AND p.category = :category");
            params.addValue("category", category);
        }
        if (state != null) {
            sql.append(" AND p.state = :state");
            params.addValue("state", state);
        }
        appendSearch(sql, params, query, "p.title");
        appendTimeCursor(sql, params, cursorAt, cursorId, "p.created_at", "p.id");
        sql.append(" ORDER BY p.created_at DESC, p.id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> post(rs));
    }

    public Optional<PostView> lockPost(UUID communityId, UUID postId) {
        return one(jdbc.query(postSelect() + """
                 WHERE p.community_id = :communityId AND p.id = :postId
                 FOR UPDATE OF p
                """, community(communityId).addValue("postId", postId, Types.OTHER), (rs, row) -> post(rs)));
    }

    public List<UUID> photos(UUID postId) {
        return jdbc.query("""
                SELECT id FROM board.post_photo WHERE post_id = :postId ORDER BY sort_index, id
                """, new MapSqlParameterSource().addValue("postId", postId, Types.OTHER),
                (rs, row) -> rs.getObject("id", UUID.class));
    }

    public Optional<OfferView> offerOfPost(UUID communityId, UUID postId) {
        return one(jdbc.query("""
                SELECT o.id, p.title, o.unit_price_fen, o.remaining_qty, o.service_date, o.slots,
                       o.cutoff_at, o.terms_version, o.pickup_note
                  FROM board.meal_offer o
                  JOIN board.post p ON p.community_id = o.community_id AND p.id = o.post_id
                 WHERE o.community_id = :communityId AND o.post_id = :postId
                """, community(communityId).addValue("postId", postId, Types.OTHER), (rs, row) -> new OfferView(
                rs.getObject("id", UUID.class),
                rs.getString("title"),
                rs.getInt("unit_price_fen"),
                rs.getInt("remaining_qty"),
                rs.getObject("service_date", LocalDate.class),
                slots(rs),
                shanghai(rs.getObject("cutoff_at", OffsetDateTime.class)),
                rs.getLong("terms_version"),
                rs.getString("pickup_note"))));
    }

    public void lockOfferByPost(UUID communityId, UUID postId) {
        jdbc.query("""
                SELECT id FROM board.meal_offer
                 WHERE community_id = :communityId AND post_id = :postId
                 FOR UPDATE
                """, community(communityId).addValue("postId", postId, Types.OTHER),
                (rs, row) -> rs.getObject("id", UUID.class));
    }

    public int pinPost(UUID communityId, UUID postId, OffsetDateTime pinnedAt, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.post
                   SET pinned_at = :pinnedAt, version = version + 1
                 WHERE community_id = :communityId AND id = :postId AND version = :expected
                """, community(communityId)
                .addValue("postId", postId, Types.OTHER)
                .addValue("pinnedAt", pinnedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion));
    }

    public int hidePost(UUID communityId, UUID postId, String reason, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.post
                   SET state = 'hidden', hide_reason = :reason, pinned_at = NULL, version = version + 1
                 WHERE community_id = :communityId AND id = :postId AND version = :expected AND state <> 'hidden'
                """, community(communityId)
                .addValue("postId", postId, Types.OTHER)
                .addValue("reason", reason)
                .addValue("expected", expectedVersion));
    }

    public void disableOffer(UUID communityId, UUID postId) {
        jdbc.update("""
                UPDATE board.meal_offer SET enabled = false
                 WHERE community_id = :communityId AND post_id = :postId
                """, community(communityId).addValue("postId", postId, Types.OTHER));
    }

    public List<CommentView> listComments(UUID communityId, UUID postId, Boolean hidden, String query,
                                          OffsetDateTime cursorAt, UUID cursorId, int limit) {
        var sql = new StringBuilder(commentSelect()).append(" WHERE c.community_id = :communityId");
        var params = timePage(communityId, query, cursorAt, cursorId, limit, "c.body");
        if (postId != null) {
            sql.append(" AND c.post_id = :postId");
            params.addValue("postId", postId, Types.OTHER);
        }
        if (hidden != null) {
            sql.append(hidden ? " AND c.hidden_at IS NOT NULL" : " AND c.hidden_at IS NULL");
        }
        appendSearch(sql, params, query, "c.body");
        appendTimeCursor(sql, params, cursorAt, cursorId, "c.created_at", "c.id");
        sql.append(" ORDER BY c.created_at DESC, c.id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> comment(rs));
    }

    public Optional<CommentView> lockComment(UUID communityId, UUID commentId) {
        return one(jdbc.query(commentSelect() + """
                 WHERE c.community_id = :communityId AND c.id = :commentId
                 FOR UPDATE OF c
                """, community(communityId).addValue("commentId", commentId, Types.OTHER), (rs, row) -> comment(rs)));
    }

    public int hideComment(UUID communityId, UUID commentId, String reason, OffsetDateTime now, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.comment
                   SET hidden_at = :now, hide_reason = :reason, version = version + 1
                 WHERE community_id = :communityId AND id = :commentId AND version = :expected AND hidden_at IS NULL
                """, community(communityId)
                .addValue("commentId", commentId, Types.OTHER)
                .addValue("reason", reason)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion));
    }

    public Optional<String> lockEnabledReason(UUID communityId, String code) {
        return one(jdbc.query("""
                SELECT label FROM board.dict_item
                 WHERE community_id = :communityId AND type = 'reason' AND code = :code AND enabled
                 FOR SHARE
                """, community(communityId).addValue("code", code), (rs, row) -> rs.getString("label")));
    }

    public List<FlagRow> listFlags(UUID communityId, String cursorCode, int limit) {
        var sql = new StringBuilder("""
                SELECT code, enabled, version FROM board.feature_flag
                 WHERE community_id = :communityId
                """);
        var params = community(communityId).addValue("limit", limit);
        if (cursorCode != null) {
            sql.append(" AND code > :cursorCode");
            params.addValue("cursorCode", cursorCode);
        }
        sql.append(" ORDER BY code LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> new FlagRow(
                rs.getString("code"), rs.getBoolean("enabled"), rs.getLong("version")));
    }

    public Optional<FlagRow> lockFlag(UUID communityId, String code) {
        return one(jdbc.query("""
                SELECT code, enabled, version FROM board.feature_flag
                 WHERE community_id = :communityId AND code = :code
                 FOR UPDATE
                """, community(communityId).addValue("code", code), (rs, row) -> new FlagRow(
                rs.getString("code"), rs.getBoolean("enabled"), rs.getLong("version"))));
    }

    public int updateFlag(UUID communityId, String code, boolean enabled, UUID actorId,
                          OffsetDateTime now, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.feature_flag
                   SET enabled = :enabled, version = version + 1, updated_by = :actorId, updated_at = :now
                 WHERE community_id = :communityId AND code = :code AND version = :expected
                """, community(communityId)
                .addValue("code", code)
                .addValue("enabled", enabled)
                .addValue("actorId", actorId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion));
    }

    public List<DictRow> listDict(UUID communityId, String type, Boolean enabled, String query,
                                  String cursorSort, UUID cursorId, int limit) {
        var sql = new StringBuilder("""
                SELECT id, code, label, sort_order, enabled, version
                  FROM board.dict_item
                 WHERE community_id = :communityId AND type = :type
                """);
        var params = community(communityId).addValue("type", type).addValue("limit", limit);
        if (enabled != null) {
            sql.append(" AND enabled = :enabled");
            params.addValue("enabled", enabled);
        }
        if (query != null) {
            sql.append(" AND (code ILIKE :query ESCAPE '\\' OR label ILIKE :query ESCAPE '\\')");
            params.addValue("query", like(query));
        }
        if (cursorSort != null) {
            sql.append(" AND (lpad(sort_order::text, 10, '0') || '|' || code, id) > (:cursorSort, :cursorId)");
            params.addValue("cursorSort", cursorSort).addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY sort_order, code, id LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> dict(rs));
    }

    public Optional<DictRow> lockDict(UUID communityId, String type, UUID id) {
        return one(jdbc.query("""
                SELECT id, code, label, sort_order, enabled, version
                  FROM board.dict_item
                 WHERE community_id = :communityId AND type = :type AND id = :id
                 FOR UPDATE
                """, community(communityId).addValue("type", type).addValue("id", id, Types.OTHER),
                (rs, row) -> dict(rs)));
    }

    public void insertDict(UUID id, UUID communityId, String type, String code, String label, int sortOrder,
                           boolean enabled, UUID actorId, OffsetDateTime now) {
        jdbc.update("""
                INSERT INTO board.dict_item (
                    id, community_id, type, code, label, sort_order, enabled, version, updated_by, updated_at)
                VALUES (:id, :communityId, :type, :code, :label, :sortOrder, :enabled, 1, :actorId, :now)
                """, community(communityId)
                .addValue("id", id, Types.OTHER)
                .addValue("type", type)
                .addValue("code", code)
                .addValue("label", label)
                .addValue("sortOrder", sortOrder)
                .addValue("enabled", enabled)
                .addValue("actorId", actorId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public int updateDict(UUID communityId, UUID id, String label, int sortOrder, boolean enabled,
                          UUID actorId, OffsetDateTime now, long expectedVersion) {
        return jdbc.update("""
                UPDATE board.dict_item
                   SET label = :label, sort_order = :sortOrder, enabled = :enabled,
                       version = version + 1, updated_by = :actorId, updated_at = :now
                 WHERE community_id = :communityId AND id = :id AND version = :expected
                """, community(communityId)
                .addValue("id", id, Types.OTHER)
                .addValue("label", label)
                .addValue("sortOrder", sortOrder)
                .addValue("enabled", enabled)
                .addValue("actorId", actorId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion));
    }

    public void insertDoc(UUID id, UUID communityId, OffsetDateTime now) {
        jdbc.update("""
                INSERT INTO board.knowledge_doc (id, community_id, audience, version, created_at)
                VALUES (:id, :communityId, 'resident', 1, :now)
                """, community(communityId).addValue("id", id, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void insertVersion(UUID communityId, UUID docId, int version, String title, String body,
                              String indexState, OffsetDateTime now) {
        jdbc.update("""
                INSERT INTO board.knowledge_version (
                    community_id, doc_id, version, title, body, index_state, updated_at)
                VALUES (:communityId, :docId, :version, :title, :body, :indexState, :now)
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("version", version)
                .addValue("title", title)
                .addValue("body", body)
                .addValue("indexState", indexState)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void updateVersion(UUID communityId, UUID docId, int version, String title, String body,
                              String indexState, OffsetDateTime now) {
        jdbc.update("""
                UPDATE board.knowledge_version
                   SET title = :title, body = :body, index_state = :indexState, updated_at = :now
                 WHERE community_id = :communityId AND doc_id = :docId AND version = :version
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("version", version)
                .addValue("title", title)
                .addValue("body", body)
                .addValue("indexState", indexState)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void replaceChunks(UUID communityId, UUID docId, int version, List<SectionRow> sections) {
        jdbc.update("""
                DELETE FROM board.knowledge_chunk
                 WHERE community_id = :communityId AND doc_id = :docId AND version = :version
                """, community(communityId).addValue("docId", docId, Types.OTHER).addValue("version", version));
        int ordinal = 0;
        for (SectionRow section : sections) {
            jdbc.update("""
                    INSERT INTO board.knowledge_chunk (
                        community_id, doc_id, version, ordinal, section, anchor, content)
                    VALUES (:communityId, :docId, :version, :ordinal, :section, :anchor, :content)
                    """, community(communityId)
                    .addValue("docId", docId, Types.OTHER)
                    .addValue("version", version)
                    .addValue("ordinal", ordinal)
                    .addValue("section", section.section())
                    .addValue("anchor", section.anchor())
                    .addValue("content", section.text()));
            ordinal++;
        }
    }

    public Optional<String> matchingKnowledgeTitle(UUID communityId, String body) {
        return one(jdbc.query("""
                SELECT v.title
                  FROM board.knowledge_version v JOIN board.knowledge_doc d
                    ON d.community_id = v.community_id AND d.id = v.doc_id
                 WHERE v.community_id = :communityId AND v.body = :body
                   AND (d.withdrawn_at IS NULL OR v.index_state IN ('draft', 'failed'))
                   AND (v.version = d.published_version OR v.version = (
                       SELECT max(x.version) FROM board.knowledge_version x
                        WHERE x.community_id = v.community_id AND x.doc_id = v.doc_id))
                 ORDER BY v.updated_at DESC LIMIT 1
                """, community(communityId).addValue("body", body), (rs, row) -> rs.getString("title")));
    }

    public Optional<DocRow> lockDoc(UUID communityId, UUID docId) {
        return one(jdbc.query("""
                SELECT id, version, published_version, withdrawn_at, created_at
                  FROM board.knowledge_doc
                 WHERE community_id = :communityId AND id = :docId
                 FOR UPDATE
                """, community(communityId).addValue("docId", docId, Types.OTHER), (rs, row) -> new DocRow(
                rs.getObject("id", UUID.class),
                rs.getLong("version"),
                (Integer) rs.getObject("published_version"),
                rs.getObject("withdrawn_at") == null ? null : shanghai(rs.getObject("withdrawn_at", OffsetDateTime.class)),
                shanghai(rs.getObject("created_at", OffsetDateTime.class)))));
    }

    public Optional<VersionRow> latestVersion(UUID communityId, UUID docId) {
        return one(jdbc.query("""
                SELECT version, title, index_state, updated_at
                  FROM board.knowledge_version
                 WHERE community_id = :communityId AND doc_id = :docId
                 ORDER BY version DESC
                 LIMIT 1
                """, community(communityId).addValue("docId", docId, Types.OTHER), (rs, row) -> new VersionRow(
                rs.getInt("version"),
                rs.getString("title"),
                rs.getString("index_state"),
                shanghai(rs.getObject("updated_at", OffsetDateTime.class)))));
    }

    public List<SectionRow> chunks(UUID communityId, UUID docId, int version) {
        return jdbc.query("""
                SELECT section, content FROM board.knowledge_chunk
                 WHERE community_id = :communityId AND doc_id = :docId AND version = :version
                 ORDER BY ordinal
                """, community(communityId).addValue("docId", docId, Types.OTHER).addValue("version", version),
                (rs, row) -> new SectionRow(rs.getString("section"), rs.getString("section"), rs.getString("content")));
    }

    public int markIndex(UUID communityId, UUID docId, int version, String indexState, OffsetDateTime now) {
        return jdbc.update("""
                UPDATE board.knowledge_version
                   SET index_state = :indexState, updated_at = :now
                 WHERE community_id = :communityId AND doc_id = :docId AND version = :version
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("version", version)
                .addValue("indexState", indexState)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public int publish(UUID communityId, UUID docId, int contentVersion, long expectedDocVersion) {
        return jdbc.update("""
                UPDATE board.knowledge_doc
                   SET published_version = :contentVersion, withdrawn_at = NULL, version = version + 1
                 WHERE community_id = :communityId AND id = :docId AND version = :expected
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("contentVersion", contentVersion)
                .addValue("expected", expectedDocVersion));
    }

    public int withdraw(UUID communityId, UUID docId, OffsetDateTime now, long expectedDocVersion) {
        return jdbc.update("""
                UPDATE board.knowledge_doc
                   SET published_version = NULL, withdrawn_at = :now, version = version + 1
                 WHERE community_id = :communityId AND id = :docId AND version = :expected
                   AND published_version IS NOT NULL
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedDocVersion));
    }

    public int bumpDoc(UUID communityId, UUID docId, long expectedDocVersion) {
        return jdbc.update("""
                UPDATE board.knowledge_doc SET version = version + 1
                 WHERE community_id = :communityId AND id = :docId AND version = :expected
                """, community(communityId)
                .addValue("docId", docId, Types.OTHER)
                .addValue("expected", expectedDocVersion));
    }

    public List<UUID> listDocs(UUID communityId, String status, String query, OffsetDateTime cursorAt, UUID cursorId,
                               int limit) {
        var sql = new StringBuilder("""
                SELECT d.id FROM board.knowledge_doc d WHERE d.community_id = :communityId
                """);
        var params = community(communityId).addValue("limit", limit);
        if ("published".equals(status)) {
            sql.append(" AND d.published_version IS NOT NULL");
        } else if ("withdrawn".equals(status)) {
            sql.append(" AND d.withdrawn_at IS NOT NULL");
        } else if ("draft".equals(status)) {
            sql.append(" AND d.published_version IS NULL AND d.withdrawn_at IS NULL");
        }
        if (query != null) {
            sql.append("""
                     AND EXISTS (
                        SELECT 1 FROM board.knowledge_version v
                         WHERE v.community_id = d.community_id AND v.doc_id = d.id
                           AND v.version = (
                               SELECT max(v2.version) FROM board.knowledge_version v2
                                WHERE v2.community_id = d.community_id AND v2.doc_id = d.id)
                           AND v.title ILIKE :query ESCAPE '\\')
                    """);
            params.addValue("query", like(query));
        }
        if (cursorAt != null) {
            sql.append(" AND (d.created_at, d.id) < (:cursorAt, :cursorId)");
            params.addValue("cursorAt", cursorAt, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY d.created_at DESC, d.id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> rs.getObject("id", UUID.class));
    }

    public Optional<OffsetDateTime> docCreatedAt(UUID communityId, UUID docId) {
        return one(jdbc.query("""
                SELECT created_at FROM board.knowledge_doc
                 WHERE community_id = :communityId AND id = :docId
                """, community(communityId).addValue("docId", docId, Types.OTHER),
                (rs, row) -> shanghai(rs.getObject("created_at", OffsetDateTime.class))));
    }

    public void insertAudit(UUID communityId, UUID actorId, String action, String objectType, String objectId,
                            String requestKey, String traceId, String beforeJson, String afterJson,
                            String reason, OffsetDateTime at) {
        jdbc.update("""
                INSERT INTO board.admin_audit (
                    community_id, actor_id, action, object_type, object_id, request_key, trace_id,
                    before_summary, after_summary, reason, created_at)
                VALUES (
                    :communityId, :actorId, :action, :objectType, :objectId, :requestKey, :traceId,
                    CAST(:beforeJson AS jsonb), CAST(:afterJson AS jsonb), :reason, :at)
                """, community(communityId)
                .addValue("actorId", actorId, Types.OTHER)
                .addValue("action", action)
                .addValue("objectType", objectType)
                .addValue("objectId", objectId)
                .addValue("requestKey", requestKey)
                .addValue("traceId", traceId)
                .addValue("beforeJson", beforeJson)
                .addValue("afterJson", afterJson)
                .addValue("reason", reason)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public List<AuditRow> listAudit(UUID communityId, UUID actorId, String objectType, String objectId, String action,
                                    OffsetDateTime from, OffsetDateTime to, OffsetDateTime cursorAt, UUID cursorId,
                                    int limit) {
        var sql = new StringBuilder("""
                SELECT id, actor_id, action, object_type, object_id, before_summary::text AS before_summary,
                       after_summary::text AS after_summary, reason, trace_id, created_at
                  FROM board.admin_audit
                 WHERE community_id = :communityId
                """);
        var params = community(communityId).addValue("limit", limit);
        if (actorId != null) {
            sql.append(" AND actor_id = :actorId");
            params.addValue("actorId", actorId, Types.OTHER);
        }
        if (objectType != null) {
            sql.append(" AND object_type = :objectType");
            params.addValue("objectType", objectType);
        }
        if (objectId != null) {
            sql.append(" AND object_id = :objectId");
            params.addValue("objectId", objectId);
        }
        if (action != null) {
            sql.append(" AND action = :action");
            params.addValue("action", action);
        }
        if (from != null) {
            sql.append(" AND created_at >= :fromTime AND created_at < :toTime");
            params.addValue("fromTime", from, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("toTime", to, Types.TIMESTAMP_WITH_TIMEZONE);
        }
        if (cursorAt != null) {
            sql.append(" AND (created_at, id) < (:cursorAt, :cursorId)");
            params.addValue("cursorAt", cursorAt, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY created_at DESC, id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> new AuditRow(
                rs.getObject("id", UUID.class),
                rs.getObject("actor_id", UUID.class),
                rs.getString("action"),
                rs.getString("object_type"),
                rs.getString("object_id"),
                rs.getString("before_summary"),
                rs.getString("after_summary"),
                rs.getString("reason"),
                rs.getString("trace_id"),
                shanghai(rs.getObject("created_at", OffsetDateTime.class))));
    }

    public boolean postInCommunity(UUID communityId, UUID postId) {
        Long count = jdbc.queryForObject("""
                SELECT count(*) FROM board.post WHERE community_id = :communityId AND id = :postId
                """, community(communityId).addValue("postId", postId, Types.OTHER), Long.class);
        return count != null && count == 1;
    }

    public boolean insertClientEvent(UUID eventId, UUID communityId, String name, OffsetDateTime occurredAt,
                                     OffsetDateTime receivedAt, String actorKey, String traceId) {
        var rows = jdbc.query("""
                INSERT INTO board.business_event (
                    event_id, community_id, name, schema_version, occurred_at, received_at, actor_key, source, trace_id)
                VALUES (:eventId, :communityId, :name, 1, :occurredAt, :receivedAt, :actorKey, 'miniapp', :traceId)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """, community(communityId)
                .addValue("eventId", eventId, Types.OTHER)
                .addValue("name", name)
                .addValue("occurredAt", occurredAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("receivedAt", receivedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("actorKey", actorKey)
                .addValue("traceId", traceId), (rs, row) -> rs.getObject("event_id", UUID.class));
        return !rows.isEmpty();
    }

    public Summary metrics(UUID communityId, OffsetDateTime start, OffsetDateTime until, OffsetDateTime asOf,
                           String source) {
        var params = bounds(communityId, start, until, asOf).addValue("source", source == null ? "" : source)
                .addValue("filterSource", source != null);
        return jdbc.queryForObject("""
                WITH orders AS (
                    SELECT count(*) AS submitted_orders, coalesce(sum(qty), 0) AS portions,
                           count(*) FILTER (WHERE source = 'manual') AS manual_orders,
                           count(*) FILTER (WHERE source = 'agent') AS agent_orders
                      FROM board.meal_order
                     WHERE community_id = :communityId
                       AND submitted_at >= :startTime AND submitted_at < :until AND submitted_at <= :asOf
                       AND (CAST(:filterSource AS boolean) IS NOT TRUE OR source = CAST(:source AS text))
                ), cohort AS (
                    SELECT count(*) AS drafts_created, count(o.id) AS drafts_converted
                      FROM board.order_draft d
                      LEFT JOIN board.meal_order o
                        ON o.draft_id = d.id AND o.community_id = d.community_id AND o.submitted_at <= :asOf
                     WHERE d.community_id = :communityId
                       AND d.created_at >= :startTime AND d.created_at < :until AND d.created_at <= :asOf
                       AND (CAST(:filterSource AS boolean) IS NOT TRUE OR d.source = CAST(:source AS text))
                )
                SELECT orders.submitted_orders, orders.portions, orders.manual_orders, orders.agent_orders,
                       cohort.drafts_created, cohort.drafts_converted
                  FROM orders CROSS JOIN cohort
                """, params, (rs, row) -> new Summary(
                rs.getLong("submitted_orders"),
                rs.getLong("portions"),
                rs.getLong("manual_orders"),
                rs.getLong("agent_orders"),
                rs.getLong("drafts_created"),
                rs.getLong("drafts_converted")));
    }

    public List<DayOrders> dailyOrders(UUID communityId, OffsetDateTime start, OffsetDateTime until,
                                        OffsetDateTime asOf, String source) {
        return jdbc.query("""
                SELECT (submitted_at AT TIME ZONE 'Asia/Shanghai')::date AS day, count(*) AS submitted, sum(qty) AS portions
                  FROM board.meal_order
                 WHERE community_id = :communityId
                   AND submitted_at >= :startTime AND submitted_at < :until AND submitted_at <= :asOf
                   AND (CAST(:filterSource AS boolean) IS NOT TRUE OR source = CAST(:source AS text))
                 GROUP BY 1
                """, bounds(communityId, start, until, asOf)
                .addValue("source", source == null ? "" : source)
                .addValue("filterSource", source != null), (rs, row) -> new DayOrders(
                rs.getObject("day", LocalDate.class), rs.getLong("submitted"), rs.getLong("portions")));
    }

    public record LedgerRow(LocalDate day, String status, AdminModels.OrderTotals totals) {}

    public List<LedgerRow> ledger(UUID communityId, OffsetDateTime start, OffsetDateTime until,
                                  OffsetDateTime asOf, String source) {
        // Keep the original submission day. A transition after the snapshot still counts as pending.
        return jdbc.query("""
                SELECT (submitted_at AT TIME ZONE 'Asia/Shanghai')::date AS day,
                       CASE WHEN cancelled_at <= :asOf THEN 'CANCELLED'
                            WHEN completed_at <= :asOf THEN 'COMPLETED' ELSE 'SUBMITTED' END AS bucket,
                       count(*) AS orders, sum(qty) AS portions, sum(total_fen) AS fen
                  FROM board.meal_order
                 WHERE community_id = :communityId
                   AND submitted_at >= :startTime AND submitted_at < :until AND submitted_at <= :asOf
                   AND (CAST(:source AS text) IS NULL OR source = :source)
                 GROUP BY 1, 2
                """, bounds(communityId, start, until, asOf).addValue("source", source, Types.VARCHAR),
                (rs, i) -> new LedgerRow(rs.getObject("day", LocalDate.class), rs.getString("bucket"),
                        new AdminModels.OrderTotals(rs.getLong("orders"), rs.getLong("portions"), rs.getLong("fen"))));
    }

    public List<DayEvents> dailyEvents(UUID communityId, OffsetDateTime start, OffsetDateTime until, OffsetDateTime asOf) {
        return jdbc.query("""
                SELECT (occurred_at AT TIME ZONE 'Asia/Shanghai')::date AS day,
                       count(*) AS events,
                       count(DISTINCT actor_key) FILTER (WHERE source <> 'admin' AND name IN (
                           'board_view','post_published','comment_created','order_draft_created',
                           'order_submitted','order_cancelled','order_completed')) AS dau,
                       count(*) FILTER (WHERE name = 'faq_answered') AS answered,
                       count(*) FILTER (WHERE name IN ('faq_answered','faq_unanswered')) AS faq_turns
                  FROM board.business_event
                 WHERE community_id = :communityId
                   AND occurred_at >= :startTime AND occurred_at < :until AND occurred_at <= :asOf
                   AND received_at <= :asOf
                 GROUP BY 1
                """, bounds(communityId, start, until, asOf), (rs, row) -> new DayEvents(
                rs.getObject("day", LocalDate.class),
                rs.getLong("events"),
                rs.getLong("dau"),
                rs.getLong("answered"),
                rs.getLong("faq_turns")));
    }

    public List<NameCount> eventCounts(UUID communityId, OffsetDateTime start, OffsetDateTime until, OffsetDateTime asOf) {
        return jdbc.query("""
                SELECT name, count(*) AS count
                  FROM board.business_event
                 WHERE community_id = :communityId
                   AND occurred_at >= :startTime AND occurred_at < :until AND occurred_at <= :asOf
                   AND received_at <= :asOf
                 GROUP BY name
                 ORDER BY name
                """, bounds(communityId, start, until, asOf), (rs, row) -> new NameCount(
                rs.getString("name"), rs.getInt("count")));
    }

    public int pendingMembers(UUID communityId) {
        Long count = jdbc.queryForObject("""
                SELECT count(*) FROM board.member WHERE community_id = :communityId AND status = 'pending'
                """, community(communityId), Long.class);
        return count == null ? 0 : count.intValue();
    }

    public Optional<IdemRow> insertIdempotency(UUID communityId, UUID memberId, String operation, String requestKey,
                                               byte[] requestHash, UUID resultId) {
        return one(jdbc.query("""
                INSERT INTO board.idempotency_record (
                    community_id, buyer_id, operation, request_key, request_hash, result_id)
                VALUES (:communityId, :memberId, :operation, :requestKey, :requestHash, :resultId)
                ON CONFLICT (community_id, buyer_id, operation, request_key) DO NOTHING
                RETURNING request_hash, result_id
                """, community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("operation", operation)
                .addValue("requestKey", requestKey)
                .addValue("requestHash", requestHash, Types.BINARY)
                .addValue("resultId", resultId, Types.OTHER), (rs, row) -> idem(rs)));
    }

    public Optional<IdemRow> lockIdempotency(UUID communityId, UUID memberId, String operation, String requestKey) {
        return one(jdbc.query("""
                SELECT request_hash, result_id
                  FROM board.idempotency_record
                 WHERE community_id = :communityId AND buyer_id = :memberId
                   AND operation = :operation AND request_key = :requestKey
                 FOR UPDATE
                """, community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("operation", operation)
                .addValue("requestKey", requestKey), (rs, row) -> idem(rs)));
    }

    private static MapSqlParameterSource community(UUID communityId) {
        return new MapSqlParameterSource().addValue("communityId", communityId, Types.OTHER);
    }

    private static MapSqlParameterSource bounds(UUID communityId, OffsetDateTime start, OffsetDateTime until,
                                                OffsetDateTime asOf) {
        return community(communityId)
                .addValue("startTime", start, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("until", until, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("asOf", asOf, Types.TIMESTAMP_WITH_TIMEZONE);
    }

    private static MapSqlParameterSource timePage(UUID communityId, String query, OffsetDateTime cursorAt,
                                                  UUID cursorId, int limit, String ignored) {
        return community(communityId).addValue("limit", limit);
    }

    private static void appendSearch(StringBuilder sql, MapSqlParameterSource params, String query, String column) {
        if (query != null) {
            sql.append(" AND ").append(column).append(" ILIKE :query ESCAPE '\\'");
            params.addValue("query", like(query));
        }
    }

    private static void appendTimeCursor(StringBuilder sql, MapSqlParameterSource params,
                                         OffsetDateTime cursorAt, UUID cursorId) {
        appendTimeCursor(sql, params, cursorAt, cursorId, "created_at", "id");
    }

    private static void appendTimeCursor(StringBuilder sql, MapSqlParameterSource params,
                                         OffsetDateTime cursorAt, UUID cursorId, String time, String id) {
        if (cursorAt != null) {
            sql.append(" AND (").append(time).append(", ").append(id).append(") < (:cursorAt, :cursorId)");
            params.addValue("cursorAt", cursorAt, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursorId, Types.OTHER);
        }
    }

    private static String like(String query) {
        return "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%";
    }

    private static String postSelect() {
        return """
                SELECT p.id, p.owner_id, m.nickname, p.title, p.body, p.category, p.subtype, p.state, p.display_price_fen,
                       p.service_date, p.slots, p.cutoff_at, p.pinned_at, p.created_at, p.version
                  FROM board.post p
                  JOIN board.member m ON m.community_id = p.community_id AND m.id = p.owner_id
                """;
    }

    private static String commentSelect() {
        return """
                SELECT c.id, c.post_id, c.body, c.visibility, c.hidden_at, c.created_at, c.version,
                       c.building, c.room, m.nickname
                  FROM board.comment c
                  JOIN board.member m ON m.community_id = c.community_id AND m.id = c.author_id
                """;
    }

    private static AccountRow account(ResultSet rs) throws SQLException {
        return new AccountRow(
                rs.getObject("id", UUID.class),
                rs.getString("login_name"),
                rs.getString("role"),
                rs.getBoolean("enabled"),
                rs.getLong("auth_version"));
    }

    private static MemberView member(ResultSet rs) throws SQLException {
        return new MemberView(
                rs.getObject("id", UUID.class),
                rs.getString("nickname"),
                rs.getString("building"),
                rs.getString("status"),
                rs.getString("source"),
                shanghai(rs.getObject("created_at", OffsetDateTime.class)),
                rs.getLong("version"));
    }

    private static PostView post(ResultSet rs) throws SQLException {
        return new PostView(
                rs.getObject("id", UUID.class),
                rs.getObject("owner_id", UUID.class),
                rs.getString("nickname"),
                rs.getString("title"),
                rs.getString("body"),
                rs.getString("category"),
                rs.getString("state"),
                (Integer) rs.getObject("display_price_fen"),
                rs.getObject("service_date", LocalDate.class),
                slots(rs),
                rs.getObject("cutoff_at") == null ? null : shanghai(rs.getObject("cutoff_at", OffsetDateTime.class)),
                rs.getObject("pinned_at") != null,
                shanghai(rs.getObject("created_at", OffsetDateTime.class)),
                rs.getLong("version"), rs.getString("subtype"));
    }

    private static CommentView comment(ResultSet rs) throws SQLException {
        return new CommentView(
                rs.getObject("id", UUID.class),
                rs.getObject("post_id", UUID.class),
                rs.getString("body"),
                rs.getString("visibility"),
                rs.getObject("hidden_at") != null,
                shanghai(rs.getObject("created_at", OffsetDateTime.class)),
                rs.getLong("version"),
                rs.getString("nickname"),
                rs.getString("building"),
                rs.getString("room"));
    }

    private static DictRow dict(ResultSet rs) throws SQLException {
        return new DictRow(
                rs.getObject("id", UUID.class),
                rs.getString("code"),
                rs.getString("label"),
                rs.getInt("sort_order"),
                rs.getBoolean("enabled"),
                rs.getLong("version"));
    }

    private static List<String> slots(ResultSet rs) throws SQLException {
        Array array = rs.getArray("slots");
        if (array == null || !(array.getArray() instanceof Object[] values)) {
            return List.of();
        }
        return Arrays.stream(values).map(String::valueOf).toList();
    }

    private static IdemRow idem(ResultSet rs) throws SQLException {
        return new IdemRow(rs.getBytes("request_hash"), rs.getObject("result_id", UUID.class));
    }

    private static <T> Optional<T> one(List<T> rows) {
        return rows.stream().findFirst();
    }

    private static OffsetDateTime shanghai(OffsetDateTime value) {
        return value.atZoneSameInstant(SHANGHAI).toOffsetDateTime();
    }

    public record SessionAccount(UUID accountId, UUID communityId, UUID memberId, String role, long authVersion) {
    }

    public record LoginRow(UUID accountId, UUID communityId, UUID memberId, String username, String passwordHash,
                           String role, boolean enabled, long authVersion, String memberStatus) {
    }

    public record AccountRow(UUID accountId, String username, String role, boolean enabled, long version) {
    }

    public record MemberView(UUID memberId, String nickname, String building, String status, String source,
                             OffsetDateTime createdAt, long version) {
    }

    public record PostView(UUID postId, UUID ownerId, String authorLabel, String title, String body, String category,
                           String state, Integer displayPriceFen, LocalDate serviceDate, List<String> slots,
                           OffsetDateTime cutoffAt, boolean pinned, OffsetDateTime createdAt, long version, String subtype) {
    }

    public record OfferView(UUID offerId, String title, int unitPriceFen, int remainingQty, LocalDate serviceDate,
                            List<String> slots, OffsetDateTime cutoffAt, long termsVersion, String pickupNote) {
    }

    public record CommentView(UUID commentId, UUID postId, String body, String visibility, boolean hidden,
                              OffsetDateTime createdAt, long version, String nickname, String building, String room) {
    }

    public record FlagRow(String code, boolean enabled, long version) {
    }

    public record DictRow(UUID id, String code, String label, int sortOrder, boolean enabled, long version) {
    }

    public record SectionRow(String section, String anchor, String text) {
    }

    public record DocRow(UUID id, long version, Integer publishedVersion, OffsetDateTime withdrawnAt,
                         OffsetDateTime createdAt) {
    }

    public record VersionRow(int version, String title, String indexState, OffsetDateTime updatedAt) {
    }

    public record AuditRow(UUID auditId, UUID actorId, String action, String objectType, String objectId,
                           String beforeSummary, String afterSummary, String reason, String traceId,
                           OffsetDateTime occurredAt) {
    }

    public record Summary(long submittedOrders, long portions, long manualOrders, long agentOrders,
                          long draftsCreated, long draftsConverted) {
    }

    public record DayOrders(LocalDate day, long submitted, long portions) {
    }

    public record DayEvents(LocalDate day, long events, long dau, long answered, long faqTurns) {
    }

    public record NameCount(String name, int count) {
    }

    public record IdemRow(byte[] requestHash, UUID resultId) {
    }
}
