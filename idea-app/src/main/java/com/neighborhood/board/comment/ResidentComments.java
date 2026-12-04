package com.neighborhood.board.comment;

import com.neighborhood.board.admin.AdminModels.CommentView;
import com.neighborhood.board.admin.AdminModels.CommentDetail;
import com.neighborhood.board.admin.AdminModels.PrivateAuthor;
import com.neighborhood.board.community.ResidentAccess;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.feature.FeatureGate;
import com.neighborhood.board.order.OrderCursor;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.slf4j.MDC;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.security.MessageDigest;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

@Service
@Transactional
public class ResidentComments {
    public record Input(@NotBlank @Size(max = 400) String body,
                        @NotBlank @Pattern(regexp = "public|anonymous") String visibility,
                        @Size(min = 1, max = 40) String building,
                        @Size(min = 1, max = 40) String room) {}

    private record Post(UUID owner, String state) {}
    private static final String CREATE = "comment-create";
    private static final String SELECT_VISIBLE = """
            SELECT c.id,c.post_id,c.body,c.visibility,c.created_at,c.version,
                   CASE c.visibility WHEN 'anonymous' THEN '匿名住户'
                        WHEN 'legacy_private' THEN '住户' ELSE m.nickname END AS author_label
              FROM board.comment c
              JOIN board.member m ON m.community_id=c.community_id AND m.id=c.author_id
             WHERE c.community_id=:community AND c.post_id=:post AND c.hidden_at IS NULL
               AND (c.visibility <> 'legacy_private' OR c.author_id=:member OR :member=:owner)
            """;

    private final NamedParameterJdbcTemplate jdbc;
    private final OrderRepository records;
    private final FeatureGate gate;
    private final TokenHasher hasher;
    private final JsonMapper json;
    private final Clock clock;

    public ResidentComments(NamedParameterJdbcTemplate jdbc, OrderRepository records, FeatureGate gate,
                            TokenHasher hasher, JsonMapper json, Clock clock) {
        this.jdbc = jdbc;
        this.records = records;
        this.gate = gate;
        this.hasher = hasher;
        this.json = json;
        this.clock = clock;
    }

    public ItemPage<CommentView> list(MemberPrincipal actor, UUID postId, String cursor, int limit) {
        if (limit < 1 || limit > 100) throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        var params = scope(actor, postId);
        Post post = visiblePost(params);
        params.addValue("owner", post.owner()).addValue("limit", limit + 1);
        String filter = postId + "/" + actor.memberId();
        String query = SELECT_VISIBLE;
        if (cursor != null) {
            OrderCursor position = OrderCursor.decode(cursor, actor.communityId(), "comments", null, filter);
            query += " AND (c.created_at, c.id) < (:cursorTime, :cursorId)";
            params.addValue("cursorTime", position.submittedAt()).addValue("cursorId", position.orderId());
        }
        List<CommentView> rows = jdbc.query(query + " ORDER BY c.created_at DESC, c.id DESC LIMIT :limit", params,
                ResidentComments::comment);
        if (rows.size() <= limit) return new ItemPage<>(rows, null);
        CommentView last = rows.get(limit - 1);
        String next = OrderCursor.encode(last.createdAt(), last.commentId(), actor.communityId(), "comments", null, filter);
        return new ItemPage<>(rows.subList(0, limit), next);
    }

    public CommentDetail detail(MemberPrincipal actor, UUID id) {
        var params = ResidentAccess.approved(jdbc, actor).addValue("id", id);
        return jdbc.query("""
                SELECT c.id,c.post_id,c.body,c.visibility,c.created_at,c.version,
                       CASE c.visibility WHEN 'anonymous' THEN '匿名住户'
                            WHEN 'legacy_private' THEN '住户' ELSE m.nickname END AS author_label,
                       CASE WHEN c.author_id=:member OR p.owner_id=:member THEN m.nickname END AS private_nickname,
                       CASE WHEN c.author_id=:member OR p.owner_id=:member THEN c.building END AS private_building,
                       CASE WHEN c.author_id=:member OR p.owner_id=:member THEN c.room END AS private_room
                FROM board.comment c
                JOIN board.post p ON p.community_id=c.community_id AND p.id=c.post_id AND p.state <> 'hidden'
                JOIN board.member m ON m.community_id=c.community_id AND m.id=c.author_id
                WHERE c.community_id=:community AND c.id=:id AND c.hidden_at IS NULL
                  AND (c.visibility <> 'legacy_private' OR c.author_id=:member OR p.owner_id=:member)
                """, params, (rs, i) -> {
            CommentView c = comment(rs, i);
            String nickname = rs.getString("private_nickname");
            PrivateAuthor author = nickname == null ? null : new PrivateAuthor(nickname,
                    rs.getString("private_building"), rs.getString("private_room"));
            return new CommentDetail(c.commentId(), c.postId(), c.body(), c.authorLabel(), c.visibility(),
                    c.hidden(), c.createdAt(), c.version(), author);
        }).stream().findFirst().orElseThrow(ApiException::notFound);
    }

    public CommentView create(MemberPrincipal actor, UUID postId, Input input, String key) {
        if (key == null || key.isBlank() || key.length() > 128) throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        var params = scope(actor, postId);
        Post post = visiblePost(params);
        params.addValue("owner", post.owner());
        UUID id = UUID.randomUUID();
        byte[] hash = hasher.sha256(json.writeValueAsString(List.of(postId, input)));
        var claim = records.insertIdempotency(actor.communityId(), actor.memberId(), CREATE, key, hash, id);
        if (claim.isEmpty()) {
            var prior = records.lockIdempotency(actor.communityId(), actor.memberId(), CREATE, key).orElseThrow();
            if (!MessageDigest.isEqual(prior.requestHash(), hash)) throw conflict();
            return visibleComment(params, prior.resultId());
        }
        gate.require(actor.communityId(), "comments");
        if (!post.state().equals("open")) throw ApiException.validation();
        OffsetDateTime now = OffsetDateTime.now(clock);
        params.addValue("created", now).addValue("comment", id).addValue("key", key).addValue("body", input.body())
                .addValue("visibility", input.visibility()).addValue("building", input.building()).addValue("room", input.room());
        int inserted = jdbc.update("""
                INSERT INTO board.comment (id,community_id,post_id,author_id,body,visibility,building,room,request_key,created_at)
                VALUES (:comment,:community,:post,:member,:body,:visibility,:building,:room,:key,:created)
                ON CONFLICT (community_id,post_id,author_id,request_key) DO NOTHING
                """, params);
        if (inserted == 0) {
            // A pre-existing comment may already own this key without a modern idempotency record.
            UUID existing = jdbc.queryForList("""
                    SELECT id FROM board.comment
                     WHERE community_id=:community AND post_id=:post AND author_id=:member AND request_key=:key
                       AND body=:body AND visibility=:visibility AND building IS NOT DISTINCT FROM :building
                       AND room IS NOT DISTINCT FROM :room
                    """, params, UUID.class).stream().findFirst().orElseThrow(ResidentComments::conflict);
            records.pointIdempotency(claim.get().id(), existing);
            return visibleComment(params, existing);
        }
        records.insertEvent(actor.communityId(), "comment_created", now, hasher.actorKey(actor.communityId(), actor.memberId()),
                MDC.get("traceId"), id, "miniapp");
        return visibleComment(params, id);
    }

    private MapSqlParameterSource scope(MemberPrincipal actor, UUID postId) {
        return ResidentAccess.approved(jdbc, actor).addValue("post", postId);
    }

    private Post visiblePost(MapSqlParameterSource params) {
        return jdbc.query("SELECT owner_id, state FROM board.post WHERE community_id=:community AND id=:post AND state<>'hidden' FOR SHARE",
                params, (rs, row) -> new Post(rs.getObject("owner_id", UUID.class), rs.getString("state")))
                .stream().findFirst().orElseThrow(ApiException::notFound);
    }

    private CommentView visibleComment(MapSqlParameterSource params, UUID id) {
        return jdbc.query(SELECT_VISIBLE + " AND c.id=:comment", params.addValue("comment", id), ResidentComments::comment)
                .stream().findFirst().orElseThrow(ApiException::notFound);
    }

    private static CommentView comment(ResultSet rs, int row) throws SQLException {
        return new CommentView(rs.getObject("id", UUID.class), rs.getObject("post_id", UUID.class), rs.getString("body"),
                rs.getString("author_label"), rs.getString("visibility"), false, rs.getObject("created_at", OffsetDateTime.class),
                rs.getLong("version"));
    }

    private static ApiException conflict() {
        return ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
    }
}
