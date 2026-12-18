package com.neighborhood.board;

import com.neighborhood.board.community.DevelopmentSeed;
import com.neighborhood.board.offer.OfferCursor;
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
import org.springframework.core.env.StandardEnvironment;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import javax.sql.DataSource;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.net.URLEncoder;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class BackendFoundationIT {

    private static final UUID APPROVED = UUID.fromString("00000000-0000-4000-8000-000000000101");
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();
    private static final HttpClient FOLLOW = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2))
            .followRedirects(HttpClient.Redirect.NORMAL)
            .build();

    private static EmbeddedPostgres postgres;
    private static TcpProxy proxy;
    private static ConfigurableApplicationContext app;
    private static int port;

    @BeforeAll
    static void start() throws Exception {
        postgres = EmbeddedPostgres.builder().setPort(0).start();
        proxy = TcpProxy.open("127.0.0.1", postgres.getPort());
        startApp();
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
    void migrationsApplyToPostgres() throws Exception {
        assertPackagedMigrations();
        JdbcTemplate jdbc = jdbc();
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '001'", Integer.class));
        String script = jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE version = '001'", String.class);
        assertEquals("V001__community.sql", script);
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '002'", Integer.class));
        assertEquals("V002__orders.sql", jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE version = '002'", String.class));
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '003'", Integer.class));
        assertEquals("V003__administration.sql", jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE version = '003'", String.class));
        assertEquals("V005__post_subtypes.sql", jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE success AND version = '005'", String.class));
        assertEquals("V006__conversation_ownership.sql", jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE success AND version = '006'", String.class));
        assertEquals("V007__phone_credentials.sql", jdbc.queryForObject(
                "SELECT script FROM board.flyway_schema_history WHERE success AND version = '007'", String.class));
        for (String relation : List.of(
                "board.phone_credential", "board.phone_auth_rate", "board.community", "board.wx_identity", "board.member", "board.member_session",
                "board.post", "board.post_photo", "board.comment", "board.meal_offer",
                "board.feature_flag", "board.order_draft", "board.meal_order",
                "board.order_action", "board.idempotency_record", "board.business_event",
                "board.admin_account", "board.admin_session", "board.dict_item",
                "board.knowledge_doc", "board.knowledge_version", "board.knowledge_chunk", "board.admin_audit")) {
            assertEquals(relation, jdbc.queryForObject("SELECT to_regclass('" + relation + "')::text", String.class));
        }
        assertEquals(1, jdbc.queryForObject("""
                SELECT count(*) FROM pg_proc p
                  JOIN pg_namespace n ON n.oid = p.pronamespace
                 WHERE n.nspname = 'board' AND p.proname = 'version_offer_terms'
                """, Integer.class));
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM pg_indexes WHERE schemaname = 'board' AND indexname = 'offer_available'",
                Integer.class));
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM pg_trigger WHERE tgname = 'offer_terms' AND NOT tgisinternal", Integer.class));
        assertSeedCounts(jdbc, 2, 8, 6);
        assertEquals(6, jdbc.queryForObject("SELECT count(*) FROM board.feature_flag", Integer.class));
        assertEquals(3, jdbc.queryForObject("SELECT count(*) FROM board.admin_account", Integer.class));

        app.getBean(DevelopmentSeed.class).load();
        assertSeedCounts(jdbc, 2, 8, 6);
        assertEquals(6, jdbc.queryForObject("SELECT count(*) FROM board.feature_flag", Integer.class));
        assertEquals(3, jdbc.queryForObject("SELECT count(*) FROM board.admin_account", Integer.class));

        String plan = explainOfferIndex(jdbc);
        assertTrue(plan.contains("offer_available"), plan);

        app.close();
        startApp();
        jdbc = jdbc();
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '001'", Integer.class));
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '002'", Integer.class));
        assertEquals(1, jdbc.queryForObject(
                "SELECT count(*) FROM board.flyway_schema_history WHERE success AND version = '003'", Integer.class));
        assertSeedCounts(jdbc, 2, 8, 6);
        assertEquals(6, jdbc.queryForObject("SELECT count(*) FROM board.feature_flag", Integer.class));
        assertEquals(3, jdbc.queryForObject("SELECT count(*) FROM board.admin_account", Integer.class));
    }

    @Test
    @Order(2)
    void readinessTracksDatabase() throws Exception {
        HttpResult up = get("/actuator/health/readiness", null);
        assertEquals(200, up.status, up.body);
        assertEquals("UP", up.json.path("status").asText());

        proxy.cut();
        try {
            HttpResult down = get("/actuator/health/readiness", null);
            assertEquals(503, down.status, down.body);
            assertEquals("DOWN", down.json.path("status").asText());
            assertFalse(down.body.contains("番茄"));
        } finally {
            proxy.restore();
        }

        HttpResult restored = awaitReadiness();
        assertEquals(200, restored.status, restored.body);
        assertEquals("UP", restored.json.path("status").asText());
    }

    @Test
    @Order(3)
    void approvedMemberCanListOffers() throws Exception {
        String token = session("approved");
        HttpResult page = get("/api/v1/offers", token);
        assertEquals(200, page.status, page.body);
        assertTrue(page.json.path("nextCursor").isNull(), page.body);
        assertEquals(1, page.json.path("items").size(), page.body);
        JsonNode offer = page.json.path("items").get(0);
        assertEquals("00000000-0000-4000-8000-000000000301", offer.path("offerId").asText());
        assertEquals("番茄牛腩饭", offer.path("title").asText());
        assertEquals(1800, offer.path("unitPriceFen").asInt());
        assertEquals(7, offer.path("remainingQty").asInt());
        assertEquals("2026-12-02", offer.path("serviceDate").asText());
        assertEquals(List.of("lunch", "dinner"), textValues(offer.path("slots")));
        assertTrue(offer.path("cutoffAt").asText().endsWith("+08:00"), offer.path("cutoffAt").asText());
        assertEquals("2026-12-02T14:00:00+08:00", offer.path("cutoffAt").asText());
        for (String hidden : List.of("已过截单时间的餐食", "已关闭的餐食", "外小区餐食", "已售罄的餐食", "已关闭预订的展示帖")) {
            assertFalse(page.body.contains(hidden), hidden);
        }

        HttpResult other = get("/api/v1/offers", session("other"));
        assertEquals(200, other.status, other.body);
        assertFalse(other.body.contains("番茄牛腩饭"), other.body);
        assertTrue(other.body.contains("外小区餐食"), other.body);
    }

    @Test
    @Order(4)
    void unapprovedMemberCannotListOffers() throws Exception {
        HttpResult anonymous = get("/api/v1/offers", null);
        assertEquals(401, anonymous.status, anonymous.body);
        assertEquals("UNAUTHENTICATED", anonymous.json.path("code").asText());
        assertFalse(anonymous.json.path("traceId").asText().isBlank());
        assertNoMeal(anonymous.body);

        HttpResult pending = get("/api/v1/offers", session("pending"));
        assertEquals(403, pending.status, pending.body);
        assertEquals("MEMBER_PENDING", pending.json.path("code").asText());
        assertNoMeal(pending.body);
        HttpResult pendingMe = get("/api/v1/me", session("pending"));
        assertEquals(200, pendingMe.status, pendingMe.body);
        assertEquals("pending", pendingMe.json.path("status").asText());
        assertFalse(textValues(pendingMe.json.path("allowedActions")).contains("offers.read"));

        HttpResult seededRevoked = get("/api/v1/offers", session("revoked"));
        assertEquals(403, seededRevoked.status, seededRevoked.body);
        assertEquals("MEMBER_REVOKED", seededRevoked.json.path("code").asText());
        assertNoMeal(seededRevoked.body);

        String approved = session("approved");
        assertEquals(200, get("/api/v1/offers", approved).status);
        JdbcTemplate jdbc = jdbc();
        jdbc.update("UPDATE board.member SET status = 'revoked' WHERE id = ?", APPROVED);
        try {
            HttpResult revoked = get("/api/v1/offers", approved);
            assertEquals(403, revoked.status, revoked.body);
            assertEquals("MEMBER_REVOKED", revoked.json.path("code").asText());
            assertNoMeal(revoked.body);
            HttpResult me = get("/api/v1/me", approved);
            assertEquals(200, me.status, me.body);
            assertEquals("revoked", me.json.path("status").asText());
            assertFalse(textValues(me.json.path("allowedActions")).contains("offers.read"));
        } finally {
            jdbc.update("UPDATE board.member SET status = 'approved' WHERE id = ?", APPROVED);
        }
        assertEquals(200, get("/api/v1/offers", approved).status);
    }

    @Test
    @Order(5)
    void swaggerUiAndContractMatchB01() throws Exception {
        HttpResult ui = send(FOLLOW, "/swagger-ui.html", null, null, "*/*");
        assertEquals(200, ui.status, ui.body);
        assertTrue(ui.body.contains("swagger-ui"), ui.body.substring(0, Math.min(ui.body.length(), 500)));

        HttpResult spec = get("/v3/api-docs/public-admin", null);
        assertEquals(200, spec.status, spec.body);
        assertTrue(spec.json.path("openapi").asText().startsWith("3.0."), spec.json.path("openapi").asText());
        spec.json.path("paths").propertyNames().forEach(path ->
                assertFalse(path.startsWith("/internal/"), path));
        JsonNode bearer = spec.json.path("components").path("securitySchemes").path("MemberBearer");
        assertEquals("http", bearer.path("type").asText());
        assertEquals("bearer", bearer.path("scheme").asText().toLowerCase());

        assertOperation(spec.json, "/actuator/health/readiness", "get", "readiness", false);
        assertRequired(spec.json, "/actuator/health/readiness", "get", "200", "Ready", List.of("status"));
        assertRequired(spec.json, "/actuator/health/readiness", "get", "503", "NotReady", List.of("status"));

        assertOperation(spec.json, "/api/v1/dev/sessions", "post", "createDevSession", false);
        assertRequired(spec.json, "/api/v1/dev/sessions", "post", "200", "Session",
                List.of("accessToken", "tokenType", "expiresAt"));
        assertErrorRequired(spec.json, "/api/v1/dev/sessions", "post", "400", "403", "404", "422");

        assertOperation(spec.json, "/api/v1/me", "get", "getMe", true);
        assertRequired(spec.json, "/api/v1/me", "get", "200", "Me",
                List.of("memberId", "communityId", "status", "nickname", "allowedActions"));
        assertErrorRequired(spec.json, "/api/v1/me", "get", "401");

        JsonNode offers = assertOperation(spec.json, "/api/v1/offers", "get", "listOffers", true);
        Set<String> parameters = new TreeSet<>();
        offers.path("parameters").forEach(parameter ->
                parameters.add(parameter.path("in").asText() + " " + parameter.path("name").asText()));
        assertEquals(Set.of("query serviceDate", "query slot", "query q", "query cursor", "query limit"), parameters);
        assertRequired(spec.json, "/api/v1/offers", "get", "200", "OfferPage", List.of("items", "nextCursor"));
        assertEquals(List.of(
                        "cutoffAt", "offerId", "pickupNote", "remainingQty", "serviceDate", "slots",
                        "termsVersion", "title", "unitPriceFen"),
                requiredOf(resolve(spec.json, spec.json.path("components").path("schemas").path("Offer"))));
        assertErrorRequired(spec.json, "/api/v1/offers", "get", "400", "401", "403");

        Path exported = Path.of("target", "b01-public-admin.json");
        Files.createDirectories(exported.getParent());
        Files.writeString(exported, spec.body);
        compareWithDesign(exported);

        HttpResult session = post("/api/v1/dev/sessions", "{\"persona\":\"approved\"}", null);
        assertEquals(200, session.status, session.body);
        String token = session.json.path("accessToken").asText();
        assertEquals("Bearer", session.json.path("tokenType").asText());
        assertFalse(token.isBlank());
        HttpResult me = get("/api/v1/me", token);
        assertEquals(200, me.status, me.body);
        assertEquals("approved", me.json.path("status").asText());
        assertEquals(APPROVED.toString(), me.json.path("memberId").asText());
        assertEquals("00000000-0000-4000-8000-000000000001", me.json.path("communityId").asText());
        assertTrue(textValues(me.json.path("allowedActions")).contains("offers.read"));
        HttpResult listed = get("/api/v1/offers", token);
        assertEquals(200, listed.status, listed.body);
        assertEquals("番茄牛腩饭", listed.json.path("items").get(0).path("title").asText());
        assertEquals(1800, listed.json.path("items").get(0).path("unitPriceFen").asInt());
    }

    @Test
    @Order(6)
    void productionHidesApiDocumentation() throws Exception {
        String sessionKey = "prod-it-session-key-not-default";
        String token = "prod-member-" + UUID.randomUUID();
        byte[] hash = new TokenHasher(sessionKey).hash(token);
        jdbc().update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at)
                SELECT community_id, identity_id, id, ?, TIMESTAMP '2020-01-01 00:00:00+00', TIMESTAMP '2099-01-01 00:00:00+00'
                  FROM board.member
                 WHERE id = ?
                """, hash, APPROVED);

        try (ConfigurableApplicationContext prod = new SpringApplicationBuilder(BoardApplication.class)
                .profiles("prod")
                .run(commonArgs(
                        "app.security.session-key=" + sessionKey,
                        "app.security.phone-key=",
                        "app.dev-session.enabled=false",
                        "app.seed.enabled=false",
                        "springdoc.api-docs.enabled=false",
                        "springdoc.swagger-ui.enabled=false"))) {
            int prodPort = Integer.parseInt(prod.getEnvironment().getProperty("local.server.port"));
            for (String path : List.of(
                    "/swagger-ui.html",
                    "/swagger-ui/index.html",
                    "/v3/api-docs",
                    "/v3/api-docs.yaml",
                    "/v3/api-docs/public-admin",
                    "/v3/api-docs/public-admin.yaml",
                    "/v3/api-docs/internal",
                    "/v3/api-docs/internal.yaml",
                    "/v3/api-docs/swagger-config")) {
                assertHidden(prodPort, path, null);
                assertHidden(prodPort, path, token);
            }
            HttpResult anonymous = post(prodPort, "/api/v1/dev/sessions", "{\"persona\":\"approved\"}", null);
            HttpResult authenticated = post(prodPort, "/api/v1/dev/sessions", "{\"persona\":\"approved\"}", token);
            assertNotToken(anonymous);
            assertNotToken(authenticated);
            HttpResult mobile = post(prodPort, "/api/v1/auth/phone",
                    "{\"communityCode\":\"D001\",\"phone\":\"13900001001\",\"password\":\"" +
                            UUID.randomUUID().toString().replace("-", "") + "\"}", null);
            assertEquals(503, mobile.status);
            HttpResult me = send(HTTP, prodPort, "/api/v1/me", null, token);
            assertEquals(200, me.status, me.body);
            assertEquals("approved", me.json.path("status").asText());
        }
    }

    @Test
    @Order(7)
    void defaultSeedNowAtWholeMinuteLoads() {
        OffsetDateTime wholeMinute = OffsetDateTime.parse("2026-12-02T12:00:00+08:00");
        assertEquals("2026-12-02T12:00+08:00", wholeMinute.toString());
        assertEquals("2026-12-02T12:00:00+08:00", DevelopmentSeed.formatSeedNow(wholeMinute));

        StandardEnvironment environment = new StandardEnvironment();
        assertTrue(environment.getProperty("app.seed.now", "").isBlank());
        Clock clock = Clock.fixed(wholeMinute.toInstant(), ZoneId.of("Asia/Shanghai"));
        new DevelopmentSeed(app.getBean(javax.sql.DataSource.class), environment, clock,
                app.getBean(org.springframework.security.crypto.password.PasswordEncoder.class)).load();
        assertSeedCounts(jdbc(), 2, 8, 6);
    }

    @Test
    @Order(8)
    void multilineSearchCursorPages() throws Exception {
        UUID community = UUID.fromString("00000000-0000-4000-8000-000000000001");
        UUID offerId = UUID.fromString("00000000-0000-4000-8000-000000000301");
        OffsetDateTime cutoff = OffsetDateTime.parse("2026-12-02T14:00:00+08:00");
        LocalDate day = LocalDate.parse("2026-12-02");
        for (String query : List.of("QA餐", "邻里\nQA餐")) {
            String encoded = OfferCursor.encode(day, cutoff, offerId, community, null, null, query);
            assertEquals(offerId, OfferCursor.decode(encoded, community, null, null, query).offerId());
        }

        String token = session("approved");
        HttpResult blank = get("/api/v1/offers?cursor=", token);
        assertEquals(400, blank.status, blank.body);
        assertEquals("INVALID_REQUEST", blank.json.path("code").asText());
        assertNoMeal(blank.body);

        UUID firstPost = UUID.fromString("00000000-0000-4000-8000-000000000201");
        UUID secondPost = UUID.fromString("00000000-0000-4000-8000-000000000206");
        UUID secondOffer = UUID.fromString("00000000-0000-4000-8000-000000000306");
        JdbcTemplate jdbc = jdbc();
        try {
            jdbc.update("""
                    UPDATE board.post
                       SET title = '邻里' || chr(10) || 'QA餐' || right(id::text, 3)
                     WHERE id IN (?, ?)
                    """, firstPost, secondPost);
            assertEquals(1, jdbc.update(
                    "UPDATE board.meal_offer SET enabled = true WHERE id = ? AND NOT enabled", secondOffer));
            assertTwoPages(token, "QA餐");
            assertTwoPages(token, "邻里\nQA餐");
        } finally {
            jdbc.update("UPDATE board.post SET title = '番茄牛腩饭' WHERE id = ?", firstPost);
            jdbc.update("UPDATE board.post SET title = '已关闭预订的展示帖' WHERE id = ?", secondPost);
            jdbc.update("UPDATE board.meal_offer SET enabled = false WHERE id = ?", secondOffer);
        }
    }

    private static void assertTwoPages(String token, String query) throws Exception {
        String encodedQuery = URLEncoder.encode(query, StandardCharsets.UTF_8);
        HttpResult first = get("/api/v1/offers?q=" + encodedQuery + "&limit=1", token);
        assertEquals(200, first.status, query + " " + first.body);
        assertEquals(1, first.json.path("items").size());
        assertEquals("00000000-0000-4000-8000-000000000301", first.json.path("items").get(0).path("offerId").asText());
        String cursor = first.json.path("nextCursor").asText();
        assertFalse(cursor.isBlank(), first.body);
        HttpResult second = get(
                "/api/v1/offers?q=" + encodedQuery + "&limit=1&cursor=" + URLEncoder.encode(cursor, StandardCharsets.UTF_8),
                token);
        assertEquals(200, second.status, query + " " + second.body);
        assertEquals(1, second.json.path("items").size(), second.body);
        assertEquals("00000000-0000-4000-8000-000000000306", second.json.path("items").get(0).path("offerId").asText());
        assertTrue(second.json.path("nextCursor").isNull(), second.body);
    }

    private static void assertHidden(int prodPort, String path, String token) throws Exception {
        HttpResult result = send(HTTP, prodPort, path, null, token);
        assertEquals(404, result.status, path + " -> " + result.body);
        assertFalse(result.body.contains("\"openapi\""), path);
        assertFalse(result.body.contains("SwaggerUIBundle"), path);
        assertFalse(result.body.contains("accessToken"), path);
    }

    private static void assertNotToken(HttpResult result) {
        assertEquals(404, result.status, result.body);
        assertFalse(result.body.contains("accessToken"), result.body);
    }

    private static void assertNoMeal(String body) {
        assertFalse(body.contains("番茄"));
        assertFalse(body.contains("offerId"));
        assertFalse(body.contains("unitPriceFen"));
        assertFalse(body.contains("\"items\""));
    }

    private static void assertSeedCounts(JdbcTemplate jdbc, int communities, int members, int offers) {
        assertEquals(communities, jdbc.queryForObject("SELECT count(*) FROM board.community", Integer.class));
        assertEquals(members, jdbc.queryForObject("SELECT count(*) FROM board.member", Integer.class));
        assertEquals(offers, jdbc.queryForObject("SELECT count(*) FROM board.meal_offer", Integer.class));
        assertEquals(offers, jdbc.queryForObject("SELECT count(*) FROM board.post", Integer.class));
    }

    private static String explainOfferIndex(JdbcTemplate jdbc) {
        return jdbc.execute((java.sql.Connection connection) -> {
            connection.setAutoCommit(false);
            try (var statement = connection.createStatement()) {
                statement.execute("ANALYZE board.meal_offer");
                statement.execute("SET LOCAL enable_seqscan = off");
                statement.execute("SET LOCAL enable_bitmapscan = off");
                var plan = new StringBuilder();
                try (var rs = statement.executeQuery("""
                        EXPLAIN
                        SELECT o.id
                          FROM board.meal_offer o
                         WHERE o.community_id = '00000000-0000-4000-8000-000000000001'
                           AND o.enabled
                           AND o.remaining_qty > 0
                         ORDER BY o.service_date, o.cutoff_at, o.id
                        """)) {
                    while (rs.next()) {
                        plan.append(rs.getString(1)).append('\n');
                    }
                }
                return plan.toString();
            } finally {
                connection.rollback();
            }
        });
    }

    private static void assertPackagedMigrations() throws Exception {
        try (var files = Files.list(Path.of("src/main/resources/db/migration"))) {
            List<String> names = files.map(path -> path.getFileName().toString()).sorted().toList();
            assertEquals(List.of(
                    "V001__community.sql", "V002__orders.sql", "V003__administration.sql", "V004__chat.sql",
                    "V005__post_subtypes.sql", "V006__conversation_ownership.sql",
                    "V007__phone_credentials.sql"), names);
            for (String name : names) {
                assertEquals(Files.readString(Path.of("src/test/contracts/database/migrations", name)),
                        Files.readString(Path.of("src/main/resources/db/migration", name)), name);
            }
        }
        assertEquals(
                Files.readString(Path.of("src/test/contracts/database/dev/seed.sql")),
                Files.readString(Path.of("src/main/resources/db/dev/seed.sql")));
        assertEquals(
                Files.readString(Path.of("src/test/contracts/database/dev/seed-admin.sql")),
                Files.readString(Path.of("src/main/resources/db/dev/seed-admin.sql")));
    }

    private static JsonNode assertOperation(JsonNode document, String path, String method, String operationId, boolean member) {
        JsonNode operation = document.path("paths").path(path).path(method);
        assertEquals(operationId, operation.path("operationId").asText(), path);
        JsonNode security = operation.path("security");
        assertTrue(security.isArray(), path);
        if (member) {
            assertEquals(1, security.size(), path);
            assertTrue(security.get(0).has("MemberBearer"), security.toString());
        } else {
            assertEquals(0, security.size(), security.toString());
        }
        return operation;
    }

    private static void assertRequired(JsonNode document, String path, String method, String status, String schemaName, List<String> required) {
        JsonNode responseSchema = document.path("paths").path(path).path(method)
                .path("responses").path(status).path("content").path("application/json").path("schema");
        JsonNode resolved = resolve(document, responseSchema);
        if (schemaName != null) {
            assertEquals("#/components/schemas/" + schemaName, responseSchema.path("$ref").asText(), path + " " + status);
        }
        assertEquals(new TreeSet<>(required), new TreeSet<>(requiredOf(resolved)), path + " " + status);
    }

    private static void assertErrorRequired(JsonNode document, String path, String method, String... statuses) {
        for (String status : statuses) {
            assertRequired(document, path, method, status, "Error", List.of("code", "message", "traceId"));
        }
    }

    private static List<String> requiredOf(JsonNode schema) {
        List<String> required = new ArrayList<>();
        schema.path("required").forEach(node -> required.add(node.asText()));
        required.sort(String::compareTo);
        return required;
    }

    private static JsonNode resolve(JsonNode document, JsonNode node) {
        JsonNode current = node;
        while (current.has("$ref")) {
            String ref = current.path("$ref").asText();
            assertTrue(ref.startsWith("#/"), ref);
            current = document;
            for (String key : ref.substring(2).split("/")) {
                current = current.path(key.replace("~1", "/").replace("~0", "~"));
            }
        }
        return current;
    }

    private static void compareWithDesign(Path exported) throws Exception {
        Process process = new ProcessBuilder(
                "../ai-agent/.venv/bin/python", "-B",
                "src/test/contracts/harness/verify-b01-openapi.py",
                exported.toAbsolutePath().toString())
                .redirectErrorStream(true)
                .start();
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        int code = process.waitFor();
        assertEquals(0, code, output);
        assertTrue(output.contains("B01 运行时契约匹配"), output);
    }

    private static HttpResult awaitReadiness() throws Exception {
        HttpResult latest = null;
        for (int attempt = 0; attempt < 20; attempt++) {
            latest = get("/actuator/health/readiness", null);
            if (latest.status == 200) {
                return latest;
            }
            Thread.sleep(250);
        }
        return latest;
    }

    private static String session(String persona) throws Exception {
        HttpResult result = post("/api/v1/dev/sessions", "{\"persona\":\"" + persona + "\"}", null);
        assertEquals(200, result.status, result.body);
        return result.json.path("accessToken").asText();
    }

    private static HttpResult get(String path, String token) throws Exception {
        return send(HTTP, port, path, null, token);
    }

    private static HttpResult post(String path, String json, String token) throws Exception {
        return send(HTTP, port, path, json, token);
    }

    private static HttpResult post(int targetPort, String path, String json, String token) throws Exception {
        return send(HTTP, targetPort, path, json, token);
    }

    private static HttpResult send(HttpClient client, String path, String json, String token) throws Exception {
        return send(client, port, path, json, token, "application/json");
    }

    private static HttpResult send(HttpClient client, String path, String json, String token, String accept) throws Exception {
        return send(client, port, path, json, token, accept);
    }

    private static HttpResult send(HttpClient client, int targetPort, String path, String json, String token) throws Exception {
        return send(client, targetPort, path, json, token, "application/json");
    }

    private static HttpResult send(HttpClient client, int targetPort, String path, String json, String token, String accept)
            throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + targetPort + path))
                .timeout(Duration.ofSeconds(8))
                .header("Accept", accept);
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        if (json == null) {
            builder.GET();
        } else {
            builder.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(json));
        }
        HttpResponse<String> response = client.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        JsonNode node = null;
        if (response.body() != null && response.body().startsWith("{")) {
            node = JSON.readTree(response.body());
        }
        return new HttpResult(response.statusCode(), response.body(), node);
    }

    private static void startApp() {
        app = new SpringApplicationBuilder(BoardApplication.class)
                .profiles("test")
                .run(commonArgs());
        port = Integer.parseInt(app.getEnvironment().getProperty("local.server.port"));
    }

    /** 命令行参数覆盖 application.yml。Builder.properties 只是默认值，盖不住文件里的数据源。 */
    private static String[] commonArgs(String... extra) {
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + proxy.port() + "/postgres",
                "--spring.datasource.username=postgres",
                "--spring.datasource.password=postgres"));
        for (String item : extra) {
            args.add(item.startsWith("--") ? item : "--" + item);
        }
        return args.toArray(String[]::new);
    }

    private static JdbcTemplate jdbc() {
        return new JdbcTemplate(app.getBean(DataSource.class));
    }

    private static List<String> textValues(JsonNode array) {
        List<String> values = new ArrayList<>();
        array.forEach(node -> values.add(node.asText()));
        return values;
    }

    private record HttpResult(int status, String body, JsonNode json) {
        private HttpResult {
            body = body == null ? "" : body;
        }
    }
}
