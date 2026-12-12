package com.neighborhood.board.post;

import com.neighborhood.board.admin.AdminCursor;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.security.ApiException;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Types;
import java.time.Clock;
import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.UUID;

/** Direct projection of posts the delegated resident can open. Historical search uses publication time. */
@Service
public class AgentPostFeed {
    private static final String LIST = "agent-visible-posts";
    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private final NamedParameterJdbcTemplate jdbc;
    private final Clock clock;

    public AgentPostFeed(NamedParameterJdbcTemplate jdbc, Clock clock) {
        this.jdbc = jdbc;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public ItemPage<Evidence> list(DelegationActor actor, String mode, LocalDate since, String cursor, int limit) {
        if (actor == null) throw ApiException.unauthorized();
        if (!("current".equals(mode) || "history".equals(mode)) || limit < 1 || limit > 100
                || (since != null && (since.getYear() < 1 || since.getYear() > 9999))) {
            throw invalid();
        }
        String filter = actor.memberId() + "/" + mode + "/" + (since == null ? "" : since);
        var params = new MapSqlParameterSource("community", actor.communityId())
                .addValue("now", OffsetDateTime.now(clock), Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("limit", limit + 1);
        var sql = new StringBuilder("""
                SELECT id, title, body, category, state, created_at, service_date, cutoff_at FROM board.post
                 WHERE community_id = :community AND state <> 'hidden' AND created_at <= :now
                """);
        if ("current".equals(mode)) {
            sql.append(" AND state = 'open' AND (cutoff_at IS NULL OR cutoff_at > :now)");
        }
        if (since != null) {
            sql.append(" AND created_at >= :since");
            params.addValue("since", since.atStartOfDay(SHANGHAI).toOffsetDateTime(), Types.TIMESTAMP_WITH_TIMEZONE);
        }
        if (cursor != null) {
            AdminCursor position = AdminCursor.decode(cursor, actor.communityId(), LIST, filter);
            try {
                params.addValue("after", OffsetDateTime.parse(position.sort()), Types.TIMESTAMP_WITH_TIMEZONE)
                        .addValue("lastId", UUID.fromString(position.id()));
            } catch (DateTimeException | IllegalArgumentException ex) {
                throw invalid();
            }
            sql.append(" AND (created_at, id) < (:after, :lastId)");
        }
        sql.append(" ORDER BY created_at DESC, id DESC LIMIT :limit");
        var rows = jdbc.query(sql.toString(), params, (rs, i) -> new Evidence(
                rs.getObject("id", UUID.class), rs.getString("title"), rs.getString("body"),
                rs.getString("category"), rs.getString("state"), time(rs, "created_at"),
                rs.getObject("service_date", LocalDate.class), time(rs, "cutoff_at")));
        if (rows.size() <= limit) return new ItemPage<>(rows, null);
        Evidence last = rows.get(limit - 1);
        String next = AdminCursor.encode(last.createdAt().toString(), last.postId().toString(), actor.communityId(), LIST, filter);
        return new ItemPage<>(rows.subList(0, limit), next);
    }

    private static OffsetDateTime time(ResultSet rs, String column) throws SQLException {
        OffsetDateTime value = rs.getObject(column, OffsetDateTime.class);
        return value == null ? null : value.atZoneSameInstant(SHANGHAI).toOffsetDateTime();
    }

    private static ApiException invalid() {
        return ApiException.badRequest("请求格式、筛选区间或游标无效。");
    }

    public record Evidence(UUID postId, String title, String body, String category, String state,
                           OffsetDateTime createdAt, LocalDate serviceDate, OffsetDateTime cutoffAt) {}
}
