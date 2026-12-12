package com.neighborhood.board.order;

import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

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
public class OrderRepository {

    static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    private final NamedParameterJdbcTemplate jdbc;

    public OrderRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<Boolean> lockBooking(UUID communityId) {
        var rows = jdbc.query("""
                SELECT enabled FROM board.feature_flag
                 WHERE community_id = :communityId AND code = 'booking'
                 FOR SHARE
                """, community(communityId), (rs, row) -> rs.getBoolean("enabled"));
        return rows.stream().findFirst();
    }

    public Optional<String> lockMember(UUID communityId, UUID memberId) {
        var params = community(communityId).addValue("memberId", memberId, Types.OTHER);
        var rows = jdbc.query("""
                SELECT status FROM board.member
                 WHERE community_id = :communityId AND id = :memberId
                 FOR SHARE
                """, params, (rs, row) -> rs.getString("status"));
        return rows.stream().findFirst();
    }

    public Optional<DraftRow> lockDraftByKey(UUID communityId, UUID buyerId, String requestKey) {
        var params = community(communityId)
                .addValue("buyerId", buyerId, Types.OTHER)
                .addValue("requestKey", requestKey);
        return one(jdbc.query("""
                SELECT id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note, slot, qty,
                       unit_price_fen, total_fen, terms_version, source, created_at, expires_at, request_hash
                  FROM board.order_draft
                 WHERE community_id = :communityId AND buyer_id = :buyerId AND request_key = :requestKey
                 FOR UPDATE
                """, params, (rs, row) -> draft(rs)));
    }

    public Optional<DraftRow> lockDraft(UUID communityId, UUID draftId, UUID buyerId) {
        var params = community(communityId)
                .addValue("draftId", draftId, Types.OTHER)
                .addValue("buyerId", buyerId, Types.OTHER);
        return one(jdbc.query("""
                SELECT id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note, slot, qty,
                       unit_price_fen, total_fen, terms_version, source, created_at, expires_at, request_hash
                  FROM board.order_draft
                 WHERE community_id = :communityId AND id = :draftId AND buyer_id = :buyerId
                 FOR UPDATE
                """, params, (rs, row) -> draft(rs)));
    }

    public DraftRow insertDraft(DraftInsert draft) {
        var params = community(draft.communityId())
                .addValue("id", draft.id(), Types.OTHER)
                .addValue("buyerId", draft.buyerId(), Types.OTHER)
                .addValue("offerId", draft.offerId(), Types.OTHER)
                .addValue("sellerId", draft.sellerId(), Types.OTHER)
                .addValue("title", draft.title())
                .addValue("serviceDate", draft.serviceDate(), Types.DATE)
                .addValue("cutoffAt", draft.cutoffAt(), Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("pickupNote", draft.pickupNote())
                .addValue("slot", draft.slot())
                .addValue("qty", draft.qty())
                .addValue("unitPriceFen", draft.unitPriceFen())
                .addValue("termsVersion", draft.termsVersion())
                .addValue("createdAt", draft.createdAt(), Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expiresAt", draft.expiresAt(), Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("requestKey", draft.requestKey())
                .addValue("requestHash", draft.requestHash(), Types.BINARY)
                .addValue("source", draft.source())
                .addValue("conversationId", draft.conversationId() == null ? null : draft.conversationId().toString(), Types.VARCHAR);
        return jdbc.queryForObject("""
                INSERT INTO board.order_draft (
                    id, community_id, buyer_id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note,
                    slot, qty, unit_price_fen, terms_version, source, conversation_id, created_at, expires_at,
                    request_key, request_hash)
                VALUES (
                    :id, :communityId, :buyerId, :offerId, :sellerId, :title, :serviceDate, :cutoffAt, :pickupNote,
                    :slot, :qty, :unitPriceFen, :termsVersion, :source, CAST(:conversationId AS uuid), :createdAt,
                    :expiresAt, :requestKey, :requestHash)
                RETURNING id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note, slot, qty,
                          unit_price_fen, total_fen, terms_version, source, created_at, expires_at, request_hash
                """, params, (rs, row) -> draft(rs));
    }

    public Optional<OfferLock> lockOffer(UUID communityId, UUID offerId) {
        var params = community(communityId).addValue("offerId", offerId, Types.OTHER);
        return one(jdbc.query("""
                SELECT o.id, o.seller_id, o.remaining_qty, o.enabled, o.unit_price_fen, o.terms_version,
                       o.service_date, o.cutoff_at, o.pickup_note, o.slots, p.title, p.state, seller.status AS seller_status
                  FROM board.meal_offer o
                  JOIN board.post p
                    ON p.community_id = o.community_id AND p.id = o.post_id
                  JOIN board.member seller
                    ON seller.community_id = o.community_id AND seller.id = o.seller_id
                 WHERE o.community_id = :communityId AND o.id = :offerId
                 FOR UPDATE OF o
                """, params, (rs, row) -> new OfferLock(
                rs.getObject("id", UUID.class),
                rs.getObject("seller_id", UUID.class),
                rs.getInt("remaining_qty"),
                rs.getBoolean("enabled"),
                rs.getInt("unit_price_fen"),
                rs.getLong("terms_version"),
                rs.getObject("service_date", LocalDate.class),
                shanghai(rs.getObject("cutoff_at", OffsetDateTime.class)),
                rs.getString("pickup_note"),
                textArray(rs, "slots"),
                rs.getString("title"),
                rs.getString("state"),
                rs.getString("seller_status"))));
    }

    public Optional<OrderRow> lockOrder(UUID communityId, UUID orderId) {
        var params = community(communityId).addValue("orderId", orderId, Types.OTHER);
        return one(jdbc.query(orderSelect() + """
                 WHERE o.community_id = :communityId AND o.id = :orderId
                 FOR UPDATE OF o
                """, params, (rs, row) -> order(rs)));
    }

    public Optional<OrderRow> findOrderForBuyer(UUID communityId, UUID orderId, UUID buyerId) {
        var params = community(communityId)
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("buyerId", buyerId, Types.OTHER);
        return one(jdbc.query(orderSelect() + """
                 WHERE o.community_id = :communityId AND o.id = :orderId AND o.buyer_id = :buyerId
                """, params, (rs, row) -> order(rs)));
    }

    public Optional<DraftOwner> findDraftOwner(UUID communityId, UUID draftId) {
        var params = community(communityId).addValue("draftId", draftId, Types.OTHER);
        return one(jdbc.query("""
                SELECT buyer_id, source, conversation_id
                  FROM board.order_draft
                 WHERE community_id = :communityId AND id = :draftId
                """, params, (rs, row) -> new DraftOwner(
                rs.getObject("buyer_id", UUID.class),
                rs.getString("source"),
                rs.getObject("conversation_id", UUID.class))));
    }

    public Optional<OrderRow> findOrderByDraft(UUID communityId, UUID draftId) {
        var params = community(communityId).addValue("draftId", draftId, Types.OTHER);
        return one(jdbc.query(orderSelect() + """
                 WHERE o.community_id = :communityId AND o.draft_id = :draftId
                """, params, (rs, row) -> order(rs)));
    }

    public Optional<OrderRow> findVisibleOrder(UUID communityId, UUID orderId, UUID memberId) {
        var params = community(communityId)
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("memberId", memberId, Types.OTHER);
        return one(jdbc.query(orderSelect() + """
                 WHERE o.community_id = :communityId AND o.id = :orderId
                   AND (o.buyer_id = :memberId OR o.seller_id = :memberId)
                """, params, (rs, row) -> order(rs)));
    }

    public boolean deduct(UUID communityId, UUID offerId, int qty) {
        var params = community(communityId).addValue("offerId", offerId, Types.OTHER).addValue("qty", qty);
        var rows = jdbc.query("""
                UPDATE board.meal_offer
                   SET remaining_qty = remaining_qty - :qty
                 WHERE community_id = :communityId AND id = :offerId
                   AND enabled AND remaining_qty >= :qty
                RETURNING id
                """, params, (rs, row) -> rs.getObject("id", UUID.class));
        return !rows.isEmpty();
    }

    public void restock(UUID communityId, UUID offerId, int qty) {
        var params = community(communityId).addValue("offerId", offerId, Types.OTHER).addValue("qty", qty);
        int updated = jdbc.update("""
                UPDATE board.meal_offer
                   SET remaining_qty = remaining_qty + :qty
                 WHERE community_id = :communityId AND id = :offerId
                """, params);
        if (updated != 1) {
            throw new IllegalStateException("返库没有命中供餐");
        }
    }

    public OrderRow insertOrder(UUID communityId, UUID orderId, UUID draftId, OffsetDateTime submittedAt) {
        var params = new MapSqlParameterSource()
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("draftId", draftId, Types.OTHER)
                .addValue("submittedAt", submittedAt, Types.TIMESTAMP_WITH_TIMEZONE);
        var ids = jdbc.query("""
                INSERT INTO board.meal_order (
                    id, community_id, draft_id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                    pickup_note, slot, qty, unit_price_fen, terms_version, source, status, version, submitted_at)
                SELECT :orderId, community_id, id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                       pickup_note, slot, qty, unit_price_fen, terms_version, source, 'SUBMITTED', 1, :submittedAt
                  FROM board.order_draft
                 WHERE id = :draftId
                RETURNING id
                """, params, (rs, row) -> rs.getObject("id", UUID.class));
        if (ids.size() != 1) {
            throw new IllegalStateException("订单没有写入");
        }
        return lockOrder(communityId, orderId).orElseThrow();
    }

    public void insertAction(UUID communityId, UUID orderId, String fromStatus, String toStatus,
                             UUID memberId, String requestKey, OffsetDateTime at) {
        var params = community(communityId)
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("fromStatus", fromStatus)
                .addValue("toStatus", toStatus)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("requestKey", requestKey)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE);
        jdbc.update("""
                INSERT INTO board.order_action (
                    community_id, order_id, from_status, to_status, member_actor_id, request_key, created_at)
                VALUES (:communityId, :orderId, :fromStatus, :toStatus, :memberId, :requestKey, :at)
                """, params);
    }

    public void insertEvent(UUID communityId, String name, OffsetDateTime at, String actorKey,
                             String traceId, UUID businessKey) {
        insertEvent(communityId, name, at, actorKey, traceId, businessKey, "manual");
    }

    public void insertEvent(UUID communityId, String name, OffsetDateTime at, String actorKey,
                             String traceId, UUID businessKey, String source) {
        var params = community(communityId)
                .addValue("name", name)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("actorKey", actorKey)
                .addValue("traceId", traceId)
                .addValue("businessKey", businessKey, Types.OTHER)
                .addValue("source", source);
        jdbc.update("""
                INSERT INTO board.business_event (
                    community_id, name, occurred_at, actor_key, source, trace_id, business_key)
                VALUES (:communityId, :name, :at, :actorKey, :source, :traceId, :businessKey)
                """, params);
    }

    public void insertAdminAction(UUID communityId, UUID orderId, String fromStatus, String toStatus,
                                  UUID adminId, String requestKey, OffsetDateTime at) {
        jdbc.update("""
                INSERT INTO board.order_action (
                    community_id, order_id, from_status, to_status, admin_actor_id, request_key, created_at)
                VALUES (:communityId, :orderId, :fromStatus, :toStatus, :adminId, :requestKey, :at)
                """, community(communityId)
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("fromStatus", fromStatus)
                .addValue("toStatus", toStatus)
                .addValue("adminId", adminId, Types.OTHER)
                .addValue("requestKey", requestKey)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public Optional<OrderRow> findInCommunity(UUID communityId, UUID orderId) {
        return one(jdbc.query(orderSelect() + """
                 WHERE o.community_id = :communityId AND o.id = :orderId
                """, community(communityId).addValue("orderId", orderId, Types.OTHER), (rs, row) -> order(rs)));
    }

    public List<OrderRow> listAdmin(UUID communityId, UUID orderId, String status, String source, String query,
                                    OffsetDateTime from, OffsetDateTime to, OffsetDateTime cursorAt, UUID cursorId,
                                    int limit) {
        var sql = new StringBuilder(orderSelect()).append(" WHERE o.community_id = :communityId");
        var params = community(communityId).addValue("limit", limit);
        if (orderId != null) {
            sql.append(" AND o.id = :orderId");
            params.addValue("orderId", orderId, Types.OTHER);
        }
        if (status != null) {
            sql.append(" AND o.status = :status");
            params.addValue("status", status);
        }
        if (source != null) {
            sql.append(" AND o.source = :source");
            params.addValue("source", source);
        }
        if (query != null) {
            sql.append(" AND o.title ILIKE :query ESCAPE '\\'");
            params.addValue("query", "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%");
        }
        if (from != null) {
            sql.append(" AND o.submitted_at >= :fromTime AND o.submitted_at < :toTime");
            params.addValue("fromTime", from, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("toTime", to, Types.TIMESTAMP_WITH_TIMEZONE);
        }
        if (cursorAt != null) {
            sql.append(" AND (o.submitted_at, o.id) < (:cursorAt, :cursorId)");
            params.addValue("cursorAt", cursorAt, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY o.submitted_at DESC, o.id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> order(rs));
    }

    public Optional<IdempotencyRow> insertIdempotency(UUID communityId, UUID memberId, String operation,
                                                       String requestKey, byte[] requestHash, UUID resultId) {
        var params = community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("operation", operation)
                .addValue("requestKey", requestKey)
                .addValue("requestHash", requestHash, Types.BINARY)
                .addValue("resultId", resultId, Types.OTHER);
        return one(jdbc.query("""
                INSERT INTO board.idempotency_record (
                    community_id, buyer_id, operation, request_key, request_hash, result_id)
                VALUES (:communityId, :memberId, :operation, :requestKey, :requestHash, :resultId)
                ON CONFLICT (community_id, buyer_id, operation, request_key) DO NOTHING
                RETURNING id, request_hash, result_id
                """, params, (rs, row) -> idempotency(rs)));
    }

    public Optional<IdempotencyRow> lockIdempotency(UUID communityId, UUID memberId, String operation, String requestKey) {
        var params = community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("operation", operation)
                .addValue("requestKey", requestKey);
        return one(jdbc.query("""
                SELECT id, request_hash, result_id
                  FROM board.idempotency_record
                 WHERE community_id = :communityId AND buyer_id = :memberId
                   AND operation = :operation AND request_key = :requestKey
                 FOR UPDATE
                """, params, (rs, row) -> idempotency(rs)));
    }

    public void pointIdempotency(UUID id, UUID resultId) {
        jdbc.update("""
                UPDATE board.idempotency_record SET result_id = :resultId WHERE id = :id
                """, new MapSqlParameterSource()
                .addValue("id", id, Types.OTHER)
                .addValue("resultId", resultId, Types.OTHER));
    }

    public boolean finish(UUID communityId, UUID orderId, String status, OffsetDateTime at) {
        return finish(communityId, orderId, status, at, null);
    }

    public boolean finish(UUID communityId, UUID orderId, String status, OffsetDateTime at, Long expectedVersion) {
        String column = "CANCELLED".equals(status) ? "cancelled_at" : "completed_at";
        var params = community(communityId)
                .addValue("orderId", orderId, Types.OTHER)
                .addValue("status", status)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expected", expectedVersion);
        String version = expectedVersion == null ? "" : " AND version = :expected";
        var rows = jdbc.query("""
                UPDATE board.meal_order
                   SET status = :status, %s = :at
                 WHERE community_id = :communityId AND id = :orderId AND status = 'SUBMITTED'%s
                RETURNING id
                """.formatted(column, version), params, (rs, row) -> rs.getObject("id", UUID.class));
        return !rows.isEmpty();
    }

    public List<OrderHistoryItemRow> history(UUID communityId, UUID orderId, UUID buyerId, UUID sellerId) {
        var params = community(communityId).addValue("orderId", orderId, Types.OTHER);
        return jdbc.query("""
                SELECT to_status, created_at, member_actor_id, admin_actor_id
                  FROM board.order_action
                 WHERE community_id = :communityId AND order_id = :orderId
                 ORDER BY created_at, CASE WHEN to_status = 'SUBMITTED' THEN 0 ELSE 1 END, id
                """, params, (rs, row) -> new OrderHistoryItemRow(
                rs.getString("to_status"),
                shanghai(rs.getObject("created_at", OffsetDateTime.class)),
                kind(rs.getObject("member_actor_id", UUID.class), rs.getObject("admin_actor_id", UUID.class), buyerId, sellerId)));
    }

    public List<OrderRow> listBuyer(UUID communityId, UUID buyerId, String status, UUID draftId,
                                    OffsetDateTime cursorAt, UUID cursorId, int limit) {
        return list(communityId, "o.buyer_id = :memberId", buyerId, status, draftId, null, cursorAt, cursorId, limit);
    }

    public List<OrderRow> listSeller(UUID communityId, UUID sellerId, String status, UUID offerId,
                                     OffsetDateTime cursorAt, UUID cursorId, int limit) {
        return list(communityId, "o.seller_id = :memberId", sellerId, status, null, offerId, cursorAt, cursorId, limit);
    }

    private List<OrderRow> list(UUID communityId, String ownerPredicate, UUID memberId, String status, UUID draftId,
                                UUID offerId, OffsetDateTime cursorAt, UUID cursorId, int limit) {
        var sql = new StringBuilder(orderSelect())
                .append(" WHERE o.community_id = :communityId AND ")
                .append(ownerPredicate);
        var params = community(communityId)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("limit", limit);
        if (status != null) {
            sql.append(" AND o.status = :status");
            params.addValue("status", status);
        }
        if (draftId != null) {
            sql.append(" AND o.draft_id = :draftId");
            params.addValue("draftId", draftId, Types.OTHER);
        }
        if (offerId != null) {
            sql.append(" AND o.offer_id = :offerId");
            params.addValue("offerId", offerId, Types.OTHER);
        }
        if (cursorAt != null) {
            sql.append(" AND (o.submitted_at, o.id) < (:cursorAt, :cursorId)");
            params.addValue("cursorAt", cursorAt, Types.TIMESTAMP_WITH_TIMEZONE)
                    .addValue("cursorId", cursorId, Types.OTHER);
        }
        sql.append(" ORDER BY o.submitted_at DESC, o.id DESC LIMIT :limit");
        return jdbc.query(sql.toString(), params, (rs, row) -> order(rs));
    }

    private static String orderSelect() {
        return """
                SELECT o.id, o.draft_id, o.buyer_id, o.seller_id, o.offer_id, o.title, o.unit_price_fen,
                       o.service_date, o.slot, o.qty, o.total_fen, o.cutoff_at, o.terms_version, o.source,
                       o.pickup_note, o.status, o.submitted_at, o.version
                  FROM board.meal_order o
                """;
    }

    private static MapSqlParameterSource community(UUID communityId) {
        return new MapSqlParameterSource().addValue("communityId", communityId, Types.OTHER);
    }

    private static <T> Optional<T> one(List<T> rows) {
        return rows.stream().findFirst();
    }

    private static DraftRow draft(ResultSet rs) throws SQLException {
        return new DraftRow(
                rs.getObject("id", UUID.class),
                rs.getObject("offer_id", UUID.class),
                rs.getObject("seller_id", UUID.class),
                rs.getString("title"),
                rs.getObject("service_date", LocalDate.class),
                shanghai(rs.getObject("cutoff_at", OffsetDateTime.class)),
                rs.getString("pickup_note"),
                rs.getString("slot"),
                rs.getInt("qty"),
                rs.getInt("unit_price_fen"),
                rs.getLong("total_fen"),
                rs.getLong("terms_version"),
                rs.getString("source"),
                shanghai(rs.getObject("created_at", OffsetDateTime.class)),
                shanghai(rs.getObject("expires_at", OffsetDateTime.class)),
                rs.getBytes("request_hash"));
    }

    private static OrderRow order(ResultSet rs) throws SQLException {
        return new OrderRow(
                rs.getObject("id", UUID.class),
                rs.getObject("draft_id", UUID.class),
                rs.getObject("buyer_id", UUID.class),
                rs.getObject("seller_id", UUID.class),
                rs.getObject("offer_id", UUID.class),
                rs.getString("title"),
                rs.getInt("unit_price_fen"),
                rs.getObject("service_date", LocalDate.class),
                rs.getString("slot"),
                rs.getInt("qty"),
                rs.getLong("total_fen"),
                shanghai(rs.getObject("cutoff_at", OffsetDateTime.class)),
                rs.getLong("terms_version"),
                rs.getString("source"),
                rs.getString("pickup_note"),
                rs.getString("status"),
                shanghai(rs.getObject("submitted_at", OffsetDateTime.class)),
                rs.getLong("version"));
    }

    private static IdempotencyRow idempotency(ResultSet rs) throws SQLException {
        return new IdempotencyRow(rs.getObject("id", UUID.class), rs.getBytes("request_hash"), rs.getObject("result_id", UUID.class));
    }

    private static String kind(UUID memberId, UUID adminId, UUID buyerId, UUID sellerId) {
        if (adminId != null) {
            return "admin";
        }
        if (buyerId.equals(memberId)) {
            return "buyer";
        }
        if (sellerId.equals(memberId)) {
            return "seller";
        }
        return "seller";
    }

    private static List<String> textArray(ResultSet rs, String column) throws SQLException {
        var array = rs.getArray(column);
        if (array == null || !(array.getArray() instanceof Object[] values)) {
            return List.of();
        }
        return Arrays.stream(values).map(String::valueOf).toList();
    }

    private static OffsetDateTime shanghai(OffsetDateTime value) {
        return value.atZoneSameInstant(SHANGHAI).toOffsetDateTime();
    }

    public record DraftRow(UUID id, UUID offerId, UUID sellerId, String title, LocalDate serviceDate,
                           OffsetDateTime cutoffAt, String pickupNote, String slot, int qty, int unitPriceFen,
                           long totalFen, long termsVersion, String source, OffsetDateTime createdAt,
                           OffsetDateTime expiresAt, byte[] requestHash) {
    }

    public record DraftInsert(UUID id, UUID communityId, UUID buyerId, UUID offerId, UUID sellerId, String title,
                              LocalDate serviceDate, OffsetDateTime cutoffAt, String pickupNote, String slot, int qty,
                              int unitPriceFen, long termsVersion, OffsetDateTime createdAt, OffsetDateTime expiresAt,
                              String requestKey, byte[] requestHash, String source, UUID conversationId) {
    }

    public record DraftOwner(UUID buyerId, String source, UUID conversationId) {
    }

    public record OfferLock(UUID id, UUID sellerId, int remainingQty, boolean enabled, int unitPriceFen,
                            long termsVersion, LocalDate serviceDate, OffsetDateTime cutoffAt, String pickupNote,
                            List<String> slots, String title, String postState, String sellerStatus) {
    }

    public record OrderRow(UUID id, UUID draftId, UUID buyerId, UUID sellerId, UUID offerId, String title,
                           int unitPriceFen, LocalDate serviceDate, String slot, int qty, long totalFen,
                           OffsetDateTime cutoffAt, long termsVersion, String source, String pickupNote,
                           String status, OffsetDateTime createdAt, long version) {
    }

    public record IdempotencyRow(UUID id, byte[] requestHash, UUID resultId) {
    }

    public record OrderHistoryItemRow(String status, OffsetDateTime at, String actorKind) {
    }
}
