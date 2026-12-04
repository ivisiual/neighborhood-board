package com.neighborhood.board.offer;

import com.neighborhood.board.api.OfferResponse;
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
public class OfferRepository {

    static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    private final NamedParameterJdbcTemplate jdbc;

    public OfferRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public List<OfferResponse> listAvailable(UUID communityId, OffsetDateTime now, LocalDate serviceDate,
                                             String slot, String titleLike, OfferCursor cursor, int limit) {
        var sql = new StringBuilder("""
                SELECT o.id AS offer_id, p.title, o.unit_price_fen, o.remaining_qty, o.service_date,
                       o.slots, o.cutoff_at, o.terms_version, o.pickup_note
                  FROM board.meal_offer o
                  JOIN board.post p
                    ON p.community_id = o.community_id
                   AND p.id = o.post_id
                  JOIN board.member seller
                    ON seller.community_id = o.community_id
                   AND seller.id = o.seller_id
                 WHERE o.community_id = :communityId
                   AND p.state = 'open'
                   AND o.enabled
                   AND o.remaining_qty > 0
                   AND o.cutoff_at > :now
                   AND seller.status = 'approved'
                """);
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("limit", limit);
        if (serviceDate != null) {
            sql.append(" AND o.service_date = :serviceDate");
            params.addValue("serviceDate", serviceDate, Types.DATE);
        }
        if (slot != null) {
            sql.append(" AND CAST(:slot AS text) = ANY (o.slots)");
            params.addValue("slot", slot);
        }
        if (titleLike != null) {
            sql.append(" AND p.title ILIKE :titleLike ESCAPE '!'");
            params.addValue("titleLike", titleLike);
        }
        if (cursor != null) {
            sql.append(" AND (o.service_date, o.cutoff_at, o.id) > (:cursorDate, :cursorCutoff, :cursorId)");
            params.addValue("cursorDate", cursor.serviceDate(), Types.DATE)
                    .addValue("cursorCutoff", cursor.cutoffAt(), Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursor.offerId(), Types.OTHER);
        }
        sql.append(" ORDER BY o.service_date, o.cutoff_at, o.id LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> map(rs));
    }

    public Optional<OfferResponse> findVisible(UUID communityId, UUID offerId) {
        return find(communityId, offerId, true);
    }

    public Optional<OfferResponse> find(UUID communityId, UUID offerId) {
        return find(communityId, offerId, false);
    }

    private Optional<OfferResponse> find(UUID communityId, UUID offerId, boolean visibleOnly) {
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("offerId", offerId, Types.OTHER);
        String sql = """
                SELECT o.id AS offer_id, p.title, o.unit_price_fen, o.remaining_qty, o.service_date,
                       o.slots, o.cutoff_at, o.terms_version, o.pickup_note
                  FROM board.meal_offer o
                  JOIN board.post p
                    ON p.community_id = o.community_id AND p.id = o.post_id
                 WHERE o.community_id = :communityId AND o.id = :offerId
                """;
        if (visibleOnly) sql += " AND p.state <> 'hidden'";
        var rows = jdbc.query(sql, params, (rs, row) -> map(rs));
        return rows.stream().findFirst();
    }

    public Optional<OfferHead> lock(UUID communityId, UUID offerId) {
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("offerId", offerId, Types.OTHER);
        var rows = jdbc.query("""
                SELECT seller_id, terms_version
                  FROM board.meal_offer
                 WHERE community_id = :communityId AND id = :offerId
                 FOR UPDATE
                """, params, (rs, row) -> new OfferHead(
                rs.getObject("seller_id", UUID.class),
                rs.getLong("terms_version")));
        return rows.stream().findFirst();
    }

    public boolean updateTerms(UUID communityId, UUID offerId, UUID sellerId, long termsVersion, boolean enabled,
                               LocalDate serviceDate, String slotsSql, OffsetDateTime cutoffAt,
                               int unitPriceFen, String pickupNote) {
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("offerId", offerId, Types.OTHER)
                .addValue("sellerId", sellerId, Types.OTHER)
                .addValue("termsVersion", termsVersion)
                .addValue("enabled", enabled)
                .addValue("serviceDate", serviceDate, Types.DATE)
                .addValue("cutoffAt", cutoffAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("unitPriceFen", unitPriceFen)
                .addValue("pickupNote", pickupNote);
        int updated = jdbc.update("""
                UPDATE board.meal_offer
                   SET enabled = :enabled,
                       service_date = :serviceDate,
                       slots = %s,
                       cutoff_at = :cutoffAt,
                       unit_price_fen = :unitPriceFen,
                       pickup_note = :pickupNote
                 WHERE community_id = :communityId AND id = :offerId
                   AND seller_id = :sellerId AND terms_version = :termsVersion
                """.formatted(slotsSql), params);
        if (updated == 1 && enabled) syncPostPrice(communityId, offerId);
        return updated == 1;
    }

    void syncPostPrice(UUID communityId, UUID offerId) {
        jdbc.update("""
                UPDATE board.post p SET display_price_fen=o.unit_price_fen, version=p.version+1
                  FROM board.meal_offer o
                 WHERE o.community_id=:community AND o.id=:offer
                   AND p.community_id=o.community_id AND p.id=o.post_id
                   AND p.display_price_fen IS DISTINCT FROM o.unit_price_fen
                """, new MapSqlParameterSource("community", communityId).addValue("offer", offerId));
    }

    public record OfferHead(UUID sellerId, long termsVersion) {
    }

    private static OfferResponse map(ResultSet rs) throws SQLException {
        OffsetDateTime cutoff = rs.getObject("cutoff_at", OffsetDateTime.class)
                .atZoneSameInstant(SHANGHAI)
                .toOffsetDateTime();
        return new OfferResponse(
                rs.getObject("offer_id", UUID.class),
                rs.getString("title"),
                rs.getInt("unit_price_fen"),
                rs.getInt("remaining_qty"),
                rs.getObject("service_date", LocalDate.class),
                slots(rs),
                cutoff,
                rs.getLong("terms_version"),
                rs.getString("pickup_note"));
    }

    private static List<String> slots(ResultSet rs) throws SQLException {
        Array array = rs.getArray("slots");
        if (array == null) {
            return List.of();
        }
        Object raw = array.getArray();
        if (raw instanceof String[] values) {
            return List.of(values);
        }
        if (raw instanceof Object[] values) {
            return Arrays.stream(values).map(String::valueOf).toList();
        }
        return List.of();
    }
}
