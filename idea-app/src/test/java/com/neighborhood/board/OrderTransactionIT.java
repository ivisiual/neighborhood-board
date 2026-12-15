package com.neighborhood.board;

import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.security.TokenHasher;
import com.neighborhood.board.support.TcpProxy;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Order;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestMethodOrder;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import javax.sql.DataSource;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class OrderTransactionIT {

    private static final UUID OFFER = UUID.fromString("00000000-0000-4000-8000-000000000301");
    private static final UUID PAST = UUID.fromString("00000000-0000-4000-8000-000000000302");
    private static final UUID CLOSED = UUID.fromString("00000000-0000-4000-8000-000000000303");
    private static final UUID FOREIGN = UUID.fromString("00000000-0000-4000-8000-000000000304");
    private static final UUID SOLDOUT = UUID.fromString("00000000-0000-4000-8000-000000000305");
    private static final UUID DISABLED = UUID.fromString("00000000-0000-4000-8000-000000000306");
    private static final UUID BUYER = UUID.fromString("00000000-0000-4000-8000-000000000101");
    private static final UUID SECOND = UUID.fromString("00000000-0000-4000-8000-000000000106");
    private static final UUID OPS = UUID.fromString("00000000-0000-4000-8000-000000000107");
    private static final UUID COMMUNITY = UUID.fromString("00000000-0000-4000-8000-000000000001");
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    private static EmbeddedPostgres postgres;
    private static TcpProxy proxy;
    private static ConfigurableApplicationContext app;
    private static int port;
    private static String buyer;
    private static String seller;
    private static String pending;
    private static String revoked;
    private static String other;
    private static String second;
    private static String ops;

    @BeforeAll
    static void start() throws Exception {
        postgres = EmbeddedPostgres.builder().setPort(0).start();
        proxy = TcpProxy.open("127.0.0.1", postgres.getPort());
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(commonArgs());
        port = Integer.parseInt(app.getEnvironment().getProperty("local.server.port"));
        buyer = persona("approved");
        seller = persona("seller");
        pending = persona("pending");
        revoked = persona("revoked");
        other = persona("other");
        second = sessionFor(SECOND);
        ops = sessionFor(OPS);
    }

    @AfterAll
    static void stop() throws Exception {
        if (app != null) {
            app.close();
        }
        if (proxy != null) {
            proxy.close();
        }
        if (postgres != null) {
            postgres.close();
        }
    }

    @Test
    @Order(1)
    void twoPortionsAreDedupedAndCancelRestocksOnce() throws Exception {
        assertEquals(7, remaining(OFFER));
        String draftKey = key();
        HttpResult draft = createDraft(buyer, OFFER, "dinner", 2, draftKey);
        assertEquals(200, draft.status, draft.body);
        assertEquals(3600, draft.json.path("totalFen").asLong());
        assertEquals(1800, draft.json.path("unitPriceFen").asInt());
        assertEquals(2, draft.json.path("qty").asInt());
        assertEquals("manual", draft.json.path("source").asText());
        assertEquals("番茄牛腩饭", draft.json.path("title").asText());
        assertEquals("北门取餐台", draft.json.path("pickupNote").asText());
        assertEquals("dinner", draft.json.path("slot").asText());
        assertEquals(OFFER.toString(), draft.json.path("offerId").asText());
        assertEquals(Instant.parse("2026-12-02T04:10:00Z"), instant(draft.json.path("expiresAt")));
        assertEquals(Instant.parse("2026-12-02T06:00:00Z"), instant(draft.json.path("cutoffAt")));
        assertEquals(7, remaining(OFFER));
        UUID draftId = UUID.fromString(draft.json.path("draftId").asText());
        assertEquals(1, events("order_draft_created", draftId));

        HttpResult replay = createDraft(buyer, OFFER, "dinner", 2, draftKey);
        assertEquals(200, replay.status, replay.body);
        assertEquals(draft.json.path("draftId").asText(), replay.json.path("draftId").asText());
        assertEquals(draft.json.path("expiresAt").asText(), replay.json.path("expiresAt").asText());
        assertEquals(1, events("order_draft_created", draftId));

        String confirmKey = key();
        HttpResult order = confirm(buyer, draftId, confirmKey);
        assertEquals(200, order.status, order.body);
        assertEquals(3600, order.json.path("totalFen").asLong());
        assertEquals("SUBMITTED", order.json.path("status").asText());
        assertEquals(1, order.json.path("version").asLong());
        assertEquals(draftId.toString(), order.json.path("draftId").asText());
        assertEquals(5, remaining(OFFER));
        UUID orderId = UUID.fromString(order.json.path("orderId").asText());
        assertEquals(1, ordersOf(draftId));
        assertEquals(1, events("order_submitted", orderId));
        assertEquals(1, actions(orderId, "SUBMITTED"));
        String actor = jdbc().queryForObject(
                "SELECT actor_key FROM board.business_event WHERE name = 'order_submitted' AND business_key = ?",
                String.class, orderId);
        assertTrue(actor.matches("[a-f0-9]{64}"), actor);

        HttpResult sameKey = confirm(buyer, draftId, confirmKey);
        assertEquals(200, sameKey.status, sameKey.body);
        assertEquals(orderId.toString(), sameKey.json.path("orderId").asText());
        assertEquals(5, remaining(OFFER));
        HttpResult otherKey = confirm(buyer, draftId, key());
        assertEquals(200, otherKey.status, otherKey.body);
        assertEquals(orderId.toString(), otherKey.json.path("orderId").asText());
        assertEquals(1, ordersOf(draftId));
        assertEquals(5, remaining(OFFER));

        HttpResult listed = exchange("GET", "/api/v1/orders?draftId=" + draftId, null, buyer, null);
        assertEquals(200, listed.status, listed.body);
        assertEquals(1, listed.json.path("items").size());
        assertEquals(orderId.toString(), listed.json.path("items").get(0).path("orderId").asText());
        assertTrue(listed.json.path("nextCursor").isNull());
        HttpResult missing = exchange("GET", "/api/v1/orders?draftId=" + UUID.randomUUID(), null, buyer, null);
        assertEquals(200, missing.status, missing.body);
        assertEquals(0, missing.json.path("items").size());
        for (String invalidId : List.of("", "%20", "0-0-0-0-1")) {
            assertError(exchange("GET", "/api/v1/orders?draftId=" + invalidId, null, buyer, null),
                    400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
            assertError(exchange("GET", "/api/v1/seller/orders?offerId=" + invalidId, null, seller, null),
                    400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        }
        assertTrue(containsOrder(exchange("GET", "/api/v1/orders", null, buyer, null).json.path("items"), orderId));
        HttpResult handover = exchange("GET", "/api/v1/seller/orders?offerId=" + OFFER, null, seller, null);
        assertEquals(200, handover.status, handover.body);
        assertTrue(containsOrder(handover.json.path("items"), orderId));
        assertEquals(0, exchange("GET", "/api/v1/seller/orders", null, buyer, null).json.path("items").size());

        HttpResult detail = exchange("GET", "/api/v1/orders/" + orderId, null, buyer, null);
        assertEquals(200, detail.status, detail.body);
        assertEquals(1, detail.json.path("history").size());
        assertEquals("SUBMITTED", detail.json.path("history").get(0).path("status").asText());
        assertEquals("buyer", detail.json.path("history").get(0).path("actorKind").asText());
        assertEquals(200, exchange("GET", "/api/v1/orders/" + orderId, null, seller, null).status);
        assertError(exchange("GET", "/api/v1/orders/" + orderId, null, ops, null), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(exchange("GET", "/api/v1/orders/" + orderId, null, other, null), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(complete(buyer, orderId, key()), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(cancel(seller, orderId, key()), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");

        String cancelKey = key();
        HttpResult cancelled = cancel(buyer, orderId, cancelKey);
        assertEquals(200, cancelled.status, cancelled.body);
        assertEquals("CANCELLED", cancelled.json.path("status").asText());
        assertEquals(2, cancelled.json.path("version").asLong());
        assertEquals(7, remaining(OFFER));
        HttpResult cancelReplay = cancel(buyer, orderId, cancelKey);
        assertEquals(200, cancelReplay.status, cancelReplay.body);
        assertEquals("CANCELLED", cancelReplay.json.path("status").asText());
        assertEquals(7, remaining(OFFER));
        HttpResult secondCancel = cancel(buyer, orderId, key());
        assertEquals(200, secondCancel.status, secondCancel.body);
        assertEquals(7, remaining(OFFER));
        assertEquals(1, actions(orderId, "CANCELLED"));
        assertEquals(1, events("order_cancelled", orderId));
        assertEquals(0, events("order_completed", orderId));
        // UUID order deliberately disagrees with business order at the same timestamp.
        jdbc().update("""
                UPDATE board.order_action SET created_at = '2026-12-02 07:30:00+08',
                       id = CASE WHEN to_status = 'SUBMITTED' THEN 'ffffffff-ffff-4fff-8fff-fffffffffff1'::uuid
                                 ELSE '00000000-0000-4000-8000-000000009990'::uuid END
                 WHERE order_id = ?
                """, orderId);
        HttpResult after = exchange("GET", "/api/v1/orders/" + orderId, null, buyer, null);
        assertEquals(2, after.json.path("history").size());
        assertEquals("SUBMITTED", after.json.at("/history/0/status").asText());
        assertEquals("CANCELLED", after.json.at("/history/1/status").asText());
        JsonNode cancelledItem = history(after.json.path("history"), "CANCELLED");
        assertEquals("buyer", cancelledItem.path("actorKind").asText());
        assertError(complete(seller, orderId, key()), 409, "ALREADY_FINAL", "该订单已有终态");

        HttpResult secondDraft = createDraft(buyer, OFFER, "lunch", 1, key());
        assertEquals(200, secondDraft.status, secondDraft.body);
        UUID secondDraftId = UUID.fromString(secondDraft.json.path("draftId").asText());
        HttpResult secondOrder = confirm(buyer, secondDraftId, key());
        assertEquals(200, secondOrder.status, secondOrder.body);
        UUID secondOrderId = UUID.fromString(secondOrder.json.path("orderId").asText());
        HttpResult page = exchange("GET", "/api/v1/orders?limit=1", null, buyer, null);
        assertEquals(200, page.status, page.body);
        assertEquals(1, page.json.path("items").size());
        assertFalse(page.json.path("nextCursor").isNull());
        String cursor = URLEncoder.encode(page.json.path("nextCursor").asText(), StandardCharsets.UTF_8);
        HttpResult next = exchange("GET", "/api/v1/orders?limit=1&cursor=" + cursor, null, buyer, null);
        assertEquals(200, next.status, next.body);
        assertEquals(1, next.json.path("items").size());
        assertNotEquals(page.json.path("items").get(0).path("orderId").asText(), next.json.path("items").get(0).path("orderId").asText());
        assertError(exchange("GET", "/api/v1/orders?cursor=", null, buyer, null), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(exchange("GET", "/api/v1/seller/orders?cursor=" + cursor, null, seller, null), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        cancel(buyer, secondOrderId, key());
        assertEquals(7, remaining(OFFER));
    }

    @Test
    @Order(2)
    void rejectedDraftsDoNotWrite() throws Exception {
        String conflictKey = key();
        HttpResult kept = createDraft(buyer, OFFER, "dinner", 2, conflictKey);
        assertEquals(200, kept.status, kept.body);
        assertError(createDraft(buyer, OFFER, "dinner", 1, conflictKey), 409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertEquals(kept.json.path("draftId").asText(), createDraft(buyer, OFFER, "dinner", 2, conflictKey).json.path("draftId").asText());
        assertEquals(1, count("SELECT count(*) FROM board.order_draft WHERE request_key = ?", conflictKey));

        HttpResult first = createDraft(buyer, OFFER, "dinner", 1, key());
        HttpResult secondDraft = createDraft(buyer, OFFER, "lunch", 1, key());
        String shared = key();
        HttpResult submitted = confirm(buyer, UUID.fromString(first.json.path("draftId").asText()), shared);
        assertEquals(200, submitted.status, submitted.body);
        assertEquals(6, remaining(OFFER));
        assertError(confirm(buyer, UUID.fromString(secondDraft.json.path("draftId").asText()), shared),
                409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertEquals(1, ordersOf(UUID.fromString(first.json.path("draftId").asText())));
        assertEquals(0, ordersOf(UUID.fromString(secondDraft.json.path("draftId").asText())));
        assertEquals(6, remaining(OFFER));
        cancel(buyer, UUID.fromString(submitted.json.path("orderId").asText()), key());
        assertEquals(7, remaining(OFFER));

        assertError(exchange("POST", "/api/v1/order-drafts", draftBody(OFFER, "dinner", 1), buyer, null),
                400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(createDraft(buyer, OFFER, "dinner", 0, key()), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(createDraft(buyer, OFFER, "breakfast", 1, key()), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(exchange("POST", "/api/v1/order-drafts", "{}", buyer, key()), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(exchange("POST", "/api/v1/order-drafts", draftBody(OFFER, "dinner", 1), null, key()),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        assertError(createDraft(pending, OFFER, "dinner", 1, key()), 403, "MEMBER_PENDING", "住宅申请待审核");
        assertError(createDraft(revoked, OFFER, "dinner", 1, key()), 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertError(createDraft(seller, OFFER, "dinner", 1, key()), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(createDraft(buyer, FOREIGN, "dinner", 1, key()), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(createDraft(buyer, UUID.randomUUID(), "dinner", 1, key()), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(createDraft(buyer, PAST, "dinner", 1, key()), 410, "CUTOFF_REACHED", "餐食已截单");
        assertError(createDraft(buyer, CLOSED, "dinner", 1, key()), 409, "TERMS_CHANGED", "请重新核对报价");
        assertError(createDraft(buyer, DISABLED, "dinner", 1, key()), 409, "TERMS_CHANGED", "请重新核对报价");
        assertError(exchange("GET", "/api/v1/orders?status=NOPE", null, buyer, null), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(exchange("GET", "/api/v1/orders?limit=0", null, buyer, null), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(exchange("GET", "/api/v1/orders/not-a-uuid", null, buyer, null), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(exchange("GET", "/api/v1/orders", null, pending, null), 403, "MEMBER_PENDING", "住宅申请待审核");

        String stockKey = key();
        HttpResult sold = createDraft(buyer, SOLDOUT, "dinner", 1, key());
        assertEquals(200, sold.status, sold.body);
        assertEquals(0, remaining(SOLDOUT));
        assertError(confirm(buyer, UUID.fromString(sold.json.path("draftId").asText()), stockKey),
                409, "OUT_OF_STOCK", "餐食剩余份数不足");
        assertEquals(0, idempotency(stockKey));
        assertEquals(0, ordersOf(UUID.fromString(sold.json.path("draftId").asText())));
        assertEquals(0, remaining(SOLDOUT));
        assertEquals(7, remaining(OFFER));
    }

    @Test
    @Order(3)
    void priceChangeTakeDownAndVersionConflict() throws Exception {
        HttpResult current = exchange("GET", "/api/v1/offers/" + OFFER, null, buyer, null);
        assertEquals(200, current.status, current.body);
        assertEquals(7, current.json.path("remainingQty").asInt());
        assertEquals(1800, current.json.path("unitPriceFen").asInt());
        assertError(exchange("GET", "/api/v1/offers/" + OFFER, null, null, null), 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        assertError(exchange("GET", "/api/v1/offers/" + OFFER, null, pending, null), 403, "MEMBER_PENDING", "住宅申请待审核");
        assertError(exchange("GET", "/api/v1/offers/" + OFFER, null, other, null), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertError(exchange("GET", "/api/v1/offers/" + FOREIGN, null, buyer, null), 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");

        HttpResult draft = createDraft(buyer, OFFER, "dinner", 1, key());
        assertEquals(200, draft.status, draft.body);
        UUID draftId = UUID.fromString(draft.json.path("draftId").asText());
        long version = current.json.path("termsVersion").asLong();
        HttpResult repriced = exchange("PATCH", "/api/v1/offers/" + OFFER, terms(current.json, false, 1900, version), seller, null);
        assertEquals(200, repriced.status, repriced.body);
        assertEquals(1900, repriced.json.path("unitPriceFen").asInt());
        assertEquals(version + 1, repriced.json.path("termsVersion").asLong());
        assertEquals(7, repriced.json.path("remainingQty").asInt());
        String confirmKey = key();
        assertError(confirm(buyer, draftId, confirmKey), 409, "TERMS_CHANGED", "请重新核对报价");
        assertEquals(0, idempotency(confirmKey));
        assertEquals(0, ordersOf(draftId));
        assertEquals(7, remaining(OFFER));

        HttpResult restored = exchange("PATCH", "/api/v1/offers/" + OFFER,
                terms(repriced.json, true, 1800, repriced.json.path("termsVersion").asLong()), seller, null);
        assertEquals(200, restored.status, restored.body);
        assertEquals(1800, restored.json.path("unitPriceFen").asInt());
        assertError(exchange("PATCH", "/api/v1/offers/" + OFFER, terms(restored.json, true, 1800, version), seller, null),
                409, "VERSION_CONFLICT", "版本已经变化");
        assertError(exchange("PATCH", "/api/v1/offers/" + OFFER, terms(restored.json, true, 1800, restored.json.path("termsVersion").asLong()), buyer, null),
                404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        String invalidCutoff = terms(restored.json, true, 1800, restored.json.path("termsVersion").asLong())
                .replace(restored.json.path("cutoffAt").asText(), "2026-12-03T01:00:00+08:00");
        assertError(exchange("PATCH", "/api/v1/offers/" + OFFER, invalidCutoff, seller, null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(exchange("PATCH", "/api/v1/offers/" + OFFER,
                terms(restored.json, true, 1800, restored.json.path("termsVersion").asLong()).replace("北门取餐台", " "), seller, null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");

        HttpResult fresh = createDraft(buyer, OFFER, "dinner", 1, key());
        HttpResult hidden = exchange("PATCH", "/api/v1/offers/" + OFFER,
                terms(restored.json, false, 1800, restored.json.path("termsVersion").asLong()), seller, null);
        assertEquals(200, hidden.status, hidden.body);
        assertEquals(restored.json.path("termsVersion").asLong(), hidden.json.path("termsVersion").asLong());
        assertFalse(listed(OFFER));
        String closedKey = key();
        assertError(confirm(buyer, UUID.fromString(fresh.json.path("draftId").asText()), closedKey),
                409, "TERMS_CHANGED", "请重新核对报价");
        assertEquals(0, idempotency(closedKey));
        exchange("PATCH", "/api/v1/offers/" + OFFER,
                terms(hidden.json, true, 1800, hidden.json.path("termsVersion").asLong()), seller, null);
        assertTrue(listed(OFFER));
        assertEquals(7, remaining(OFFER));
        assertEquals(1800, count("SELECT unit_price_fen FROM board.meal_offer WHERE id = ?", OFFER));
    }

    @Test
    @Order(4)
    void bookingFlagBlocksFirstWriteOnly() throws Exception {
        UUID offerId = cloneOffer(4);
        try {
            booking(false);
            assertError(createDraft(buyer, offerId, "dinner", 1, key()), 403, "FEATURE_DISABLED", "该功能目前关闭");
            booking(true);
            HttpResult draft = createDraft(buyer, offerId, "dinner", 1, key());
            assertEquals(200, draft.status, draft.body);
            UUID draftId = UUID.fromString(draft.json.path("draftId").asText());
            booking(false);
            assertError(confirm(buyer, draftId, key()), 403, "FEATURE_DISABLED", "该功能目前关闭");
            assertEquals(4, remaining(offerId));
            booking(true);
            String confirmKey = key();
            HttpResult order = confirm(buyer, draftId, confirmKey);
            assertEquals(200, order.status, order.body);
            assertEquals(3, remaining(offerId));
            booking(false);
            HttpResult replay = confirm(buyer, draftId, confirmKey);
            assertEquals(200, replay.status, replay.body);
            assertEquals(order.json.path("orderId").asText(), replay.json.path("orderId").asText());
            assertEquals(200, exchange("GET", "/api/v1/orders/" + order.json.path("orderId").asText(), null, buyer, null).status);
            HttpResult another = createDraft(buyer, offerId, "lunch", 1, key());
            assertError(another, 403, "FEATURE_DISABLED", "该功能目前关闭");
            HttpResult done = complete(seller, UUID.fromString(order.json.path("orderId").asText()), key());
            assertEquals(200, done.status, done.body);
            assertEquals("COMPLETED", done.json.path("status").asText());
            assertEquals(3, remaining(offerId));
            assertEquals(1, events("order_completed", UUID.fromString(order.json.path("orderId").asText())));
            HttpResult history = exchange("GET", "/api/v1/orders/" + order.json.path("orderId").asText(), null, seller, null);
            JsonNode completed = history(history.json.path("history"), "COMPLETED");
            assertEquals("seller", completed.path("actorKind").asText());
            assertError(cancel(buyer, UUID.fromString(order.json.path("orderId").asText()), key()), 409, "ALREADY_FINAL", "该订单已有终态");
            HttpResult again = complete(seller, UUID.fromString(order.json.path("orderId").asText()), key());
            assertEquals(200, again.status, again.body);
            assertEquals(1, actions(UUID.fromString(order.json.path("orderId").asText()), "COMPLETED"));
            assertEquals(3, remaining(offerId));
        } finally {
            booking(true);
        }
    }

    @Test
    @Order(5)
    void lastPortionRaceDoesNotOversell() throws Exception {
        UUID offerId = cloneOffer(1);
        HttpResult left = createDraft(buyer, offerId, "dinner", 1, key());
        HttpResult right = createDraft(second, offerId, "dinner", 1, key());
        assertEquals(200, left.status, left.body);
        assertEquals(200, right.status, right.body);
        assertEquals(1, remaining(offerId));
        UUID leftDraft = UUID.fromString(left.json.path("draftId").asText());
        UUID rightDraft = UUID.fromString(right.json.path("draftId").asText());
        String leftKey = key();
        String rightKey = key();
        HttpResult[] raced = together(
                () -> confirm(buyer, leftDraft, leftKey),
                () -> confirm(second, rightDraft, rightKey));
        HttpResult won = one(raced, 200);
        HttpResult lost = one(raced, 409);
        assertEquals("OUT_OF_STOCK", lost.json.path("code").asText(), lost.body);
        assertEquals("餐食剩余份数不足", lost.json.path("message").asText());
        assertEquals(0, remaining(offerId));
        UUID orderId = UUID.fromString(won.json.path("orderId").asText());
        int submitted = ordersOf(leftDraft) + ordersOf(rightDraft);
        assertEquals(1, submitted);
        assertEquals(1, events("order_submitted", orderId));
        assertEquals(0, idempotency(raced[0].status == 409 ? leftKey : rightKey));

        String[] cancelKeys = {key(), key()};
        HttpResult[] cancelled = together(
                () -> cancel(won.json.path("draftId").asText().equals(leftDraft.toString()) ? buyer : second, orderId, cancelKeys[0]),
                () -> cancel(won.json.path("draftId").asText().equals(leftDraft.toString()) ? buyer : second, orderId, cancelKeys[1]));
        assertEquals(200, cancelled[0].status, cancelled[0].body);
        assertEquals(200, cancelled[1].status, cancelled[1].body);
        assertEquals("CANCELLED", cancelled[0].json.path("status").asText());
        assertEquals("CANCELLED", cancelled[1].json.path("status").asText());
        assertEquals(1, remaining(offerId));
        assertEquals(1, actions(orderId, "CANCELLED"));
        assertEquals(1, events("order_cancelled", orderId));
    }

    @Test
    @Order(6)
    void cancelAndCompleteAreMutuallyExclusive() throws Exception {
        UUID offerId = cloneOffer(2);
        HttpResult draft = createDraft(buyer, offerId, "dinner", 1, key());
        HttpResult order = confirm(buyer, UUID.fromString(draft.json.path("draftId").asText()), key());
        assertEquals(200, order.status, order.body);
        assertEquals(1, remaining(offerId));
        UUID orderId = UUID.fromString(order.json.path("orderId").asText());
        String cancelKey = key();
        String completeKey = key();
        HttpResult[] raced = together(
                () -> cancel(buyer, orderId, cancelKey),
                () -> complete(seller, orderId, completeKey));
        HttpResult won = one(raced, 200);
        HttpResult lost = one(raced, 409);
        assertEquals("ALREADY_FINAL", lost.json.path("code").asText(), lost.body);
        assertEquals("该订单已有终态", lost.json.path("message").asText());
        if ("CANCELLED".equals(won.json.path("status").asText())) {
            assertEquals(2, remaining(offerId));
            assertEquals(1, events("order_cancelled", orderId));
            assertEquals(0, events("order_completed", orderId));
            assertEquals(0, idempotency(completeKey));
        } else {
            assertEquals("COMPLETED", won.json.path("status").asText());
            assertEquals(1, remaining(offerId));
            assertEquals(1, events("order_completed", orderId));
            assertEquals(0, events("order_cancelled", orderId));
            assertEquals(0, idempotency(cancelKey));
        }
        assertEquals(1, actions(orderId, won.json.path("status").asText()));
    }

    @Test
    @Order(7)
    void expiredDraftAndPassedCutoffRollBack() throws Exception {
        UUID draftId = UUID.randomUUID();
        String confirmKey = key();
        insertQuotedDraft(OFFER, draftId, "2026-12-02 11:40:00+08", "2026-12-02 11:50:00+08");
        assertError(confirm(buyer, draftId, confirmKey), 410, "DRAFT_EXPIRED", "草稿已过期");
        assertEquals(0, idempotency(confirmKey));
        assertEquals(0, ordersOf(draftId));
        assertEquals(7, remaining(OFFER));

        UUID offerId = cloneOffer(3);
        jdbc().update("UPDATE board.meal_offer SET cutoff_at = TIMESTAMPTZ '2026-12-02 11:50:00+08' WHERE id = ?", offerId);
        UUID lateDraft = UUID.randomUUID();
        String lateKey = key();
        insertQuotedDraft(offerId, lateDraft, "2026-12-02 11:40:00+08", "2026-12-02 11:50:00+08");
        assertError(confirm(buyer, lateDraft, lateKey), 410, "CUTOFF_REACHED", "餐食已截单");
        assertEquals(0, idempotency(lateKey));
        assertEquals(0, ordersOf(lateDraft));
        assertEquals(3, remaining(offerId));
    }

    @Test
    @Order(8)
    void buyerRevokedWhileCancellingCannotRestock() throws Exception {
        checkRevokedTransition(true);
    }

    @Test
    @Order(9)
    void sellerRevokedWhileCompletingCannotRecordPickup() throws Exception {
        checkRevokedTransition(false);
    }

    private static void checkRevokedTransition(boolean cancelOrder) throws Exception {
        UUID offer = cloneOffer(3);
        UUID order = submitted(offer, 2);
        UUID actor = cancelOrder ? BUYER : jdbc().queryForObject(
                "SELECT seller_id FROM board.meal_order WHERE id=?", UUID.class, order);
        String requestKey = key();
        HttpResult denied = revokeWhileWaiting(actor, requestKey, () -> cancelOrder
                ? cancel(buyer, order, requestKey) : complete(seller, order, requestKey));
        assertError(denied, 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertEquals(0, idempotency(requestKey));
        assertEquals(1, remaining(offer));
        assertEquals(1, count("SELECT count(*) FROM board.meal_order WHERE id=? AND status='SUBMITTED' AND version=1", order));
        assertEquals(1, count("SELECT count(*) FROM board.order_action WHERE order_id=?", order));
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key=?", order));
    }

    @Test
    @Order(10)
    void cancellationReplayCannotReturnOrderAfterRevocation() throws Exception {
        UUID offer = cloneOffer(2);
        UUID order = submitted(offer, 2);
        String requestKey = key();
        assertEquals(200, cancel(buyer, order, requestKey).status);
        HttpResult denied = revokeWhileWaiting(BUYER, requestKey, () -> cancel(buyer, order, requestKey));
        assertError(denied, 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertEquals(2, remaining(offer));
        assertEquals(1, idempotency(requestKey));
        assertEquals(1, actions(order, "CANCELLED"));
        assertEquals(1, events("order_cancelled", order));
    }

    @Test
    @Order(11)
    void confirmationReplayAfterRevocationCannotDiscloseExistingOrder() throws Exception {
        UUID offer = cloneOffer(2);
        HttpResult draft = createDraft(buyer, offer, "dinner", 1, key());
        UUID draftId = UUID.fromString(draft.json.path("draftId").asText());
        String requestKey = key();
        assertEquals(200, confirm(buyer, draftId, requestKey).status);
        HttpResult denied = revokeWhileWaiting(BUYER, requestKey, () -> confirm(buyer, draftId, requestKey));
        assertError(denied, 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertEquals(1, remaining(offer));
        assertEquals(1, ordersOf(draftId));
        assertEquals(1, idempotency(requestKey));
    }

    @Test
    @Order(12)
    void cutoffStopsNewOrdersButConcurrentCancellationRestocksOnlyOnce() throws Exception {
        // Fixture: the last portion was submitted at 11:56. The test clock is exactly the cutoff.
        UUID offer = cloneOffer(1);
        UUID draft = UUID.randomUUID();
        UUID order = UUID.randomUUID();
        jdbc().update("UPDATE board.meal_offer SET cutoff_at=TIMESTAMPTZ '2026-12-02 12:00:00+08' WHERE id=?", offer);
        insertQuotedDraft(offer, draft, "2026-12-02 11:55:00+08", "2026-12-02 12:00:00+08");
        var repository = app.getBean(OrderRepository.class);
        var at = OffsetDateTime.parse("2026-12-02T11:56:00+08:00");
        assertTrue(repository.deduct(COMMUNITY, offer, 1));
        repository.insertOrder(COMMUNITY, order, draft, at);
        repository.insertAction(COMMUNITY, order, null, "SUBMITTED", BUYER, key(), at);
        repository.insertEvent(COMMUNITY, "order_submitted", at,
                app.getBean(TokenHasher.class).actorKey(COMMUNITY, BUYER), key(), order);
        assertEquals(0, remaining(offer));

        String cancelKey = key();
        for (var result : together(() -> cancel(buyer, order, cancelKey), () -> cancel(buyer, order, cancelKey))) {
            assertEquals(200, result.status, result.body);
            assertEquals("CANCELLED", result.json.path("status").asText());
            assertEquals(2, result.json.path("version").asInt());
        }
        assertEquals(1, idempotency(cancelKey));
        assertEquals(1, actions(order, "CANCELLED"));
        assertEquals(1, events("order_cancelled", order));
        assertEquals(1, remaining(offer));
        assertFalse(listed(offer));
        assertError(createDraft(buyer, offer, "dinner", 1, key()), 410, "CUTOFF_REACHED", "餐食已截单");
        assertEquals(1, ordersOf(draft));
    }

    @Test
    @Order(13)
    void concurrentSellerPickupReplaysOnlyForTheSameOrder() throws Exception {
        UUID offer = cloneOffer(4);
        UUID order = submitted(offer, 2);
        UUID another = submitted(offer, 1);
        String pickupKey = key();
        for (var result : together(() -> complete(seller, order, pickupKey), () -> complete(seller, order, pickupKey))) {
            assertEquals(200, result.status, result.body);
            assertEquals("COMPLETED", result.json.path("status").asText());
            assertEquals(order.toString(), result.json.path("orderId").asText());
        }
        assertError(complete(seller, another, pickupKey), 409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertEquals(1, idempotency(pickupKey));
        assertEquals(1, remaining(offer));
        assertEquals(1, actions(order, "COMPLETED"));
        assertEquals(1, events("order_completed", order));
        assertEquals(0, actions(another, "COMPLETED"));
        assertEquals(0, events("order_completed", another));
        for (String token : List.of(buyer, seller)) {
            HttpResult detail = exchange("GET", "/api/v1/orders/" + order, null, token, null);
            assertEquals(200, detail.status, detail.body);
            assertEquals("COMPLETED", detail.json.path("status").asText());
            assertEquals(3600, detail.json.path("totalFen").asInt());
            assertEquals(2, detail.json.path("history").size());
            assertEquals("SUBMITTED", detail.json.at("/history/0/status").asText());
            assertEquals("COMPLETED", detail.json.at("/history/1/status").asText());
            assertEquals("seller", detail.json.at("/history/1/actorKind").asText());
        }
    }

    @Test
    @Order(14)
    void draftReplayAfterRevocationCannotReturnTheQuote() throws Exception {
        UUID offer = cloneOffer(3);
        String requestKey = key();
        HttpResult draft = createDraft(buyer, offer, "dinner", 2, requestKey);
        assertEquals(200, draft.status, draft.body);
        HttpResult denied = revokeWhileWaiting(BUYER, requestKey,
                () -> createDraft(buyer, offer, "dinner", 2, requestKey));
        assertError(denied, 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertEquals(1, count("SELECT count(*) FROM board.order_draft WHERE offer_id=?", offer));
        assertEquals(1, events("order_draft_created", UUID.fromString(draft.json.path("draftId").asText())));
        assertEquals(3, remaining(offer));
    }

    private static UUID submitted(UUID offer, int qty) throws Exception {
        var draft = createDraft(buyer, offer, "dinner", qty, key());
        assertEquals(200, draft.status, draft.body);
        var order = confirm(buyer, UUID.fromString(draft.json.path("draftId").asText()), key());
        assertEquals(200, order.status, order.body);
        return UUID.fromString(order.json.path("orderId").asText());
    }

    // Hold the same member row lock as admin review. Wait for the HTTP transaction
    // to queue behind it before committing, so this race does not rely on timing.
    private static HttpResult revokeWhileWaiting(UUID member, String requestKey, Call request) throws Exception {
        try (var pool = Executors.newSingleThreadExecutor();
             var connection = app.getBean(DataSource.class).getConnection()) {
            connection.setAutoCommit(false);
            int pid;
            try (var lock = connection.prepareStatement(
                    "SELECT pg_backend_pid() FROM board.member WHERE id=? AND status='approved' FOR UPDATE")) {
                lock.setObject(1, member);
                try (var row = lock.executeQuery()) {
                    assertTrue(row.next());
                    pid = row.getInt(1);
                }
            }
            // Replays can block on a previously saved result instead of a new foreign key.
            for (String sql : List.of(
                    "SELECT id FROM board.idempotency_record WHERE buyer_id=? AND request_key=? FOR UPDATE",
                    "SELECT id FROM board.order_draft WHERE buyer_id=? AND request_key=? FOR UPDATE")) {
                try (var lock = connection.prepareStatement(sql)) {
                    lock.setObject(1, member);
                    lock.setString(2, requestKey);
                    lock.executeQuery().close();
                }
            }
            var result = pool.submit(request::run);
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while (count("SELECT count(*) FROM pg_stat_activity WHERE ?=ANY(pg_blocking_pids(pid))", pid) == 0) {
                assertFalse(result.isDone(), "request did not wait for the locked row");
                assertTrue(System.nanoTime() < deadline, "HTTP transaction did not reach the lock");
                Thread.sleep(10);
            }
            try (var update = connection.prepareStatement("UPDATE board.member SET status='revoked' WHERE id=?")) {
                update.setObject(1, member);
                assertEquals(1, update.executeUpdate());
            }
            connection.commit();
            return result.get(10, TimeUnit.SECONDS);
        } finally {
            jdbc().update("UPDATE board.member SET status='approved' WHERE id=? AND status='revoked'", member);
        }
    }

    private static void insertQuotedDraft(UUID offerId, UUID draftId, String createdAt, String expiresAt) {
        byte[] hash = new byte[32];
        hash[0] = 7;
        int inserted = jdbc().update("""
                INSERT INTO board.order_draft (
                    id, community_id, buyer_id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note,
                    slot, qty, unit_price_fen, terms_version, source, created_at, expires_at, request_key, request_hash)
                SELECT ?, o.community_id, ?, o.id, o.seller_id, p.title, o.service_date, o.cutoff_at, o.pickup_note,
                       'dinner', 1, o.unit_price_fen, o.terms_version, 'manual',
                       TIMESTAMPTZ '%s', TIMESTAMPTZ '%s', ?, ?
                  FROM board.meal_offer o
                  JOIN board.post p ON p.id = o.post_id
                 WHERE o.id = ?
                """.formatted(createdAt, expiresAt), draftId, BUYER, "quoted-" + draftId, hash, offerId);
        assertEquals(1, inserted);
    }

    private static UUID cloneOffer(int remaining) {
        UUID postId = UUID.randomUUID();
        UUID offerId = UUID.randomUUID();
        assertEquals(1, jdbc().update("""
                INSERT INTO board.post (id, community_id, owner_id, category, title, body, display_price_fen,
                    service_date, slots, cutoff_at, state, request_key)
                SELECT ?, o.community_id, o.seller_id, 'meal', '并发验收餐', '并发验收餐食', o.unit_price_fen,
                       o.service_date, o.slots, o.cutoff_at, 'open', ?
                  FROM board.meal_offer o
                 WHERE o.id = ?
                """, postId, "clone-" + offerId, OFFER));
        assertEquals(1, jdbc().update("""
                INSERT INTO board.meal_offer (id, community_id, post_id, seller_id, service_date, slots, cutoff_at,
                    unit_price_fen, remaining_qty, pickup_note, enabled)
                SELECT ?, community_id, ?, seller_id, service_date, slots, cutoff_at, unit_price_fen, ?, pickup_note, true
                  FROM board.meal_offer WHERE id = ?
                """, offerId, postId, remaining, OFFER));
        return offerId;
    }

    private static void booking(boolean enabled) {
        assertEquals(1, jdbc().update(
                "UPDATE board.feature_flag SET enabled = ? WHERE community_id = ? AND code = 'booking'",
                enabled, COMMUNITY));
    }

    private static boolean listed(UUID offerId) throws Exception {
        HttpResult listed = exchange("GET", "/api/v1/offers?limit=100", null, buyer, null);
        assertEquals(200, listed.status, listed.body);
        return containsOffer(listed.json.path("items"), offerId);
    }

    private static JsonNode history(JsonNode items, String status) {
        for (JsonNode item : items) {
            if (status.equals(item.path("status").asText())) {
                return item;
            }
        }
        throw new AssertionError(items.toString());
    }

    private static boolean containsOrder(JsonNode items, UUID orderId) {
        for (JsonNode item : items) {
            if (orderId.toString().equals(item.path("orderId").asText())) {
                return true;
            }
        }
        return false;
    }

    private static boolean containsOffer(JsonNode items, UUID offerId) {
        for (JsonNode item : items) {
            if (offerId.toString().equals(item.path("offerId").asText())) {
                return true;
            }
        }
        return false;
    }

    private static String terms(JsonNode offer, boolean enabled, int price, long version) {
        List<String> slots = new ArrayList<>();
        offer.path("slots").forEach(slot -> slots.add("\"" + slot.asText() + "\""));
        return "{\"termsVersion\":" + version
                + ",\"enabled\":" + enabled
                + ",\"serviceDate\":\"" + offer.path("serviceDate").asText() + "\""
                + ",\"slots\":[" + String.join(",", slots) + "]"
                + ",\"cutoffAt\":\"" + offer.path("cutoffAt").asText() + "\""
                + ",\"unitPriceFen\":" + price
                + ",\"pickupNote\":\"" + offer.path("pickupNote").asText() + "\"}";
    }

    private static HttpResult createDraft(String token, UUID offerId, String slot, int qty, String idempotencyKey) throws Exception {
        return exchange("POST", "/api/v1/order-drafts", draftBody(offerId, slot, qty), token, idempotencyKey);
    }

    private static HttpResult confirm(String token, UUID draftId, String idempotencyKey) throws Exception {
        return exchange("POST", "/api/v1/order-drafts/" + draftId + "/confirm", null, token, idempotencyKey);
    }

    private static HttpResult cancel(String token, UUID orderId, String idempotencyKey) throws Exception {
        return exchange("POST", "/api/v1/orders/" + orderId + "/cancel", null, token, idempotencyKey);
    }

    private static HttpResult complete(String token, UUID orderId, String idempotencyKey) throws Exception {
        return exchange("POST", "/api/v1/orders/" + orderId + "/complete", null, token, idempotencyKey);
    }

    private static String draftBody(UUID offerId, String slot, int qty) {
        return "{\"offerId\":\"" + offerId + "\",\"slot\":\"" + slot + "\",\"qty\":" + qty + "}";
    }

    private static HttpResult[] together(Call left, Call right) throws Exception {
        HttpResult[] results = new HttpResult[2];
        Throwable[] errors = new Throwable[2];
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        Call[] calls = {left, right};
        for (int i = 0; i < 2; i++) {
            int index = i;
            pool.submit(() -> {
                ready.countDown();
                try {
                    if (!go.await(15, TimeUnit.SECONDS)) {
                        errors[index] = new IllegalStateException("未等到并发起跑");
                        return;
                    }
                    results[index] = calls[index].run();
                } catch (Throwable ex) {
                    errors[index] = ex;
                }
            });
        }
        assertTrue(ready.await(15, TimeUnit.SECONDS));
        go.countDown();
        pool.shutdown();
        assertTrue(pool.awaitTermination(30, TimeUnit.SECONDS), "并发请求没有结束");
        for (int i = 0; i < 2; i++) {
            if (errors[i] != null) {
                throw new AssertionError("并发请求失败", errors[i]);
            }
            assertNotNull(results[i], "并发请求没有响应");
        }
        return results;
    }

    private static HttpResult one(HttpResult[] results, int status) {
        List<HttpResult> matched = new ArrayList<>();
        for (HttpResult result : results) {
            if (result.status == status) {
                matched.add(result);
            }
        }
        assertEquals(1, matched.size(), results[0].body + "\n" + results[1].body);
        return matched.get(0);
    }

    private static void assertError(HttpResult result, int status, String code, String message) {
        assertEquals(status, result.status, result.body);
        assertEquals(code, result.json.path("code").asText(), result.body);
        assertEquals(message, result.json.path("message").asText(), result.body);
        assertFalse(result.json.path("traceId").asText().isBlank(), result.body);
        assertEquals(3, result.json.size(), result.body);
    }

    private static int remaining(UUID offerId) {
        return count("SELECT remaining_qty FROM board.meal_offer WHERE id = ?", offerId);
    }

    private static int ordersOf(UUID draftId) {
        return count("SELECT count(*) FROM board.meal_order WHERE draft_id = ?", draftId);
    }

    private static int events(String name, UUID businessKey) {
        return count("SELECT count(*) FROM board.business_event WHERE name = ? AND business_key = ?", name, businessKey);
    }

    private static int actions(UUID orderId, String status) {
        return count("SELECT count(*) FROM board.order_action WHERE order_id = ? AND to_status = ?", orderId, status);
    }

    private static int idempotency(String requestKey) {
        return count("SELECT count(*) FROM board.idempotency_record WHERE request_key = ?", requestKey);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc().queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static Instant instant(JsonNode node) {
        return OffsetDateTime.parse(node.asText()).toInstant();
    }

    private static String key() {
        return "b02-" + UUID.randomUUID();
    }

    private static String persona(String name) throws Exception {
        HttpResult result = exchange("POST", "/api/v1/dev/sessions", "{\"persona\":\"" + name + "\"}", null, null);
        assertEquals(200, result.status, result.body);
        return result.json.path("accessToken").asText();
    }

    private static String sessionFor(UUID memberId) {
        String token = "member-" + memberId + "-" + UUID.randomUUID();
        byte[] hash = new TokenHasher("test-only-session-key-32b").hash(token);
        jdbc().update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at)
                SELECT community_id, identity_id, id, ?, TIMESTAMP '2020-01-01 00:00:00+00', TIMESTAMP '2099-01-01 00:00:00+00'
                  FROM board.member WHERE id = ?
                """, hash, memberId);
        return token;
    }

    private static HttpResult exchange(String method, String path, String json, String token, String idempotencyKey) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(15))
                .header("Accept", "application/json");
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        if (idempotencyKey != null) {
            builder.header("Idempotency-Key", idempotencyKey);
        }
        if ("GET".equals(method)) {
            builder.GET();
        } else if (json == null) {
            builder.method(method, HttpRequest.BodyPublishers.noBody());
        } else {
            builder.header("Content-Type", "application/json").method(method, HttpRequest.BodyPublishers.ofString(json));
        }
        HttpResponse<String> response = HTTP.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        JsonNode node = null;
        if (response.body() != null && response.body().startsWith("{")) {
            node = JSON.readTree(response.body());
        } else if (response.body() != null && response.body().startsWith("[")) {
            node = JSON.readTree(response.body());
        }
        return new HttpResult(response.statusCode(), response.body(), node);
    }

    private static String[] commonArgs() {
        return new String[]{
                "--server.port=0",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + proxy.port() + "/postgres",
                "--spring.datasource.username=postgres",
                "--spring.datasource.password=postgres"};
    }

    private static JdbcTemplate jdbc() {
        return new JdbcTemplate(app.getBean(DataSource.class));
    }

    @FunctionalInterface
    private interface Call {
        HttpResult run() throws Exception;
    }

    private record HttpResult(int status, String body, JsonNode json) {
        private HttpResult {
            body = body == null ? "" : body;
        }
    }
}
