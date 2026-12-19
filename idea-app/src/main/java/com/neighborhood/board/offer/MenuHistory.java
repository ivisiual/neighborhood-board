package com.neighborhood.board.offer;

import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;

import java.security.MessageDigest;
import java.sql.Types;
import java.time.Clock;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;

/** Read-only evidence for past menus. Never return booking identifiers, even in cursors. */
@Service
public class MenuHistory {
    private final NamedParameterJdbcTemplate jdbc;
    private final Clock clock;
    private final TokenHasher hasher;

    public MenuHistory(NamedParameterJdbcTemplate jdbc, Clock clock, TokenHasher hasher) {
        this.jdbc = jdbc;
        this.clock = clock;
        this.hasher = hasher;
    }

    public ItemPage<Meal> list(DelegationActor actor, String serviceDate, String cursor, int limit) {
        if (actor == null) throw ApiException.unauthorized();
        if (limit < 1 || limit > 100) throw invalid();
        LocalDate day = parseDay(serviceDate);
        var now = OffsetDateTime.now(clock.withZone(OfferRepository.SHANGHAI));
        if (day.isAfter(now.toLocalDate())) throw invalid();

        String scope = "menu-history/v1/" + actor.communityId() + "/" + actor.memberId() + "/" + day + "/";
        var params = new MapSqlParameterSource("community", actor.communityId())
                .addValue("member", actor.memberId()).addValue("day", day).addValue("now", now)
                .addValue("after", cursor == null ? new byte[0] : decode(cursor, scope))
                .addValue("limit", limit + 1);
        var rows = jdbc.query("""
                SELECT p.title, o.service_date, o.slots, o.unit_price_fen, sha256(uuid_send(p.id)) AS position
                  FROM board.meal_offer o
                  JOIN board.post p ON p.community_id=o.community_id AND p.id=o.post_id
                  JOIN board.member seller ON seller.community_id=o.community_id AND seller.id=o.seller_id
                  JOIN board.member viewer ON viewer.community_id=o.community_id AND viewer.id=:member
                 WHERE o.community_id=:community AND o.service_date=:day AND o.enabled
                   AND p.state='open' AND p.created_at <= :now
                   AND seller.status='approved' AND viewer.status='approved'
                   AND (o.cutoff_at <= :now OR o.remaining_qty=0)
                   AND sha256(uuid_send(p.id)) > :after
                 ORDER BY position LIMIT :limit
                """, params, (rs, i) -> new Row(rs.getBytes("position"), new Meal(rs.getString("title"),
                rs.getObject("service_date", LocalDate.class), OfferRepository.slots(rs), rs.getInt("unit_price_fen"))));
        String next = null;
        if (rows.size() > limit) {
            String position = HexFormat.of().formatHex(rows.get(limit - 1).position());
            next = position + HexFormat.of().formatHex(hasher.hash(scope + position));
        }
        return new ItemPage<>(rows.stream().limit(limit).map(Row::meal).toList(), next);
    }

    /** The delegated tool only receives rank and title, never counts or individual orders. */
    public ItemPage<RankedMeal> popularity(DelegationActor actor, String fromDate, String toDate, String slot) {
        if (actor == null) throw ApiException.unauthorized();
        var meals = rankings(actor.communityId(), actor.memberId(), parseDay(fromDate), parseDay(toDate), slot);
        return new ItemPage<>(meals.stream().map(m -> new RankedMeal(m.title(), m.rank())).toList(), null);
    }

    public DailyRanking daily(MemberPrincipal viewer, String date, String slot) {
        if (viewer == null) throw ApiException.unauthorized();
        OfferService.requireApproved(viewer.status());
        var day = parseDay(date);
        return new DailyRanking(day, slot, rankings(viewer.communityId(), viewer.memberId(), day, day, slot));
    }

    /** Both clients rank by the Shanghai submission day, even for meals served the following day. */
    private List<DishSales> rankings(UUID community, UUID member, LocalDate from, LocalDate to, String slot) {
        var now = OffsetDateTime.now(clock.withZone(OfferRepository.SHANGHAI));
        if (from.isAfter(to) || to.isAfter(from.plusDays(30)) || to.isAfter(now.toLocalDate())
                || (slot != null && !"lunch".equals(slot) && !"dinner".equals(slot))) throw invalid();
        var params = new MapSqlParameterSource("community", community)
                .addValue("member", member).addValue("now", now)
                .addValue("start", from.atStartOfDay(OfferRepository.SHANGHAI).toOffsetDateTime())
                .addValue("end", to.plusDays(1).atStartOfDay(OfferRepository.SHANGHAI).toOffsetDateTime())
                .addValue("slot", slot, Types.VARCHAR);
        return jdbc.query("""
                SELECT trim(p.title) AS title, dense_rank() OVER (ORDER BY sum(r.qty) DESC) AS rank,
                       sum(r.qty) AS portions
                  FROM board.meal_order r
                  JOIN board.meal_offer o ON o.community_id=r.community_id AND o.id=r.offer_id
                  JOIN board.post p ON p.community_id=o.community_id AND p.id=o.post_id
                  JOIN board.member seller ON seller.community_id=o.community_id AND seller.id=o.seller_id
                  JOIN board.member viewer ON viewer.community_id=o.community_id AND viewer.id=:member
                 WHERE r.community_id=:community AND r.status IN ('SUBMITTED', 'COMPLETED')
                   AND r.submitted_at >= :start AND r.submitted_at < :end AND r.submitted_at <= :now
                   AND (:slot IS NULL OR r.slot=:slot)
                   AND o.enabled AND p.state='open' AND p.created_at <= :now
                   AND seller.status='approved' AND viewer.status='approved'
                 GROUP BY trim(p.title)
                 ORDER BY rank, trim(p.title) COLLATE "C" LIMIT 3
                """, params, (rs, i) -> new DishSales(rs.getString("title"), rs.getInt("rank"), rs.getLong("portions")));
    }

    private static LocalDate parseDay(String value) {
        if (value == null || value.length() != 10) throw invalid();
        try {
            LocalDate day = LocalDate.parse(value);
            if (day.getYear() < 1) throw invalid();
            return day;
        } catch (DateTimeParseException ex) {
            throw invalid();
        }
    }

    private byte[] decode(String cursor, String scope) {
        if (!cursor.matches("[0-9a-f]{128}")) throw invalid();
        String position = cursor.substring(0, 64);
        if (!MessageDigest.isEqual(hasher.hash(scope + position), HexFormat.of().parseHex(cursor, 64, 128))) {
            throw invalid();
        }
        return HexFormat.of().parseHex(position);
    }

    private static ApiException invalid() {
        return ApiException.badRequest("请求格式、筛选区间或游标无效。");
    }

    private record Row(byte[] position, Meal meal) {}
    public record Meal(String title, LocalDate serviceDate, List<String> slots, int unitPriceFen) {}
    public record RankedMeal(String title, int rank) {}
    public record DishSales(String title, int rank, long portions) {}
    public record DailyRanking(LocalDate date, String slot, List<DishSales> items) {}
}
