package com.neighborhood.board.post;

import com.neighborhood.board.admin.AdminCursor;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminModels.Photo;
import com.neighborhood.board.admin.AdminModels.PostDetail;
import com.neighborhood.board.admin.AdminModels.PostView;
import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.offer.OfferRepository;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Types;
import java.time.Clock;
import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.Arrays;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

@Service
@Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
public class ResidentPosts {
    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final Set<String> CATEGORIES = Set.of("idle", "meal", "sams");
    private static final String SELECT = """
            SELECT p.id, p.owner_id, p.category, p.subtype, p.title, p.body, p.display_price_fen, p.state,
                   p.pinned_at, p.service_date, p.slots, p.cutoff_at, p.created_at, p.version,
                   owner.nickname, o.id AS offer_id,
                   ARRAY(SELECT photo.id FROM board.post_photo photo
                          WHERE photo.community_id = p.community_id AND photo.post_id = p.id
                          ORDER BY photo.sort_index) AS photos
              FROM board.post p
              JOIN board.member owner ON owner.community_id = p.community_id AND owner.id = p.owner_id
              LEFT JOIN board.meal_offer o ON o.community_id = p.community_id AND o.post_id = p.id
             WHERE p.community_id = :community AND p.state <> 'hidden'
            """;

    private final NamedParameterJdbcTemplate jdbc;
    private final OfferRepository offers;
    private final Clock clock;

    public ResidentPosts(NamedParameterJdbcTemplate jdbc, OfferRepository offers, Clock clock) {
        this.jdbc = jdbc;
        this.offers = offers;
        this.clock = clock;
    }

    public ItemPage<PostView> list(MemberPrincipal actor, Filter conditions, boolean mine, String cursor, int limit) {
        MapSqlParameterSource params = scope(actor);
        if (limit < 1 || limit > 100) throw invalid();
        String filter = conditions.cursorScope(mine ? actor.memberId().toString() : "hall");
        var sql = new StringBuilder(SELECT);
        if (mine) {
            sql.append(" AND p.owner_id = :member");
            params.addValue("member", actor.memberId());
        } else {
            sql.append(" AND p.state = 'open' AND (p.cutoff_at IS NULL OR p.cutoff_at > :now)");
            params.addValue("now", OffsetDateTime.now(clock), Types.TIMESTAMP_WITH_TIMEZONE);
        }
        conditions.apply(sql, params);
        if (cursor != null) {
            var position = AdminCursor.decode(cursor, actor.communityId(), "resident-posts", filter);
            String[] sort = position.sort().split(",", -1);
            if (sort.length != 2) throw invalid();
            try {
                params.addValue("pinned", sort[0].isEmpty() ? null : OffsetDateTime.parse(sort[0]), Types.TIMESTAMP_WITH_TIMEZONE)
                        .addValue("created", OffsetDateTime.parse(sort[1]), Types.TIMESTAMP_WITH_TIMEZONE)
                        .addValue("lastId", UUID.fromString(position.id()));
            } catch (DateTimeException | IllegalArgumentException ex) {
                throw invalid();
            }
            sql.append("""
                     AND (coalesce(p.pinned_at, '-infinity'::timestamptz), p.created_at, p.id) <
                         (coalesce(CAST(:pinned AS timestamptz), '-infinity'::timestamptz), :created, :lastId)
                    """);
        }
        sql.append(" ORDER BY p.pinned_at DESC NULLS LAST, p.created_at DESC, p.id DESC LIMIT :limit");
        params.addValue("limit", limit + 1);
        List<Row> rows = jdbc.query(sql.toString(), params, ResidentPosts::row);
        String next = null;
        if (rows.size() > limit) {
            rows = rows.subList(0, limit);
            Row last = rows.get(limit - 1);
            String pinned = last.pinnedAt() == null ? "" : last.pinnedAt().toString();
            next = AdminCursor.encode(pinned + "," + last.post().createdAt(), last.post().postId().toString(),
                    actor.communityId(), "resident-posts", filter);
        }
        return new ItemPage<>(rows.stream().map(Row::post).toList(), next);
    }

    public PostDetail detail(MemberPrincipal actor, UUID id) {
        Row row = visibleRow(actor, id);
        PostView p = row.post();
        OfferResponse offer = row.offerId() == null ? null : offers.find(actor.communityId(), row.offerId()).orElseThrow();
        return new PostDetail(p.postId(), p.title(), p.body(), p.category(), p.state(), p.displayPriceFen(),
                p.serviceDate(), p.slots(), p.cutoffAt(), p.photos(), p.pinned(), p.createdAt(), p.version(),
                offer, row.nickname(), actor.memberId().equals(row.owner()), p.subtype());
    }

    public PostView summary(MemberPrincipal actor, UUID id) {
        return visibleRow(actor, id).post();
    }

    private Row visibleRow(MemberPrincipal actor, UUID id) {
        var params = scope(actor).addValue("id", id);
        return jdbc.query(SELECT + " AND p.id = :id", params, ResidentPosts::row)
                .stream().findFirst().orElseThrow(ApiException::notFound);
    }

    private MapSqlParameterSource scope(MemberPrincipal actor) {
        if (actor == null) throw ApiException.unauthorized();
        var params = new MapSqlParameterSource("community", actor.communityId()).addValue("actor", actor.memberId());
        String status = jdbc.queryForList("SELECT status FROM board.member WHERE community_id = :community AND id = :actor",
                params, String.class).stream().findFirst().orElseThrow(ApiException::notFound);
        switch (status) {
            case "approved" -> { return params; }
            case "pending" -> throw ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> throw ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
    }

    private static Row row(ResultSet rs, int i) throws SQLException {
        OffsetDateTime pinned = time(rs, "pinned_at");
        List<Photo> photos = Arrays.stream((UUID[]) rs.getArray("photos").getArray()).map(Photo::new).toList();
        var post = new PostView(rs.getObject("id", UUID.class), rs.getString("title"), rs.getString("body"),
                rs.getString("category"), rs.getString("state"), (Integer) rs.getObject("display_price_fen"),
                rs.getObject("service_date", LocalDate.class), List.of((String[]) rs.getArray("slots").getArray()),
                time(rs, "cutoff_at"), photos, pinned != null, time(rs, "created_at"), rs.getLong("version"), rs.getString("subtype"));
        return new Row(post, pinned, rs.getObject("owner_id", UUID.class), rs.getString("nickname"),
                rs.getObject("offer_id", UUID.class));
    }

    private static OffsetDateTime time(ResultSet rs, String name) throws SQLException {
        OffsetDateTime t = rs.getObject(name, OffsetDateTime.class);
        return t == null ? null : t.atZoneSameInstant(SHANGHAI).toOffsetDateTime();
    }

    private static ApiException invalid() {
        return ApiException.badRequest("请求格式、筛选区间或游标无效。");
    }

    /** All conditions are applied before the cursor and the SQL row limit. */
    public record Filter(String category, Integer minPriceFen, Integer maxPriceFen, String date,
                         String slot, String subtype) {
        private void apply(StringBuilder sql, MapSqlParameterSource params) {
            if (category != null && !CATEGORIES.contains(category)) throw invalid();
            if ((minPriceFen != null && minPriceFen < 0) || (maxPriceFen != null && maxPriceFen < 0)
                    || (minPriceFen != null && maxPriceFen != null && minPriceFen > maxPriceFen)) throw invalid();
            if (category != null) {
                sql.append(" AND p.category = :category");
                params.addValue("category", category);
            }
            if (minPriceFen != null) {
                sql.append(" AND p.display_price_fen >= :minPrice");
                params.addValue("minPrice", minPriceFen);
            }
            if (maxPriceFen != null) {
                sql.append(" AND p.display_price_fen <= :maxPrice");
                params.addValue("maxPrice", maxPriceFen);
            }
            if (date != null) {
                LocalDate day;
                try {
                    day = LocalDate.parse(date);
                } catch (DateTimeException ex) {
                    throw invalid();
                }
                if (date.length() != 10 || day.getYear() < 1) throw invalid();
                params.addValue("date", day, Types.DATE)
                        .addValue("start", day.atStartOfDay(SHANGHAI).toOffsetDateTime(), Types.TIMESTAMP_WITH_TIMEZONE)
                        .addValue("end", day.plusDays(1).atStartOfDay(SHANGHAI).toOffsetDateTime(), Types.TIMESTAMP_WITH_TIMEZONE);
                sql.append("""
                         AND ((p.category = 'meal' AND p.service_date = :date)
                           OR (p.category = 'idle' AND p.created_at >= :start AND p.created_at < :end)
                           OR (p.category = 'sams' AND p.cutoff_at >= :start AND p.cutoff_at < :end))
                        """);
            }
            if (slot != null) {
                if (!"meal".equals(category) || !Set.of("lunch", "dinner").contains(slot)) throw invalid();
                sql.append(" AND :slot = ANY(p.slots)");
                params.addValue("slot", slot);
            }
            if (subtype != null) {
                if (!"idle".equals(category) && !"sams".equals(category)) throw invalid();
                if ("unclassified".equals(subtype)) {
                    sql.append(" AND p.subtype IS NULL");
                } else {
                    if (!PostSubtypes.accepts(category, subtype)) throw invalid();
                    sql.append(" AND p.subtype = :subtype");
                    params.addValue("subtype", subtype);
                }
            }
        }

        private String cursorScope(String viewer) {
            // Preserve existing unfiltered cursors when a client upgrades between pages.
            String scope = viewer + ":" + (category == null ? "*" : category);
            if (minPriceFen == null && maxPriceFen == null && date == null && slot == null && subtype == null) return scope;
            return String.join(":", scope, Objects.toString(minPriceFen, ""), Objects.toString(maxPriceFen, ""),
                    Objects.toString(date, ""), Objects.toString(slot, ""), Objects.toString(subtype, ""));
        }
    }

    private record Row(PostView post, OffsetDateTime pinnedAt, UUID owner, String nickname, UUID offerId) {}
}
