package com.neighborhood.board;

import com.neighborhood.board.admin.AdminDemo;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.security.crypto.password.PasswordEncoder;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.URLDecoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

class WechatMembershipIT {
    private static final String EXCHANGE = "/api/v1/auth/wechat";
    private static final String APPLY = "/api/v1/membership/applications";
    private static final String ME = "/api/v1/me";
    private static final String OFFERS = "/api/v1/offers";
    private static final String DRAFTS = "/api/v1/order-drafts";
    private static final String OFFER = "00000000-0000-4000-8000-000000000301";
    private static final String APP_ID = "wx-i02-test";
    private static final String SECRET = "fake-wechat-secret-for-i02";
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    private static final Map<String, String> oneTimeCodes = new ConcurrentHashMap<>();

    private static EmbeddedPostgres postgres;
    private static HttpServer wechat;
    private static ConfigurableApplicationContext app;
    private static String base;
    private static Map<String, String> desk;
    private static JdbcTemplate jdbc;

    @BeforeAll
    static void start() throws Exception {
        wechat = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        wechat.createContext("/sns/jscode2session", WechatMembershipIT::provider);
        wechat.start();
        postgres = EmbeddedPostgres.builder().setPort(0).start();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(
                "--server.port=0", "--app.agent.base-url=",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + postgres.getPort() + "/postgres",
                "--spring.datasource.username=postgres", "--spring.datasource.password=postgres",
                "--app.wechat.app-id=" + APP_ID, "--app.wechat.app-secret=" + SECRET,
                "--app.wechat.identity-hmac-key=dedicated-test-only-identity-hmac-key-32",
                "--app.wechat.code-session-url=http://127.0.0.1:" + wechat.getAddress().getPort() + "/sns/jscode2session");
        base = "http://127.0.0.1:" + app.getEnvironment().getRequiredProperty("local.server.port");
        jdbc = app.getBean(JdbcTemplate.class);
        desk = adminLogin();
    }

    @AfterAll
    static void stop() throws Exception {
        try { if (app != null) app.close(); }
        finally {
            if (wechat != null) wechat.stop(0);
            if (postgres != null) postgres.close();
        }
    }

    @Test
    void publicSwaggerPublishesBothMemberOperations() throws Exception {
        JsonNode spec = call("GET", "/v3/api-docs/public-admin", null, Map.of()).expect(200);
        JsonNode login = spec.path("paths").path(EXCHANGE).path("post");
        JsonNode apply = spec.path("paths").path(APPLY).path("post");
        assertEquals("exchangeWechatCode", login.path("operationId").asText());
        assertEquals("applyForMembership", apply.path("operationId").asText());
        assertEquals(0, login.path("security").size());
        assertTrue(apply.path("security").get(0).has("MemberBearer"));
        assertEquals(Set.of("200", "400", "401", "422", "429", "503"), login.path("responses").propertyNames());
        assertEquals(Set.of("200", "400", "401", "403", "409", "422"), apply.path("responses").propertyNames());
        for (var entry : Map.of("WechatLogin", login, "Application", apply).entrySet()) {
            assertEquals("#/components/schemas/" + entry.getKey(),
                    entry.getValue().at("/requestBody/content/application~1json/schema/$ref").asText());
            assertTrue(spec.path("components").path("schemas").has(entry.getKey()));
        }
    }

    @Test
    void mapsUpstreamErrorsAndNeverCreatesIdentityForFailedExchange() throws Exception {
        int before = count("SELECT count(*) FROM board.wx_identity");
        exchange("expired", "D001").error(401, "UNAUTHENTICATED");
        exchange("system-busy", "D001").error(503, "SERVICE_UNAVAILABLE");
        exchange("quota", "D001").error(429, "RATE_LIMITED");
        exchange("incomplete", "D001").error(503, "SERVICE_UNAVAILABLE");
        exchange(code("out-of-zone"), "missing-community").expect(422);
        exchange("", "D001").expect(422);
        call("POST", EXCHANGE, Map.of("openid", "client-field", "communityCode", "D001"), Map.of()).expect(422);
        assertEquals(before, count("SELECT count(*) FROM board.wx_identity"));
        call("POST", APPLY, application("无会话"), Map.of()).expect(401);
    }

    @Test
    void prelinkedIdentityUsesEachMembershipAndRevokesWechatAcrossCommunities() throws Exception {
        String wxA = login("prelinked-identity", "D001");
        String wxB = login("prelinked-identity", "D002");
        String memberA = apply(wxA, "共用身份甲").expect(200).path("memberId").asText();
        String phone = "13900001009";
        String old = UUID.randomUUID().toString().replace("-", "");
        String next = UUID.randomUUID().toString().replace("-", "");
        var hasher = app.getBean(TokenHasher.class);
        var encoder = app.getBean(PasswordEncoder.class);
        assertEquals(1, jdbc.update("""
                INSERT INTO board.phone_credential (identity_id,phone_hmac,password_hash)
                SELECT identity_id,?,? FROM board.member WHERE id=?::uuid
                """, hasher.phone(phone), encoder.encode(old), memberA));
        String path = "/api/v1/auth/phone";
        var a = Map.of("phone", phone, "password", old, "communityCode", "D001");
        var b = Map.of("phone", phone, "password", old, "communityCode", "D002");
        call("POST", path, b, Map.of()).error(401, "UNAUTHENTICATED");
        assertEquals("new", get(ME, wxB).expect(200).path("status").asText());
        String memberB = apply(wxB, "共用身份乙").expect(200).path("memberId").asText();
        review(memberA, 1, "approve").expect(200);
        String byPhoneA = call("POST", path, a, Map.of()).expect(200).path("accessToken").asText();
        String byPhoneB = call("POST", path, b, Map.of()).expect(200).path("accessToken").asText();
        assertEquals(memberA, get(ME, byPhoneA).expect(200).path("memberId").asText());
        assertEquals(memberB, get(ME, byPhoneB).expect(200).path("memberId").asText());
        get(OFFERS, byPhoneB).error(403, "MEMBER_PENDING");
        get(OFFERS, byPhoneA).expect(200);
        var change = Map.of("currentPassword", old, "newPassword", next);
        call("POST", "/api/v1/auth/password", change, bearer(wxB)).error(403, "PHONE_LOGIN_REQUIRED");
        call("POST", "/api/v1/auth/password", change, bearer(byPhoneA)).expect(204);
        for (String token : List.of(wxA, wxB, byPhoneA, byPhoneB)) {
            get(ME, token).error(401, "UNAUTHENTICATED");
        }
        call("POST", path, a, Map.of()).error(401, "UNAUTHENTICATED");
        call("POST", path, Map.of("phone", phone, "password", next, "communityCode", "D001"), Map.of()).expect(200);
        assertEquals(memberA, get(ME, login("prelinked-identity", "D001")).expect(200).path("memberId").asText());
    }

    @Test
    void newWechatSessionCanLogoutBeforeApplying() throws Exception {
        String token = login("logout-before-application", "D001");
        assertEquals("new", get(ME, token).expect(200).path("status").asText());
        call("POST", "/api/v1/auth/logout", null, bearer(token)).expect(204);
        get(ME, token).error(401, "UNAUTHENTICATED");
    }

    @Test
    void newApplicantCanOrderAfterAdminReviewAndOnlyWithinTheirCommunity() throws Exception {
        String resident = "original-resident";
        String token = login(resident, "D001");
        JsonNode newMe = get(ME, token).expect(200);
        assertEquals("new", newMe.path("status").asText());
        assertTrue(newMe.get("memberId").isNull());
        assertTrue(newMe.get("nickname").isNull());
        assertEquals(List.of("membership.apply"), newMe.get("allowedActions").valueStream().map(JsonNode::asText).toList());
        get(OFFERS, token).expect(403);
        draft(token).expect(403);

        call("POST", APPLY, Map.of("nickname", "张邻居", "source", "direct", "communityCode", "D002"), bearer(token)).expect(422);
        assertEquals("new", get(ME, token).expect(200).get("status").asText());
        JsonNode applicant = apply(token, "新住户甲").expect(200);
        String memberId = applicant.get("memberId").asText();
        assertEquals("pending", applicant.get("status").asText());
        assertEquals(memberId, get(ME, token).expect(200).get("memberId").asText());
        assertEquals(memberId, get(ME, login(resident, "D001")).expect(200).get("memberId").asText());
        apply(token, "不得覆盖").expect(409);
        get(OFFERS, token).error(403, "MEMBER_PENDING");
        draft(token).expect(403);

        String other = login(resident, "D002");
        assertEquals("new", get(ME, other).expect(200).get("status").asText());
        String otherId = apply(other, "另一区同一微信").expect(200).get("memberId").asText();
        assertNotEquals(memberId, otherId);
        review(otherId, 1, "approve").expect(404);
        JsonNode queue = call("GET", "/api/v1/admin/members?status=pending&limit=100", null, desk).expect(200).get("items");
        assertTrue(queue.valueStream().anyMatch(row -> row.path("memberId").asText().equals(memberId)));
        assertFalse(queue.valueStream().anyMatch(row -> row.path("memberId").asText().equals(otherId)));

        int version = review(memberId, 1, "approve").expect(200).get("version").asInt();
        assertEquals("approved", get(ME, token).expect(200).get("status").asText());
        String approvedToken = login(resident, "D001");
        assertEquals(memberId, get(ME, approvedToken).expect(200).get("memberId").asText());
        apply(approvedToken, "无效的再次申请").expect(409);
        assertTrue(get(OFFERS, approvedToken).expect(200).path("items")
                .valueStream().anyMatch(row -> row.get("offerId").asText().equals(OFFER)));
        JsonNode draft = draft(approvedToken).expect(200);
        assertEquals(3600, draft.get("totalFen").asInt());
        assertEquals(7, count("SELECT remaining_qty FROM board.meal_offer WHERE id=?::uuid", OFFER));
        assertEquals(0, count("SELECT count(*) FROM board.meal_order WHERE buyer_id=?::uuid", memberId));
        String key = UUID.randomUUID().toString();
        String confirm = DRAFTS + "/" + draft.get("draftId").asText() + "/confirm";
        var headers = Map.of("Authorization", "Bearer " + approvedToken, "Idempotency-Key", key);
        JsonNode order = call("POST", confirm, null, headers).expect(200);
        assertEquals(order.get("orderId"), call("POST", confirm, null, headers).expect(200).get("orderId"));
        assertEquals(1, count("SELECT count(*) FROM board.meal_order WHERE buyer_id=?::uuid", memberId));
        assertEquals(5, count("SELECT remaining_qty FROM board.meal_offer WHERE id=?::uuid", OFFER));
        JsonNode mine = get("/api/v1/orders?draftId=" + draft.get("draftId").asText(), approvedToken).expect(200).get("items");
        assertEquals(1, mine.size());
        assertEquals(order.get("orderId"), mine.get(0).get("orderId"));
        assertEquals("pending", get(ME, other).expect(200).get("status").asText());
        get(OFFERS, other).expect(403);

        review(memberId, version, "revoke").expect(200);
        get(OFFERS, approvedToken).expect(401);
        String relogged = login(resident, "D001");
        assertEquals("revoked", get(ME, relogged).expect(200).get("status").asText());
        get(OFFERS, relogged).error(403, "MEMBER_REVOKED");
        apply(relogged, "撤权后重申").expect(403);
    }

    @Test
    void rejectedResidentCanReapplyWithoutLosingMemberIdOrReviewHistory() throws Exception {
        String user = "reapply-resident";
        String token = login(user, "D001");
        apply(token, " ").expect(422);
        JsonNode first = apply(token, "住户乙").expect(200);
        String id = first.get("memberId").asText();
        JsonNode rejected = review(id, 1, "reject").expect(200);
        String fresh = login(user, "D001");
        assertEquals("rejected", get(ME, fresh).expect(200).get("status").asText());
        JsonNode next = call("POST", APPLY, Map.of("nickname", "更正资料", "source", "invite"), bearer(fresh)).expect(200);
        assertEquals(id, next.get("memberId").asText());
        assertEquals("pending", next.get("status").asText());
        assertEquals("更正资料", next.get("nickname").asText());
        review(id, rejected.get("version").asInt(), "approve").expect(409);
        assertEquals(1, count("SELECT count(*) FROM board.admin_audit WHERE action='member.review' AND object_id=?", id));
    }

    @Test
    void concurrentLoginsAndApplicationsConvergeOnOneIdentityAndOnePendingMember() throws Exception {
        String user = "concurrent-resident";
        int events = count("SELECT count(*) FROM board.business_event WHERE name='direct_application'");
        int identities = count("SELECT count(*) FROM board.wx_identity WHERE app_id=?", APP_ID);
        List<String> tokens = concurrent(() -> login(user, "D001"), () -> login(user, "D001"));
        assertNotEquals(tokens.get(0), tokens.get(1));
        List<Result> results = concurrent(() -> apply(tokens.get(0), "并发申请甲"), () -> apply(tokens.get(1), "并发申请乙"));
        assertEquals(List.of(200, 409), results.stream().map(Result::status).sorted().toList());
        String id = get(ME, tokens.get(0)).expect(200).get("memberId").asText();
        assertEquals(id, get(ME, tokens.get(1)).expect(200).get("memberId").asText());
        assertEquals(events + 1, count("SELECT count(*) FROM board.business_event WHERE name='direct_application'"));
        assertEquals(identities + 1, count("SELECT count(*) FROM board.wx_identity WHERE app_id=?", APP_ID));
        assertEquals(1, count("SELECT count(*) FROM board.member WHERE identity_id=(SELECT identity_id FROM board.member WHERE id=?::uuid)", id));
    }

    private static Result get(String path, String token) throws Exception {
        return call("GET", path, null, bearer(token));
    }

    private static Result exchange(String code, String community) throws Exception {
        return call("POST", EXCHANGE, Map.of("code", code, "communityCode", community), Map.of());
    }

    private static String code(String identity) {
        String code = UUID.randomUUID().toString();
        oneTimeCodes.put(code, "synthetic-openid-" + identity);
        return code;
    }

    private static String login(String identity, String community) throws Exception {
        JsonNode session = exchange(code(identity), community).expect(200);
        assertEquals(Set.of("accessToken", "tokenType", "expiresAt"), session.propertyNames());
        assertEquals("Bearer", session.get("tokenType").asText());
        OffsetDateTime.parse(session.get("expiresAt").asText());
        String token = session.get("accessToken").asText();
        assertFalse(token.isBlank());
        return token;
    }

    private static Map<String,String> bearer(String token) { return Map.of("Authorization", "Bearer " + token); }

    private static Map<String, String> application(String nickname) {
        return Map.of("nickname", nickname, "building", "1号楼", "source", "direct");
    }

    private static Result apply(String token, String nickname) throws Exception {
        return call("POST", APPLY, application(nickname), bearer(token));
    }

    private static Result draft(String token) throws Exception {
        return call("POST", DRAFTS, Map.of("offerId", OFFER, "slot", "dinner", "qty", 2),
                Map.of("Authorization", "Bearer " + token, "Idempotency-Key", UUID.randomUUID().toString()));
    }

    private static Result review(String id, int version, String decision) throws Exception {
        Map<String, String> headers = new HashMap<>(desk);
        headers.put("Idempotency-Key", UUID.randomUUID().toString());
        return call("POST", "/api/v1/admin/members/" + id + "/review",
                Map.of("version", version, "decision", decision, "reason", "测试住户资料核对"), headers);
    }

    private static Map<String, String> adminLogin() throws Exception {
        var pre = call("GET", "/api/v1/admin/csrf", null, Map.of());
        var logged = call("POST", "/api/v1/admin/session", Map.of("username", "demo-ops", "password", AdminDemo.PASSWORD),
                Map.of("Cookie", pre.cookie(), "X-CSRF-Token", pre.expect(200).get("token").asText()));
        logged.expect(200);
        var cookie = logged.cookie();
        var csrf = call("GET", "/api/v1/admin/csrf", null, Map.of("Cookie", cookie)).expect(200).get("token").asText();
        return Map.of("Cookie", cookie, "X-CSRF-Token", csrf);
    }

    private static int count(String sql, Object... parameters) {
        return jdbc.queryForObject(sql, Integer.class, parameters);
    }

    private static <T> List<T> concurrent(Callable<T> first, Callable<T> second) throws Exception {
        var gate = new CyclicBarrier(2);
        try (var executor = Executors.newFixedThreadPool(2)) {
            var a = executor.submit(() -> { gate.await(10, TimeUnit.SECONDS); return first.call(); });
            var b = executor.submit(() -> { gate.await(10, TimeUnit.SECONDS); return second.call(); });
            return List.of(a.get(20, TimeUnit.SECONDS), b.get(20, TimeUnit.SECONDS));
        }
    }

    private static void provider(HttpExchange request) throws IOException {
        try (request) {
            Map<String, String> params = new HashMap<>();
            for (String part : request.getRequestURI().getRawQuery().split("&")) {
                String[] pair = part.split("=", 2);
                if (pair.length == 2) params.put(pair[0], URLDecoder.decode(pair[1], StandardCharsets.UTF_8));
            }
            boolean validClient = "GET".equals(request.getRequestMethod()) && APP_ID.equals(params.get("appid"))
                    && SECRET.equals(params.get("secret")) && "authorization_code".equals(params.get("grant_type"));
            var code = params.getOrDefault("js_code", "");
            Map<String, Object> reply;
            if (!validClient) reply = Map.of("errcode", 40013);
            else if (code.equals("quota")) reply = Map.of("errcode", 45011);
            else if (code.equals("system-busy")) reply = Map.of("errcode", -1);
            else if (code.equals("incomplete")) reply = Map.of("openid", "synthetic-openid-without-key");
            else {
                String openid = oneTimeCodes.remove(code);
                reply = openid == null ? Map.of("errcode", 40029, "errmsg", "fake-private-provider-text")
                        : Map.of("openid", openid, "session_key", "synthetic-session-key");
            }
            byte[] body = JSON.writeValueAsBytes(reply);
            request.getResponseHeaders().set("Content-Type", "application/json");
            request.sendResponseHeaders(200, body.length);
            request.getResponseBody().write(body);
        }
    }

    private static Result call(String verb, String path, Object body, Map<String, String> headers) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(base + path)).timeout(Duration.ofSeconds(8));
        headers.forEach(request::header);
        if (body == null) request.method(verb, HttpRequest.BodyPublishers.noBody());
        else request.header("Content-Type", "application/json").method(verb,
                HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        var response = HTTP.send(request.build(), HttpResponse.BodyHandlers.ofString());
        return new Result(response.statusCode(), JSON.readTree(response.body()), response.headers());
    }

    private record Result(int status, JsonNode body, java.net.http.HttpHeaders headers) {
        JsonNode expect(int expected) {
            assertEquals(expected, status, () -> "HTTP status " + status + " (" + body.path("code").asText() + ")");
            return body;
        }
        void error(int expected, String code) {
            JsonNode error = expect(expected);
            assertEquals(code, error.path("code").asText());
            assertFalse(error.path("traceId").asText().isBlank());
            assertEquals(Set.of("code", "message", "traceId"), error.propertyNames());
            assertFalse(error.toString().contains("fake-private-provider-text"));
        }
        String cookie() { return headers.firstValue("set-cookie").orElseThrow().split(";", 2)[0]; }
    }
}
