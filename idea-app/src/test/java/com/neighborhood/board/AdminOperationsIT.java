package com.neighborhood.board;

import com.neighborhood.board.admin.AdminDemo;
import com.neighborhood.board.feature.FeatureGate;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.TokenHasher;
import com.neighborhood.board.support.TcpProxy;
import io.swagger.v3.core.util.Yaml;
import io.swagger.v3.oas.models.OpenAPI;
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
import java.math.BigDecimal;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class AdminOperationsIT {

    private static final UUID COMMUNITY = id(1);
    private static final UUID OTHER = id(2);
    private static final UUID BUYER_ID = id(101);
    private static final UUID OFFER = id(301);
    private static final UUID POST = id(201);
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    private static EmbeddedPostgres postgres;
    private static TcpProxy proxy;
    private static ConfigurableApplicationContext app;
    private static int port;
    private static String buyer;
    private static String seller;
    private static String pending;
    private static Desk superDesk;
    private static Desk opsDesk;
    private static Desk viewerDesk;

    @BeforeAll
    static void start() throws Exception {
        postgres = EmbeddedPostgres.builder().setPort(0).start();
        proxy = TcpProxy.open("127.0.0.1", postgres.getPort());
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(commonArgs());
        port = Integer.parseInt(app.getEnvironment().getProperty("local.server.port"));
        buyer = persona("approved");
        seller = persona("seller");
        pending = persona("pending");
        superDesk = login("demo-super");
        opsDesk = login("demo-ops");
        viewerDesk = login("demo-viewer");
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
    void threeRolesUseCookieAndCsrf() throws Exception {
        assertEquals("super", superDesk.me.path("role").asText());
        assertEquals("ops", opsDesk.me.path("role").asText());
        assertEquals("viewer", viewerDesk.me.path("role").asText());
        assertTrue(names(superDesk.me.path("permissions")).contains("audit.read"));
        assertFalse(names(viewerDesk.me.path("permissions")).contains("orders.read"));

        HttpResult csrf = call("GET", "/api/v1/admin/csrf", null, new Desk(), null, null);
        assertEquals(200, csrf.status, csrf.body);
        assertEquals("no-store", csrf.cacheControl);
        assertFalse(csrf.json.path("token").asText().isBlank());

        HttpResult missing = call("POST", "/api/v1/admin/session",
                "{\"username\":\"demo-super\",\"password\":\"" + AdminDemo.PASSWORD + "\"}", new Desk(), null, null);
        assertError(missing, 403, "CSRF_INVALID", "请重新获取 CSRF token");
        HttpResult badPassword = sendLogin("demo-super", "wrong-password");
        assertError(badPassword, 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");

        HttpResult metrics = call("GET", "/api/v1/admin/metrics", null, viewerDesk, null, null);
        assertEquals(200, metrics.status, metrics.body);
        assertEquals("Asia/Shanghai", metrics.json.path("timezone").asText());
        assertError(call("GET", "/api/v1/admin/orders", null, viewerDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(call("GET", "/api/v1/admin/accounts", null, opsDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        HttpResult roles = call("GET", "/api/v1/admin/roles?limit=2", null, superDesk, null, null);
        assertEquals(200, roles.status, roles.body);
        assertEquals(2, roles.json.path("items").size());
        assertEquals("超级管理员", roles.json.path("items").get(0).path("label").asText());
        String cursor = url(roles.json.path("nextCursor").asText());
        HttpResult rest = call("GET", "/api/v1/admin/roles?limit=2&cursor=" + cursor, null, superDesk, null, null);
        assertEquals(200, rest.status, rest.body);
        assertEquals(1, rest.json.path("items").size());
        assertTrue(rest.json.path("nextCursor").isNull());
        assertError(call("GET", "/api/v1/admin/roles", null, opsDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(call("GET", "/api/v1/admin/accounts?cursor=", null, superDesk, null, null),
                400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");

        Desk doomed = login("demo-viewer");
        HttpResult gone = call("DELETE", "/api/v1/admin/session", null, doomed, null, null);
        assertEquals(204, gone.status, gone.body);
        assertError(call("GET", "/api/v1/admin/session", null, doomed, null, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
    }

    @Test
    @Order(2)
    void metricsReconcileDraftsOrdersAndEvents() throws Exception {
        seedMetrics();
        HttpResult metrics = call("GET", "/api/v1/admin/metrics?from=2026-12-01&to=2026-12-03", null, viewerDesk, null, null);
        assertEquals(200, metrics.status, metrics.body);
        assertEquals("2026-12-02T12:00:00+08:00", metrics.json.path("asOf").asText());
        assertEquals(1, metrics.json.path("submittedOrders").asInt());
        assertEquals(2, metrics.json.path("submittedQty").asInt());
        assertEquals(2, metrics.json.path("createdDrafts").asInt());
        assertEquals(1, metrics.json.path("convertedDrafts").asInt());
        assertRate(metrics.json.path("draftConversion"), "0.5");
        assertEquals(1, metrics.json.path("pendingMembers").asInt());
        assertEquals(2, metrics.json.path("daily").size());
        JsonNode quiet = day(metrics.json.path("daily"), "2026-12-01");
        assertEquals(0, quiet.path("submittedOrders").asInt());
        JsonNode busy = day(metrics.json.path("daily"), "2026-12-02");
        assertEquals(1, busy.path("submittedOrders").asInt());
        assertEquals(2, busy.path("submittedQty").asInt());
        assertRate(source(metrics.json, "manual").path("share"), "1");
        assertRate(source(metrics.json, "agent").path("share"), "0");

        HttpResult events = call("GET", "/api/v1/admin/metrics/events?from=2026-12-01&to=2026-12-03", null, viewerDesk, null, null);
        assertEquals(200, events.status, events.body);
        JsonNode empty = day(events.json.path("daily"), "2026-12-01");
        assertEquals(0, empty.path("activeMembers").asInt());
        assertTrue(empty.path("citationRate").isNull(), empty.toString());
        JsonNode active = day(events.json.path("daily"), "2026-12-02");
        assertEquals(1, active.path("activeMembers").asInt());
        assertEquals(3, active.path("ruleAnswers").asInt());
        assertEquals(2, active.path("citedRuleAnswers").asInt());
        assertRate(active.path("citationRate"), "0.6667");

        HttpResult none = call("GET", "/api/v1/admin/metrics?from=2026-12-03&to=2026-12-04", null, superDesk, null, null);
        assertEquals(0, none.json.path("createdDrafts").asInt());
        assertTrue(none.json.path("draftConversion").isNull(), none.body);
        assertEquals(1, none.json.path("pendingMembers").asInt());
        assertError(call("GET", "/api/v1/admin/metrics?from=2026-12-02", null, viewerDesk, null, null),
                400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");

        seedAsOfBoundary();
        HttpResult edge = call("GET", "/api/v1/admin/metrics?from=2026-12-01&to=2026-12-03", null, viewerDesk, null, null);
        assertEquals(200, edge.status, edge.body);
        assertEquals(2, edge.json.path("submittedOrders").asInt(), edge.body);
        assertEquals(3, edge.json.path("submittedQty").asInt(), edge.body);
        assertEquals(3, edge.json.path("createdDrafts").asInt(), edge.body);
        assertEquals(2, edge.json.path("convertedDrafts").asInt(), edge.body);
        assertRate(edge.json.path("draftConversion"), "0.6667");
        JsonNode edgeDay = day(edge.json.path("daily"), "2026-12-02");
        assertEquals(2, edgeDay.path("submittedOrders").asInt(), edge.body);
        String ledger = "/api/v1/admin/metrics/order-ledger";
        String dates = "?from=2026-12-01&to=2026-12-03";
        assertEquals(403, call("GET", ledger, null, viewerDesk, null, null).status);
        assertEquals(400, call("GET", ledger + "?from=2026-12-02", null, opsDesk, null, null).status);
        assertEquals(400, call("GET", ledger + "?source=other", null, opsDesk, null, null).status);
        var snapshot = call("GET", ledger + dates, null, opsDesk, null, null);
        assertEquals(200, snapshot.status, snapshot.body);
        assertEquals(edge.json.path("asOf"), snapshot.json.path("asOf"));
        JsonNode dailyLedger = snapshot.json.required("daily");
        assertEquals(2, dailyLedger.size());
        assertEquals(0, day(dailyLedger, "2026-12-01").required("submitted").required("fen").asLong());
        assertEquals(JSON.readTree("""
                {"day":"2026-12-02","submitted":{"orders":2,"qty":3,"fen":5400},
                 "cancelled":{"orders":1,"qty":2,"fen":3600},"completed":{"orders":0,"qty":0,"fen":0},
                 "pending":{"orders":1,"qty":1,"fen":1800}}
                """), day(dailyLedger, "2026-12-02"));
        assertEquals(dailyLedger, call("GET", ledger + dates + "&source=manual",
                null, superDesk, null, null).json.required("daily"));
        var agent = call("GET", ledger + dates + "&source=agent", null, superDesk, null, null);
        assertEquals(0, day(agent.json.required("daily"), "2026-12-02").required("submitted").required("orders").asLong());
        assertEquals(3, edgeDay.path("submittedQty").asInt(), edge.body);
        HttpResult edgeEvents = call("GET", "/api/v1/admin/metrics/events?from=2026-12-01&to=2026-12-03", null, viewerDesk, null, null);
        assertEquals(2, day(edgeEvents.json.path("daily"), "2026-12-02").path("activeMembers").asInt(), edgeEvents.body);
    }

    @Test
    @Order(3)
    void clientEventsDedupeAndRejectUnknownPosts() throws Exception {
        UUID first = UUID.randomUUID();
        UUID second = UUID.randomUUID();
        String when = "2026-12-02T11:00:00+08:00";
        HttpResult accepted = member("POST", "/api/v1/events/batch", events(event(first, "board_view", null, when)), buyer, null);
        assertEquals(200, accepted.status, accepted.body);
        assertEquals(1, accepted.json.path("accepted").asInt());
        assertEquals(0, accepted.json.path("duplicates").asInt());
        HttpResult again = member("POST", "/api/v1/events/batch", events(event(first, "board_view", null, when)), buyer, null);
        assertEquals(0, again.json.path("accepted").asInt());
        assertEquals(1, again.json.path("duplicates").asInt());
        HttpResult batch = member("POST", "/api/v1/events/batch",
                events(event(second, "board_view", null, when), event(second, "board_view", null, when)), buyer, null);
        assertEquals(1, batch.json.path("accepted").asInt());
        assertEquals(1, batch.json.path("duplicates").asInt());

        UUID missing = UUID.randomUUID();
        HttpResult badPost = member("POST", "/api/v1/events/batch", events(event(missing, "post_view", UUID.randomUUID(), when)), buyer, null);
        assertError(badPost, 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertEquals(0, count("SELECT count(*) FROM board.business_event WHERE event_id = ?", missing));
        assertError(member("POST", "/api/v1/events/batch", events(event(UUID.randomUUID(), "board_view", POST, when)), buyer, null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        HttpResult viewed = member("POST", "/api/v1/events/batch", events(event(UUID.randomUUID(), "post_view", POST, when)), buyer, null);
        assertEquals(200, viewed.status, viewed.body);
        assertEquals(1, viewed.json.path("accepted").asInt());
        assertError(member("POST", "/api/v1/events/batch", events(event(UUID.randomUUID(), "board_view", null, when)), pending, null),
                403, "MEMBER_PENDING", "住宅申请待审核");
    }

    @Test
    @Order(4)
    void adminCompleteIsIdempotentAndRacesOnce() throws Exception {
        UUID offerId = cloneOffer(4);
        Placed placed = place(offerId, "dinner", 1);
        HttpResult withoutKey = call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", superDesk, null, null);
        assertError(withoutKey, 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        Desk bare = login("demo-ops");
        bare.csrf = "not-the-token";
        assertError(call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", bare, key(), null), 403, "CSRF_INVALID", "请重新获取 CSRF token");
        assertEquals("SUBMITTED", orderStatus(placed.orderId));

        String completeKey = key();
        HttpResult done = call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", superDesk, completeKey, null);
        assertEquals(200, done.status, done.body);
        assertEquals("COMPLETED", done.json.path("status").asText());
        assertEquals("admin", historyActor(placed.orderId, "COMPLETED"));
        HttpResult replay = call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", superDesk, completeKey, null);
        assertEquals(200, replay.status, replay.body);
        assertEquals(placed.orderId.toString(), replay.json.path("orderId").asText());
        assertEquals(1, count("SELECT count(*) FROM board.order_action WHERE order_id = ? AND to_status = 'COMPLETED'", placed.orderId));
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'order_completed' AND source = 'admin'", placed.orderId));
        assertEquals(1, count("SELECT count(*) FROM board.admin_audit WHERE object_id = ? AND action = 'order.complete'", placed.orderId.toString()));
        assertError(call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":2}", superDesk, completeKey, null), 409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertEquals(3, remaining(offerId));

        UUID raced = cloneOffer(2);
        Placed open = place(raced, "lunch", 1);
        Desk ops = login("demo-ops");
        HttpResult[] results = together(
                () -> call("POST", "/api/v1/admin/orders/" + open.orderId + "/complete", "{\"version\":1}", superDesk, key(), null),
                () -> call("POST", "/api/v1/admin/orders/" + open.orderId + "/complete", "{\"version\":1}", ops, key(), null));
        assertEquals(1, countStatus(results, 200), results[0].body + "\n" + results[1].body);
        assertEquals(1, countStatus(results, 409), results[0].body + "\n" + results[1].body);
        assertEquals(1, count("SELECT count(*) FROM board.order_action WHERE order_id = ? AND to_status = 'COMPLETED'", open.orderId));
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'order_completed'", open.orderId));
        assertEquals(1, count("SELECT count(*) FROM board.admin_audit WHERE object_id = ? AND action = 'order.complete'", open.orderId.toString()));

        Placed cancelled = place(cloneOffer(3), "dinner", 1);
        HttpResult buyerCancel = member("POST", "/api/v1/orders/" + cancelled.orderId + "/cancel", null, buyer, key());
        assertEquals(200, buyerCancel.status, buyerCancel.body);
        assertError(call("POST", "/api/v1/admin/orders/" + cancelled.orderId + "/complete",
                "{\"version\":" + buyerCancel.json.path("version").asInt() + "}", opsDesk, key(), null),
                409, "ALREADY_FINAL", "该订单已有终态");
    }

    @Test
    @Order(5)
    void moderationHidesIdentityAndKeepsHistoricalReasons() throws Exception {
        UUID memberId = pendingMember("新申请", "5幢");
        String memberToken = sessionFor(memberId);
        assertError(member("GET", "/api/v1/offers", null, memberToken, null), 403, "MEMBER_PENDING", "住宅申请待审核");
        HttpResult listed = call("GET", "/api/v1/admin/members?status=pending&limit=100", null, opsDesk, null, null);
        JsonNode queued = find(listed.json.path("items"), "memberId", memberId.toString());
        assertTrue(queued.path("building").isNull(), queued.toString());
        HttpResult detail = call("GET", "/api/v1/admin/members/" + memberId, null, opsDesk, null, null);
        assertEquals("5幢", detail.json.path("building").asText());
        HttpResult approved = call("POST", "/api/v1/admin/members/" + memberId + "/review",
                "{\"decision\":\"approve\",\"version\":1}", opsDesk, key(), null);
        assertEquals(200, approved.status, approved.body);
        assertEquals("approved", approved.json.path("status").asText());
        assertEquals(200, member("GET", "/api/v1/offers?limit=1", null, memberToken, null).status);
        HttpResult revoked = call("POST", "/api/v1/admin/members/" + memberId + "/review",
                "{\"decision\":\"revoke\",\"reason\":\"不符合入住\",\"version\":" + approved.json.path("version").asInt() + "}",
                opsDesk, key(), null);
        assertEquals(200, revoked.status, revoked.body);
        assertEquals("revoked", revoked.json.path("status").asText());
        assertError(member("GET", "/api/v1/offers", null, memberToken, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        assertEquals(2, count("SELECT count(*) FROM board.admin_audit WHERE object_id = ? AND action = 'member.review'", memberId.toString()));

        UUID offerId = cloneOffer(3);
        Placed placed = place(offerId, "dinner", 1);
        UUID postId = jdbc().queryForObject("SELECT post_id FROM board.meal_offer WHERE id = ?", UUID.class, offerId);
        String offerPath = "/api/v1/offers/" + offerId;
        HttpResult visibleOffer = member("GET", offerPath, null, buyer, null);
        assertEquals(200, visibleOffer.status);
        assertFalse(visibleOffer.json.path("pickupNote").asText().isBlank());
        HttpResult pinned = call("POST", "/api/v1/admin/posts/" + postId + "/pin",
                "{\"pinned\":true,\"version\":1}", opsDesk, key(), null);
        assertEquals(200, pinned.status, pinned.body);
        assertTrue(pinned.json.path("pinned").asBoolean());
        HttpResult hidden = call("POST", "/api/v1/admin/posts/" + postId + "/hide",
                "{\"reasonCode\":\"PRIVATE_INFO\",\"reasonNote\":\"门牌\",\"version\":" + pinned.json.path("version").asInt() + "}",
                opsDesk, key(), null);
        assertEquals(200, hidden.status, hidden.body);
        assertEquals("hidden", hidden.json.path("state").asText());
        assertFalse(hidden.json.path("pinned").asBoolean());
        HttpResult unavailable = member("GET", offerPath, null, buyer, null);
        assertError(unavailable, 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertFalse(unavailable.json.has("pickupNote"));
        HttpResult retained = member("GET", "/api/v1/orders/" + placed.orderId, null, buyer, null);
        assertEquals(200, retained.status, retained.body);
        assertEquals(visibleOffer.json.path("title"), retained.json.path("title"));
        assertEquals(visibleOffer.json.path("pickupNote"), retained.json.path("pickupNote"));
        HttpResult managed = call("GET", "/api/v1/admin/posts/" + postId, null, opsDesk, null, null);
        assertEquals(200, managed.status, managed.body);
        assertEquals(offerId.toString(), managed.json.path("offer").path("offerId").asText());
        assertError(member("POST", "/api/v1/order-drafts", draft(offerId, "dinner", 1), buyer, key()),
                409, "TERMS_CHANGED", "请重新核对报价");
        HttpResult fulfilled = call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", opsDesk, key(), null);
        assertEquals(200, fulfilled.status, fulfilled.body);
        assertEquals(2, remaining(offerId));

        UUID anonymous = comment(postId, "anonymous", "不想被认出", "3号楼", "502");
        UUID visible = comment(postId, "public", "公开说说", null, null);
        HttpResult comments = call("GET", "/api/v1/admin/comments?postId=" + postId + "&limit=20", null, opsDesk, null, null);
        JsonNode masked = find(comments.json.path("items"), "commentId", anonymous.toString());
        assertEquals("匿名住户", masked.path("authorLabel").asText());
        assertFalse(masked.has("building"), masked.toString());
        assertEquals("住户甲", find(comments.json.path("items"), "commentId", visible.toString()).path("authorLabel").asText());
        HttpResult privateView = call("GET", "/api/v1/admin/comments/" + anonymous, null, opsDesk, null, null);
        assertEquals("住户甲", privateView.json.path("privateAuthor").path("nickname").asText());
        assertEquals("3号楼", privateView.json.path("privateAuthor").path("building").asText());
        assertEquals("502", privateView.json.path("privateAuthor").path("room").asText());
        HttpResult concealed = call("POST", "/api/v1/admin/comments/" + anonymous + "/hide",
                "{\"reasonCode\":\"PRIVATE_INFO\",\"version\":1}", opsDesk, key(), null);
        assertEquals(200, concealed.status, concealed.body);
        String longNote = "查".repeat(239) + "验";
        UUID noted = comment(postId, "public", "待核对", null, null);
        String notePayload = JSON.writeValueAsString(Map.of("reasonCode", "PRIVATE_INFO", "reasonNote", longNote, "version", 1));
        String hideKey = key();
        String hideUrl = "/api/v1/admin/comments/" + noted + "/hide";
        assertEquals(200, call("POST", hideUrl, notePayload, opsDesk, hideKey, null).status);
        assertEquals(200, call("POST", hideUrl, notePayload, opsDesk, hideKey, null).status);
        String auditId = jdbc().queryForObject(
                "SELECT id::text FROM board.admin_audit WHERE action = 'comment.hide' AND object_id = ?",
                String.class, anonymous.toString());
        String beforeLabel = jdbc().queryForObject("SELECT after_summary::text FROM board.admin_audit WHERE id = ?::uuid", String.class, auditId);
        assertTrue(beforeLabel.contains("涉及个人隐私"), beforeLabel);
        HttpResult dicts = call("GET", "/api/v1/admin/dictionaries/reason/items?limit=20", null, superDesk, null, null);
        JsonNode reason = find(dicts.json.path("items"), "code", "PRIVATE_INFO");
        HttpResult renamed = call("PATCH", "/api/v1/admin/dictionaries/reason/items/" + reason.path("id").asText(),
                "{\"label\":\"已改名\",\"sortOrder\":10,\"enabled\":false,\"version\":" + reason.path("version").asInt() + "}",
                superDesk, key(), null);
        assertEquals(200, renamed.status, renamed.body);
        assertFalse(renamed.json.path("enabled").asBoolean());
        assertModerationAudit("post.hide", postId, "涉及个人隐私", "门牌");
        assertModerationAudit("comment.hide", noted, "涉及个人隐私", longNote);
        assertModerationAudit("comment.hide", anonymous, "涉及个人隐私", "涉及个人隐私");
        String afterLabel = jdbc().queryForObject("SELECT after_summary::text FROM board.admin_audit WHERE id = ?::uuid", String.class, auditId);
        assertEquals(beforeLabel, afterLabel);
        assertEquals("涉及个人隐私", jdbc().queryForObject("SELECT hide_reason FROM board.comment WHERE id = ?", String.class, anonymous));
        HttpResult options = call("GET", "/api/v1/admin/form-options/reason", null, opsDesk, null, null);
        assertFalse(codes(options.json.path("items")).contains("PRIVATE_INFO"), options.body);
        assertError(call("POST", "/api/v1/admin/comments/" + visible + "/hide",
                "{\"reasonCode\":\"PRIVATE_INFO\",\"version\":1}", opsDesk, key(), null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
    }

    @Test
    @Order(6)
    void accountChangesProtectSelfAndDropOldSessions() throws Exception {
        HttpResult accounts = call("GET", "/api/v1/admin/accounts?limit=1", null, superDesk, null, null);
        assertEquals(200, accounts.status, accounts.body);
        assertFalse(accounts.json.path("nextCursor").asText().isBlank(), accounts.body);
        HttpResult page = call("GET", "/api/v1/admin/accounts?limit=100", null, superDesk, null, null);
        JsonNode self = find(page.json.path("items"), "username", "demo-super");
        assertError(call("PATCH", "/api/v1/admin/accounts/" + self.path("accountId").asText(),
                "{\"enabled\":false,\"reason\":\"停用自己\",\"version\":" + self.path("version").asInt() + "}",
                superDesk, key(), null), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertEquals(200, call("GET", "/api/v1/admin/session", null, superDesk, null, null).status);

        JsonNode ops = find(page.json.path("items"), "username", "demo-ops");
        Desk opsSession = login("demo-ops");
        HttpResult rewritten = call("PATCH", "/api/v1/admin/accounts/" + ops.path("accountId").asText(),
                "{\"role\":\"ops\",\"reason\":\"原样改写也失效\",\"version\":" + ops.path("version").asInt() + "}",
                superDesk, key(), null);
        assertEquals(200, rewritten.status, rewritten.body);
        assertError(call("GET", "/api/v1/admin/session", null, opsSession, null, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");

        HttpResult promoted = call("PATCH", "/api/v1/admin/accounts/" + ops.path("accountId").asText(),
                "{\"role\":\"super\",\"reason\":\"增补超级管理员\",\"version\":" + rewritten.json.path("version").asInt() + "}",
                superDesk, key(), null);
        assertEquals("super", promoted.json.path("role").asText());
        Desk promotedSession = login("demo-ops", opsSession);
        assertEquals(200, call("GET", "/api/v1/admin/accounts?limit=1", null, promotedSession, null, null).status);
        HttpResult restored = call("PATCH", "/api/v1/admin/accounts/" + ops.path("accountId").asText(),
                "{\"role\":\"ops\",\"reason\":\"恢复运营员\",\"version\":" + promoted.json.path("version").asInt() + "}",
                superDesk, key(), null);
        assertEquals("ops", restored.json.path("role").asText());
        assertError(call("GET", "/api/v1/admin/accounts?limit=1", null, promotedSession, null, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        opsDesk = login("demo-ops");
        assertError(call("GET", "/api/v1/admin/accounts?limit=1", null, opsDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(call("PATCH", "/api/v1/admin/accounts/" + self.path("accountId").asText(),
                "{\"role\":\"viewer\",\"reason\":\"取消最后的超级管理员\",\"version\":" + self.path("version").asInt() + "}",
                superDesk, key(), null), 422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
    }

    @Test
    @Order(7)
    void draftRetrievalRequiresWriteAccessAndAnIndexer() throws Exception {
        String path = "/api/v1/admin/knowledge/test";
        String request = """
                {"title":"取餐规则","sections":[{"section":"取餐地点","text":"北门取餐台"}],"query":"怎么取餐"}
                """;
        assertError(call("POST", path, request, viewerDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(call("POST", path, request, opsDesk, null, null),
                503, "SERVICE_UNAVAILABLE", "暂未配置知识检索服务，仍可保存草稿。");
    }

    @Test
    @Order(7)
    void flagsKnowledgePickupAndCommunityIsolation() throws Exception {
        Placed placed = place(OFFER, "lunch", 1);
        long bookingVersion = flagVersion("booking");
        HttpResult closed = call("PATCH", "/api/v1/admin/feature-flags/booking",
                flag(false, "暂停新单", bookingVersion), superDesk, key(), null);
        assertEquals(200, closed.status, closed.body);
        assertFalse(closed.json.path("enabled").asBoolean());
        assertEquals(List.of("offers.read", "chat.send"), actionsFor(buyer));
        assertTrue(actionsFor(persona("other")).contains("drafts.create"));
        assertError(member("POST", "/api/v1/order-drafts", draft(OFFER, "dinner", 1), buyer, key()),
                403, "FEATURE_DISABLED", "该功能目前关闭");
        assertEquals(200, member("GET", "/api/v1/orders/" + placed.orderId, null, buyer, null).status);
        assertEquals(200, call("POST", "/api/v1/admin/orders/" + placed.orderId + "/complete",
                "{\"version\":1}", superDesk, key(), null).status);
        call("PATCH", "/api/v1/admin/feature-flags/booking",
                flag(true, "恢复预订", closed.json.path("version").asLong()), superDesk, key(), null);

        assertTrue(actionsFor(buyer).contains("drafts.create"));
        assertFlagRoundTrip("comments");
        assertFlagRoundTrip("assistant");
        assertError(call("PATCH", "/api/v1/admin/feature-flags/nope", flag(false, "不存在", 1), superDesk, key(), null),
                400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(call("GET", "/api/v1/admin/dictionaries/nope/items", null, superDesk, null, null),
                400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertError(call("GET", "/api/v1/admin/audit?limit=5", null, opsDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");
        HttpResult audit = call("GET", "/api/v1/admin/audit?action=flag.update&limit=20", null, superDesk, null, null);
        assertEquals(200, audit.status, audit.body);
        assertTrue(audit.json.path("items").size() >= 1, audit.body);

        HttpResult created = call("POST", "/api/v1/admin/knowledge",
                "{\"title\":\"取餐规则\",\"sections\":[{\"section\":\"地点\",\"text\":\"北门取餐台\"}]}",
                superDesk, key(), null);
        assertEquals(201, created.status, created.body);
        assertEquals("draft", created.json.path("indexStatus").asText());
        UUID docId = UUID.fromString(created.json.path("docId").asText());
        long version = created.json.path("version").asLong();
        HttpResult failed = call("POST", "/api/v1/admin/knowledge/" + docId + "/publish",
                "{\"version\":" + version + "}", superDesk, key(), Map.of("X-Knowledge-Index", "fail"));
        assertEquals(202, failed.status, failed.body);
        assertEquals("failed", failed.json.path("indexStatus").asText());
        assertTrue(failed.json.path("publishedVersion").isNull(), failed.body);
        assertEquals(version, failed.json.path("version").asLong());
        String retryKey = key();
        HttpResult published = call("POST", "/api/v1/admin/knowledge/" + docId + "/retry",
                "{\"version\":" + version + "}", superDesk, retryKey, null);
        assertEquals(202, published.status, published.body);
        assertEquals("published", published.json.path("status").asText());
        assertEquals("ready", published.json.path("indexStatus").asText());
        assertEquals(1, published.json.path("publishedVersion").asInt());
        HttpResult replay = call("POST", "/api/v1/admin/knowledge/" + docId + "/retry",
                "{\"version\":" + version + "}", superDesk, retryKey, null);
        assertEquals(202, replay.status, replay.body);
        assertEquals(1, count("SELECT count(*) FROM board.admin_audit WHERE object_id = ? AND action = 'knowledge.retry'", docId.toString()));
        String retryPath = "/api/v1/admin/knowledge/" + docId + "/retry";
        String readyVersion = "{\"version\":" + published.json.path("version").asLong() + "}";
        assertError(call("POST", retryPath, readyVersion, viewerDesk, key(), null),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(call("POST", retryPath, "{\"version\":" + version + "}", superDesk, key(), null),
                409, "VERSION_CONFLICT", "版本已经变化");
        assertError(call("POST", retryPath, readyVersion, superDesk, key(), null),
                503, "SERVICE_UNAVAILABLE", "未配置智能体知识索引，无法重新同步。");
        assertEquals(published.json, call("GET", "/api/v1/admin/knowledge/" + docId, null, superDesk, null, null).json);
        HttpResult withdrawn = call("POST", "/api/v1/admin/knowledge/" + docId + "/withdraw",
                "{\"version\":" + published.json.path("version").asLong() + "}", superDesk, key(), null);
        assertEquals(200, withdrawn.status, withdrawn.body);
        assertEquals("withdrawn", withdrawn.json.path("status").asText());
        assertTrue(withdrawn.json.path("publishedVersion").isNull(), withdrawn.body);
        assertError(call("POST", "/api/v1/admin/knowledge/" + docId + "/retry",
                "{\"version\":" + withdrawn.json.path("version").asLong() + "}", superDesk, key(), null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(call("POST", "/api/v1/admin/knowledge/" + docId + "/publish",
                "{\"version\":" + withdrawn.json.path("version").asLong() + "}", superDesk, key(), null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        assertError(call("GET", "/api/v1/admin/knowledge?limit=5", null, viewerDesk, null, null),
                403, "FORBIDDEN", "缺少所需权限");

        HttpResult pickup = member("GET", "/api/v1/form-options/pickup", null, buyer, null);
        assertEquals(200, pickup.status, pickup.body);
        assertTrue(codes(pickup.json.path("items")).contains("NORTH_GATE"), pickup.body);
        JsonNode gate = find(call("GET", "/api/v1/admin/dictionaries/pickup/items?limit=20", null, superDesk, null, null).json.path("items"),
                "code", "NORTH_GATE");
        assertEquals(200, call("PATCH", "/api/v1/admin/dictionaries/pickup/items/" + gate.path("id").asText(),
                "{\"label\":\"北门取餐台\",\"sortOrder\":10,\"enabled\":false,\"version\":" + gate.path("version").asInt() + "}",
                superDesk, key(), null).status);
        HttpResult hiddenPickup = member("GET", "/api/v1/form-options/pickup", null, buyer, null);
        assertFalse(codes(hiddenPickup.json.path("items")).contains("NORTH_GATE"), hiddenPickup.body);
        assertEquals("北门取餐台", member("GET", "/api/v1/offers/" + OFFER, null, buyer, null).json.path("pickupNote").asText());

        UUID foreignAdmin = UUID.randomUUID();
        assertEquals(1, jdbc().update("""
                INSERT INTO board.admin_account (id, community_id, member_id, login_name, display_name, password_hash, role)
                SELECT ?, community_id, id, 'demo-other', nickname,
                       (SELECT password_hash FROM board.admin_account WHERE login_name = 'demo-super'), 'ops'
                  FROM board.member WHERE id = ?
                """, foreignAdmin, id(105)));
        Desk outsider = login("demo-other");
        assertEquals(OTHER.toString(), outsider.me.path("communityId").asText());
        assertError(call("GET", "/api/v1/admin/orders/" + placed.orderId, null, outsider, null, null),
                404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
    }

    @Test
    void everyPublicContractRouteHasARegisteredOperation() throws Exception {
        HttpResult spec = call("GET", "/v3/api-docs/public-admin", null, new Desk(), null, null);
        assertEquals(200, spec.status);
        try (var input = getClass().getResourceAsStream("/openapi/public-admin.yaml")) {
            assertNotNull(input);
            var design = Yaml.mapper().readValue(input, OpenAPI.class);
            design.getPaths().forEach((path, item) -> item.readOperationsMap().forEach((method, operation) -> {
                var actual = spec.json.path("paths").path(path).path(method.toString().toLowerCase(java.util.Locale.ROOT));
                assertEquals(operation.getOperationId(), actual.path("operationId").asText(""), method + " " + path);
            }));
        }
    }

    @Test
    @Order(8)
    void runtimeContractExportsB03Operations() throws Exception {
        HttpResult spec = call("GET", "/v3/api-docs/public-admin", null, new Desk(), null, null);
        assertEquals(200, spec.status, spec.body.substring(0, Math.min(180, spec.body.length())));
        Set<String> found = new HashSet<>();
        spec.json.path("paths").propertyNames().forEach(path -> {
            JsonNode item = spec.json.path("paths").path(path);
            for (String method : List.of("get", "post", "put", "patch", "delete")) {
                String operationId = item.path(method).path("operationId").asText("");
                if (!operationId.isBlank()) {
                    found.add(operationId);
                }
            }
        });
        List<String> required = List.of(
                "collectClientEvents", "getAdminCsrf", "loginAdmin", "getAdminSession", "logoutAdmin",
                "listAdminAccounts", "changeAdminAccount", "listPresetRoles", "listAdminOrders", "getAdminOrder",
                "completeAdminOrder", "listAdminMembers", "getAdminMember", "reviewMember", "listAdminPosts",
                "getAdminPost", "setPostPinned", "hidePost", "listAdminComments", "getAdminComment", "hideComment",
                "listFeatureFlags", "updateFeatureFlag", "listDictionaryItems", "createDictionaryItem",
                "updateDictionaryItem", "listAdminFormOptions", "listKnowledge", "createKnowledge", "getKnowledge",
                "editKnowledge", "publishKnowledge", "retryKnowledge", "withdrawKnowledge", "getMetrics",
                "getEventMetrics", "listAudit", "listResidentPickupOptions");
        assertEquals(38, required.size());
        for (String operationId : required) {
            assertTrue(found.contains(operationId), operationId);
        }
        JsonNode metrics = operation(spec.json, "getMetrics");
        assertTrue(metrics.path("security").toString().contains("AdminCookie"), metrics.path("security").toString());
        assertEquals("返回当前结果。", metrics.path("responses").path("200").path("description").asText());
        JsonNode complete = operation(spec.json, "completeAdminOrder");
        assertTrue(complete.path("security").toString().contains("CsrfHeader"), complete.path("security").toString());
        assertTrue(complete.path("responses").has("401"), complete.path("responses").toString());
        assertTrue(complete.path("responses").has("409"), complete.path("responses").toString());
        JsonNode events = operation(spec.json, "collectClientEvents");
        assertTrue(events.path("security").toString().contains("MemberBearer"), events.path("security").toString());
        assertTrue(events.path("responses").has("401") && events.path("responses").has("422"), events.path("responses").toString());
        JsonNode pickup = operation(spec.json, "listResidentPickupOptions");
        assertTrue(pickup.path("security").toString().contains("MemberBearer"), pickup.path("security").toString());
        assertEquals(0, operation(spec.json, "getAdminCsrf").path("security").size());
        JsonNode login = operation(spec.json, "loginAdmin");
        assertTrue(login.path("security").toString().contains("PreAuthCookie"), login.path("security").toString());
        assertEquals("apiKey", spec.json.path("components").path("securitySchemes").path("AdminCookie").path("type").asText());
        assertEquals("NB_ADMIN_SESSION", spec.json.path("components").path("securitySchemes").path("AdminCookie").path("name").asText());
        assertEquals("凭据缺失、无效、过期或账号会话失效。",
                spec.json.path("components").path("responses").path("E401").path("description").asText());
        JsonNode schemas = spec.json.path("components").path("schemas");
        for (String type : List.of("DictCreate", "DictEdit")) {
            assertEquals(240, schemas.path(type).path("properties").path("reason").path("maxLength").asInt());
            assertFalse(names(schemas.path(type).path("required")).contains("reason"));
        }
        for (String field : List.of("type", "code", "sortOrder")) {
            assertTrue(schemas.path("AuditSummary").path("properties").has(field), field);
        }
        assertFalse(spec.json.path("paths").has("/admin.html"));
        JsonNode enableOffer = operation(spec.json, "enableExistingMealOffer");
        assertTrue(enableOffer.path("security").get(0).has("MemberBearer"));
        for (String code : List.of("201", "400", "401", "403", "404", "409", "422")) {
            assertTrue(enableOffer.path("responses").has(code), code);
        }
    }

    @Test
    @Order(11)
    void dictionaryAuditKeepsSortReasonsAndLegacyReplay() throws Exception {
        String collection = "/api/v1/admin/dictionaries/pickup/items";
        String create = "{\"code\":\"ENTRY_A\",\"label\":\"A 栋门口\",\"sortOrder\":40,\"enabled\":true}";
        for (var desk : List.of(opsDesk, viewerDesk)) {
            assertEquals(403, call("GET", collection, null, desk, null, null).status);
            assertEquals(403, call("POST", collection, create, desk, key(), null).status);
        }
        String options = "/api/v1/admin/form-options/pickup";
        assertEquals(200, call("GET", options, null, opsDesk, null, null).status);
        assertEquals(403, call("GET", options, null, viewerDesk, null, null).status);
        String createKey = key();
        HttpResult created = call("POST", collection, create, superDesk, createKey, null);
        assertEquals(201, created.status, created.body);
        String id = created.json.path("id").asText();
        String item = collection + "/" + id;
        String auditPath = "/api/v1/admin/audit?objectId=" + id + "&action=";

        assertEquals(id, call("POST", collection, create, superDesk, createKey, null).json.path("id").asText());
        String createWithReason = JSON.writeValueAsString(Map.of("code", "ENTRY_A", "label", "A 栋门口",
                "sortOrder", 40, "enabled", true, "reason", "新增取餐点"));
        assertEquals(409, call("POST", collection, createWithReason, superDesk, createKey, null).status);
        String reasonCollection = collection.replace("/pickup/", "/reason/");
        String withReasonKey = key();
        HttpResult withReason = call("POST", reasonCollection, createWithReason, superDesk, withReasonKey, null);
        assertEquals(201, withReason.status, withReason.body);
        String newAuditPath = "/api/v1/admin/audit?action=dict.create&objectId=" + withReason.json.path("id").asText();
        JsonNode withReasonAudit = call("GET", newAuditPath, null, superDesk, null, null).json.path("items").get(0);
        assertEquals("新增取餐点", withReasonAudit.path("reason").asText());
        assertEquals("reason", withReasonAudit.path("afterSummary").path("type").asText());
        assertEquals(409, call("POST", collection, createWithReason, superDesk, withReasonKey, null).status);

        JsonNode creation = call("GET", auditPath + "dict.create", null, superDesk, null, null).json.path("items");
        assertEquals(1, creation.size());
        assertEquals("新增字典项", creation.get(0).path("reason").asText());
        assertEquals(0, creation.get(0).path("beforeSummary").size());
        JsonNode initial = creation.get(0).path("afterSummary");
        assertEquals("pickup", initial.path("type").asText());
        assertEquals("ENTRY_A", initial.path("code").asText());
        assertEquals(40, initial.path("sortOrder").asInt());

        String change = "{\"label\":\"A 栋门口\",\"sortOrder\":9,\"enabled\":true,\"version\":1,\"reason\":\"按楼栋顺序展示\"}";
        String changeKey = key();
        for (int i = 0; i < 2; i++) {
            assertEquals(200, call("PATCH", item, change, superDesk, changeKey, null).status);
        }
        assertEquals(409, call("PATCH", item, change.replace("按楼栋顺序展示", "另一个理由"), superDesk, changeKey, null).status);
        assertEquals(409, call("PATCH", item.replace("/pickup/", "/reason/"), change, superDesk, changeKey, null).status);
        JsonNode audit = call("GET", auditPath + "dict.update", null, superDesk, null, null).json.path("items");
        assertEquals(1, audit.size());
        assertEquals("按楼栋顺序展示", audit.get(0).path("reason").asText());
        assertEquals(initial, audit.get(0).path("beforeSummary"));
        JsonNode updated = audit.get(0).path("afterSummary");
        assertEquals(9, updated.path("sortOrder").asInt());
        assertEquals(2, updated.path("version").asInt());

        String legacy = "{\"label\":\"A 栋门口\",\"sortOrder\":10,\"enabled\":false,\"version\":2}";
        String legacyKey = key();
        assertEquals(200, call("PATCH", item, legacy, superDesk, legacyKey, null).status);
        byte[] previousHash = app.getBean(TokenHasher.class).sha256(id + "\nA 栋门口\n10\nfalse\n2");
        byte[] storedHash = jdbc().queryForObject("SELECT request_hash FROM board.idempotency_record WHERE request_key = ?",
                byte[].class, legacyKey);
        assertTrue(java.util.Arrays.equals(previousHash, storedHash));
        assertEquals(200, call("PATCH", item, legacy, superDesk, legacyKey, null).status);
        assertEquals(409, call("PATCH", item.replace("/pickup/", "/reason/"), legacy, superDesk, legacyKey, null).status);
        assertEquals(422, call("PATCH", item, change.replace("按楼栋顺序展示", "　 "), superDesk, key(), null).status);
        assertEquals(422, call("POST", collection, createWithReason.replace("新增取餐点", "长".repeat(241)),
                superDesk, key(), null).status);
    }

    private static void assertModerationAudit(String action, UUID objectId, String label, String reason) throws Exception {
        HttpResult audit = call("GET", "/api/v1/admin/audit?action=" + action + "&objectId=" + objectId,
                null, superDesk, null, null);
        assertEquals(200, audit.status, audit.body);
        JsonNode items = audit.json.path("items");
        assertEquals(1, items.size(), audit.body);
        assertEquals(label, items.get(0).path("afterSummary").path("reasonLabel").asText());
        assertEquals(reason, items.get(0).path("reason").asText());
    }

    private static JsonNode operation(JsonNode document, String operationId) {
        JsonNode[] found = new JsonNode[1];
        document.path("paths").propertyNames().forEach(path -> {
            JsonNode item = document.path("paths").path(path);
            for (String method : List.of("get", "post", "put", "patch", "delete")) {
                if (operationId.equals(item.path(method).path("operationId").asText(""))) {
                    found[0] = item.path(method);
                }
            }
        });
        assertNotNull(found[0], operationId);
        return found[0];
    }

    @Test
    @Order(10)
    void disabledAssistantTakesPrecedenceOverUnconfiguredAgent() throws Exception {
        String chat = "{\"messageId\":\"" + UUID.randomUUID() + "\",\"text\":\"怎么取餐\"}";
        int conversations = count("SELECT count(*) FROM board.chat_conversation WHERE member_id = ?", BUYER_ID);
        int turns = count("SELECT count(*) FROM board.chat_turn WHERE member_id = ?", BUYER_ID);
        int limits = count("SELECT count(*) FROM board.chat_rate WHERE member_id = ?", BUYER_ID);
        String path = "/api/v1/admin/feature-flags/assistant";
        HttpResult off = call("PATCH", path, flag(false, "暂停提问", flagVersion("assistant")), superDesk, key(), null);
        assertEquals(200, off.status, off.body);
        try {
            assertEquals(List.of("offers.read", "drafts.create"), actionsFor(buyer));
            assertError(member("POST", "/api/v1/chat/messages", chat, buyer, null),
                    403, "FEATURE_DISABLED", "该功能目前关闭");
        } finally {
            assertEquals(200, call("PATCH", path, flag(true, "恢复提问", flagVersion("assistant")), superDesk, key(), null).status);
        }
        assertError(member("POST", "/api/v1/chat/messages", chat, buyer, null),
                503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
        assertTrue(actionsFor(buyer).contains("chat.send"));
        assertEquals(conversations, count("SELECT count(*) FROM board.chat_conversation WHERE member_id = ?", BUYER_ID));
        assertEquals(turns, count("SELECT count(*) FROM board.chat_turn WHERE member_id = ?", BUYER_ID));
        assertEquals(limits, count("SELECT count(*) FROM board.chat_rate WHERE member_id = ?", BUYER_ID));
    }

    private static List<String> actionsFor(String token) throws Exception {
        HttpResult me = member("GET", "/api/v1/me", null, token, null);
        assertEquals(200, me.status, me.body);
        return me.json.path("allowedActions").valueStream().map(JsonNode::asText).toList();
    }

    private static void assertFlagRoundTrip(String code) throws Exception {
        long version = flagVersion(code);
        HttpResult off = call("PATCH", "/api/v1/admin/feature-flags/" + code, flag(false, "关闭" + code, version), superDesk, key(), null);
        assertEquals(200, off.status, off.body);
        ApiException rejected = assertThrows(ApiException.class, () -> app.getBean(FeatureGate.class).require(COMMUNITY, code));
        assertEquals("FEATURE_DISABLED", rejected.code());
        HttpResult on = call("PATCH", "/api/v1/admin/feature-flags/" + code,
                flag(true, "恢复" + code, off.json.path("version").asLong()), superDesk, key(), null);
        assertTrue(on.json.path("enabled").asBoolean(), on.body);
        app.getBean(FeatureGate.class).require(COMMUNITY, code);
    }

    private static long flagVersion(String code) throws Exception {
        HttpResult flags = call("GET", "/api/v1/admin/feature-flags?limit=10", null, superDesk, null, null);
        return find(flags.json.path("items"), "code", code).path("version").asLong();
    }

    private static String flag(boolean enabled, String reason, long version) {
        return "{\"enabled\":" + enabled + ",\"reason\":\"" + reason + "\",\"version\":" + version + "}";
    }

    private static void seedMetrics() {
        byte[] hash = new byte[32];
        hash[0] = 3;
        assertEquals(2, jdbc().update("""
                INSERT INTO board.order_draft (
                    community_id, buyer_id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note,
                    slot, qty, unit_price_fen, terms_version, source, created_at, expires_at, request_key, request_hash)
                SELECT o.community_id, ?, o.id, o.seller_id, p.title, o.service_date, o.cutoff_at, o.pickup_note,
                       'lunch', 2, o.unit_price_fen, o.terms_version, 'manual',
                       TIMESTAMPTZ '2026-12-02 11:30:00+08', TIMESTAMPTZ '2026-12-02 11:40:00+08', q.key, ?
                  FROM board.meal_offer o
                  JOIN board.post p ON p.id = o.post_id
                  CROSS JOIN (VALUES ('metrics-confirmed'), ('metrics-open')) AS q(key)
                 WHERE o.id = ?
                """, BUYER_ID, hash, OFFER));
        assertEquals(1, jdbc().update("""
                INSERT INTO board.meal_order (
                    community_id, draft_id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                    pickup_note, slot, qty, unit_price_fen, terms_version, source, submitted_at)
                SELECT community_id, id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                       pickup_note, slot, qty, unit_price_fen, terms_version, source, TIMESTAMPTZ '2026-12-02 11:31:00+08'
                  FROM board.order_draft WHERE request_key = 'metrics-confirmed'
                """));
        assertEquals(1, jdbc().update("""
                UPDATE board.meal_order
                   SET status = 'CANCELLED', cancelled_at = TIMESTAMPTZ '2026-12-02 11:32:00+08'
                 WHERE draft_id = (SELECT id FROM board.order_draft WHERE request_key = 'metrics-confirmed')
                """));
        assertEquals(9, jdbc().update("""
                INSERT INTO board.business_event (
                    community_id, name, occurred_at, received_at, actor_key, source, trace_id, business_key)
                SELECT ?, name, TIMESTAMPTZ '2026-12-02 11:33:00+08', TIMESTAMPTZ '2026-12-02 11:33:00+08',
                       repeat(actor, 64), source, 'metrics', CASE WHEN keyed THEN gen_random_uuid() END
                  FROM (VALUES
                    ('a','board_view','miniapp',false),
                    ('a','board_view','miniapp',false),
                    ('a','comment_created','miniapp',true),
                    ('b','faq_answered','agent',true),
                    ('b','faq_answered','agent',true),
                    ('c','faq_unanswered','agent',true),
                    ('d','order_completed','admin',true),
                    ('e','post_view','miniapp',false),
                    ('f','agent_open','miniapp',false)) AS sample(actor, name, source, keyed)
                """, COMMUNITY));
    }

    private static void seedAsOfBoundary() {
        byte[] hash = new byte[32];
        hash[0] = 4;
        assertEquals(2, jdbc().update("""
                INSERT INTO board.order_draft (
                    community_id, buyer_id, offer_id, seller_id, title, service_date, cutoff_at, pickup_note,
                    slot, qty, unit_price_fen, terms_version, source, created_at, expires_at, request_key, request_hash)
                SELECT o.community_id, ?, o.id, o.seller_id, p.title, o.service_date, o.cutoff_at, o.pickup_note,
                       'lunch', CASE q.key WHEN 'metrics-asof' THEN 1 ELSE 5 END, o.unit_price_fen, o.terms_version,
                       'manual',
                       CASE q.key WHEN 'metrics-asof' THEN TIMESTAMPTZ '2026-12-02 12:00:00+08'
                            ELSE TIMESTAMPTZ '2026-12-02 12:00:01+08' END,
                       TIMESTAMPTZ '2026-12-02 12:10:00+08', q.key, ?
                  FROM board.meal_offer o
                  JOIN board.post p ON p.id = o.post_id
                  CROSS JOIN (VALUES ('metrics-asof'), ('metrics-after')) AS q(key)
                 WHERE o.id = ?
                """, BUYER_ID, hash, OFFER));
        assertEquals(2, jdbc().update("""
                INSERT INTO board.meal_order (
                    community_id, draft_id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                    pickup_note, slot, qty, unit_price_fen, terms_version, source, submitted_at)
                SELECT community_id, id, buyer_id, seller_id, offer_id, title, service_date, cutoff_at,
                       pickup_note, slot, qty, unit_price_fen, terms_version, source,
                       CASE request_key WHEN 'metrics-asof' THEN TIMESTAMPTZ '2026-12-02 12:00:00+08'
                            ELSE TIMESTAMPTZ '2026-12-02 12:00:01+08' END
                  FROM board.order_draft
                 WHERE request_key IN ('metrics-asof', 'metrics-after')
                """));
        assertEquals(3, jdbc().update("""
                INSERT INTO board.business_event (
                    community_id, name, occurred_at, received_at, actor_key, source, trace_id)
                SELECT ?, 'board_view', occurred_at, received_at, repeat(actor, 64), 'miniapp', 'metrics-edge'
                  FROM (VALUES
                    ('1', TIMESTAMPTZ '2026-12-02 12:00:00+08', TIMESTAMPTZ '2026-12-02 12:00:00+08'),
                    ('2', TIMESTAMPTZ '2026-12-02 12:00:01+08', TIMESTAMPTZ '2026-12-02 12:00:01+08'),
                    ('3', TIMESTAMPTZ '2026-12-02 12:00:00+08', TIMESTAMPTZ '2026-12-02 12:00:01+08'))
                    AS sample(actor, occurred_at, received_at)
                """, COMMUNITY));
    }

    private static UUID pendingMember(String nickname, String building) {
        UUID identity = UUID.randomUUID();
        UUID memberId = UUID.randomUUID();
        assertEquals(1, jdbc().update("""
                INSERT INTO board.wx_identity (id, app_id, openid_hmac)
                VALUES (?, 'admin-it', encode(sha256(convert_to(?,'UTF8')), 'hex'))
                """, identity, identity.toString()));
        assertEquals(1, jdbc().update("""
                INSERT INTO board.member (id, community_id, identity_id, nickname, building, status, source)
                VALUES (?, ?, ?, ?, ?, 'pending', 'direct')
                """, memberId, COMMUNITY, identity, nickname, building));
        return memberId;
    }

    @Test
    @Order(9)
    void residentCommentsRespectVisibilityIdempotencyAndClosedGate() throws Exception {
        UUID post = jdbc().queryForObject("""
                INSERT INTO board.post (community_id, owner_id, category, title, body, state, request_key)
                 VALUES (?, ?, 'idle','留言测试','消息','open',?) RETURNING id
                """, UUID.class, COMMUNITY, id(102), key());
        String path = "/api/v1/posts/" + post + "/comments";
        String requestKey = key();
        String payload = """
                {"visibility":"anonymous","body":"隔离留言","building":"验收栋","room":"验收房"}
                """;
        HttpResult created = member("POST", path, payload, buyer, requestKey);
        assertEquals(201, created.status, created.body);
        assertEquals("匿名住户", created.json.path("authorLabel").asText());
        assertFalse(created.body.contains("验收房"));
        UUID commentId = UUID.fromString(created.json.path("commentId").asText());
        assertEquals(created.json, member("POST", path, payload, buyer, requestKey).json);
        assertEquals(1, jdbc().queryForObject("""
                SELECT count(*) FROM board.business_event WHERE name='comment_created' AND business_key=?
                """, Integer.class, commentId));
        assertError(member("POST", path, payload.replace("验收栋", "另一栋"), buyer, requestKey),
                409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        UUID privateId = comment(post, "legacy_private", "历史私密", null, null);
        UUID strangerId = pendingMember("同区邻居", "二栋");
        String stranger = sessionFor(strangerId);
        assertEquals(403, member("GET", path, null, stranger, null).status);
        jdbc().update("UPDATE board.member SET status='approved' WHERE id=?", strangerId);
        assertFalse(member("GET", path, null, stranger, null).body.contains(privateId.toString()));
        assertTrue(member("GET", path, null, buyer, null).body.contains(privateId.toString()));
        assertTrue(member("GET", path, null, seller, null).body.contains(privateId.toString()));
        assertEquals(404, member("GET", path, null, persona("other"), null).status);
        assertEquals(403, member("GET", path, null, persona("revoked"), null).status);
        HttpResult first = member("GET", path + "?limit=1", null, seller, null);
        String cursor = first.json.path("nextCursor").asText();
        HttpResult second = member("GET", path + "?limit=1&cursor=" + cursor, null, seller, null);
        assertFalse(first.json.path("items").equals(second.json.path("items")));
        assertTrue(second.json.path("nextCursor").isNull());
        assertEquals(400, member("GET", path + "?cursor=" + cursor, null, buyer, null).status);
        assertEquals(400, member("GET", path + "?limit=101", null, buyer, null).status);
        jdbc().update("UPDATE board.feature_flag SET enabled=false WHERE community_id=? AND code='comments'", COMMUNITY);
        try {
            assertError(member("POST", path, payload, buyer, key()), 403, "FEATURE_DISABLED", "该功能目前关闭");
            assertEquals(200, member("GET", path, null, buyer, null).status);
            assertEquals(created.json, member("POST", path, payload, buyer, requestKey).json);
        } finally {
            jdbc().update("UPDATE board.feature_flag SET enabled=true WHERE community_id=? AND code='comments'", COMMUNITY);
        }
        jdbc().update("UPDATE board.comment SET hidden_at=now() WHERE id=?", commentId);
        assertEquals(404, member("POST", path, payload, buyer, requestKey).status);
        assertFalse(member("GET", path, null, buyer, null).body.contains(commentId.toString()));
        jdbc().update("UPDATE board.post SET state='closed' WHERE id=?", post);
        assertEquals(422, member("POST", path, payload, buyer, key()).status);
        jdbc().update("UPDATE board.post SET state='hidden' WHERE id=?", post);
        assertEquals(404, member("GET", path, null, buyer, null).status);
        assertEquals(404, member("POST", path, payload, buyer, key()).status);
    }

    private static UUID comment(UUID postId, String visibility, String body, String building, String room) {
        UUID commentId = UUID.randomUUID();
        assertEquals(1, jdbc().update("""
                INSERT INTO board.comment (
                    id, community_id, post_id, author_id, body, visibility, building, room, request_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, commentId, COMMUNITY, postId, BUYER_ID, body, visibility, building, room, "comment-" + commentId));
        return commentId;
    }

    private static Placed place(UUID offerId, String slot, int qty) throws Exception {
        HttpResult draft = member("POST", "/api/v1/order-drafts", draft(offerId, slot, qty), buyer, key());
        assertEquals(200, draft.status, draft.body);
        HttpResult order = member("POST", "/api/v1/order-drafts/" + draft.json.path("draftId").asText() + "/confirm",
                null, buyer, key());
        assertEquals(200, order.status, order.body);
        return new Placed(UUID.fromString(order.json.path("orderId").asText()));
    }

    private static UUID cloneOffer(int remaining) {
        UUID postId = UUID.randomUUID();
        UUID offerId = UUID.randomUUID();
        assertEquals(1, jdbc().update("""
                INSERT INTO board.post (id, community_id, owner_id, category, title, body, display_price_fen,
                    service_date, slots, cutoff_at, state, request_key)
                SELECT ?, o.community_id, o.seller_id, 'meal', '运营验收餐', '运营验收餐食', o.unit_price_fen,
                       o.service_date, o.slots, o.cutoff_at, 'open', ?
                  FROM board.meal_offer o WHERE o.id = ?
                """, postId, "clone-" + offerId, OFFER));
        assertEquals(1, jdbc().update("""
                INSERT INTO board.meal_offer (id, community_id, post_id, seller_id, service_date, slots, cutoff_at,
                    unit_price_fen, remaining_qty, pickup_note, enabled)
                SELECT ?, community_id, ?, seller_id, service_date, slots, cutoff_at, unit_price_fen, ?, pickup_note, true
                  FROM board.meal_offer WHERE id = ?
                """, offerId, postId, remaining, OFFER));
        return offerId;
    }

    private static String events(String... items) {
        return "{\"events\":[" + String.join(",", items) + "]}";
    }

    private static String event(UUID eventId, String name, UUID postId, String occurredAt) {
        return "{\"eventId\":\"" + eventId + "\",\"name\":\"" + name + "\",\"schemaVersion\":1,"
                + "\"occurredAt\":\"" + occurredAt + "\""
                + (postId == null ? "" : ",\"postId\":\"" + postId + "\"") + "}";
    }

    private static String draft(UUID offerId, String slot, int qty) {
        return "{\"offerId\":\"" + offerId + "\",\"slot\":\"" + slot + "\",\"qty\":" + qty + "}";
    }

    private static Desk login(String username) throws Exception {
        return login(username, new Desk());
    }

    private static Desk login(String username, Desk desk) throws Exception {
        HttpResult csrf = call("GET", "/api/v1/admin/csrf", null, desk, null, null);
        assertEquals(200, csrf.status, csrf.body);
        desk.csrf = csrf.json.path("token").asText();
        HttpResult logged = call("POST", "/api/v1/admin/session",
                "{\"username\":\"" + username + "\",\"password\":\"" + AdminDemo.PASSWORD + "\"}", desk, null, null);
        assertEquals(200, logged.status, logged.body);
        desk.me = logged.json;
        HttpResult rotated = call("GET", "/api/v1/admin/csrf", null, desk, null, null);
        assertEquals(200, rotated.status, rotated.body);
        desk.csrf = rotated.json.path("token").asText();
        return desk;
    }

    private static HttpResult sendLogin(String username, String password) throws Exception {
        Desk desk = new Desk();
        HttpResult csrf = call("GET", "/api/v1/admin/csrf", null, desk, null, null);
        desk.csrf = csrf.json.path("token").asText();
        return call("POST", "/api/v1/admin/session",
                "{\"username\":\"" + username + "\",\"password\":\"" + password + "\"}", desk, null, null);
    }

    private static HttpResult member(String method, String path, String json, String token, String key) throws Exception {
        return exchange(method, path, json, token, null, null, key, null);
    }

    private static HttpResult call(String method, String path, String json, Desk desk, String key, Map<String, String> headers)
            throws Exception {
        HttpResult result = exchange(method, path, json, null, desk, "GET".equals(method) ? null : desk.csrf, key, headers);
        if (result.cookie != null) {
            desk.cookie = result.cookie.isBlank() ? null : result.cookie;
        }
        return result;
    }

    private static HttpResult exchange(String method, String path, String json, String token, Desk desk, String csrf,
                                       String key, Map<String, String> headers) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(20))
                .header("Accept", "application/json");
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        if (desk != null && desk.cookie != null) {
            builder.header("Cookie", "NB_ADMIN_SESSION=" + desk.cookie);
        }
        if (csrf != null) {
            builder.header("X-CSRF-Token", csrf);
        }
        if (key != null) {
            builder.header("Idempotency-Key", key);
        }
        if (headers != null) {
            headers.forEach(builder::header);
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
        if (response.body() != null && !response.body().isBlank() && (response.body().startsWith("{") || response.body().startsWith("["))) {
            node = JSON.readTree(response.body());
        }
        String cookie = null;
        for (String line : response.headers().allValues("set-cookie")) {
            if (line.startsWith("NB_ADMIN_SESSION=")) {
                String value = line.substring("NB_ADMIN_SESSION=".length());
                int end = value.indexOf(';');
                cookie = end < 0 ? value : value.substring(0, end);
            }
        }
        String cache = response.headers().firstValue("cache-control").orElse(null);
        return new HttpResult(response.statusCode(), response.body(), node, cookie, cache);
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
        }
        return results;
    }

    private static void assertError(HttpResult result, int status, String code, String message) {
        assertEquals(status, result.status, result.body);
        assertEquals(code, result.json.path("code").asText(), result.body);
        assertEquals(message, result.json.path("message").asText(), result.body);
        assertFalse(result.json.path("traceId").asText().isBlank(), result.body);
        assertEquals(3, result.json.size(), result.body);
    }

    private static void assertRate(JsonNode node, String expected) {
        assertEquals(0, new BigDecimal(expected).compareTo(new BigDecimal(node.asText())), node.toString());
    }

    private static JsonNode day(JsonNode days, String value) {
        for (JsonNode day : days) {
            if (value.equals(day.path("day").asText())) {
                return day;
            }
        }
        throw new AssertionError(days.toString());
    }

    private static JsonNode source(JsonNode metrics, String name) {
        return find(metrics.path("sources"), "source", name);
    }

    private static JsonNode find(JsonNode items, String field, String value) {
        for (JsonNode item : items) {
            if (value.equals(item.path(field).asText())) {
                return item;
            }
        }
        throw new AssertionError(items.toString());
    }

    private static List<String> names(JsonNode items) {
        List<String> values = new ArrayList<>();
        items.forEach(item -> values.add(item.asText()));
        return values;
    }

    private static List<String> codes(JsonNode items) {
        List<String> values = new ArrayList<>();
        items.forEach(item -> values.add(item.path("code").asText()));
        return values;
    }

    private static int countStatus(HttpResult[] results, int status) {
        int count = 0;
        for (HttpResult result : results) {
            if (result.status == status) {
                count++;
            }
        }
        return count;
    }

    private static String historyActor(UUID orderId, String status) throws Exception {
        HttpResult detail = call("GET", "/api/v1/admin/orders/" + orderId, null, superDesk, null, null);
        assertEquals(200, detail.status, detail.body);
        for (JsonNode item : detail.json.path("history")) {
            if (status.equals(item.path("status").asText())) {
                return item.path("actorKind").asText();
            }
        }
        throw new AssertionError(detail.body);
    }

    private static String orderStatus(UUID orderId) {
        return jdbc().queryForObject("SELECT status FROM board.meal_order WHERE id = ?", String.class, orderId);
    }

    private static int remaining(UUID offerId) {
        return count("SELECT remaining_qty FROM board.meal_offer WHERE id = ?", offerId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc().queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static String persona(String name) throws Exception {
        HttpResult result = member("POST", "/api/v1/dev/sessions", "{\"persona\":\"" + name + "\"}", null, null);
        assertEquals(200, result.status, result.body);
        return result.json.path("accessToken").asText();
    }

    private static String sessionFor(UUID memberId) {
        String token = "member-" + memberId;
        byte[] hash = new TokenHasher("test-only-session-key-32b").hash(token);
        jdbc().update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at)
                SELECT community_id, identity_id, id, ?, TIMESTAMP '2020-01-01 00:00:00+00', TIMESTAMP '2099-01-01 00:00:00+00'
                  FROM board.member WHERE id = ?
                """, hash, memberId);
        return token;
    }

    private static String key() {
        return "b03-" + UUID.randomUUID();
    }

    private static String url(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8);
    }

    private static UUID id(int number) {
        return UUID.fromString(String.format("00000000-0000-4000-8000-%012d", number));
    }

    private static String[] commonArgs() {
        return new String[]{
                "--server.port=0",
                "--app.agent.base-url=",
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

    private static final class Desk {
        private String cookie;
        private String csrf;
        private JsonNode me;
    }

    private record Placed(UUID orderId) {
    }

    private record HttpResult(int status, String body, JsonNode json, String cookie, String cacheControl) {
        private HttpResult {
            body = body == null ? "" : body;
        }
    }
}
