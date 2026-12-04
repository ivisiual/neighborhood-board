package com.neighborhood.board;

import com.neighborhood.board.security.TokenHasher;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

import javax.sql.DataSource;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class OfferOpeningIT {
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String TERMS = """
            {"enabled":true,"serviceDate":"2030-04-01","slots":["lunch","dinner"],
             "cutoffAt":"2030-04-01T10:00:00+08:00","unitPriceFen":2800,"remainingQty":3,"pickupNote":"花园取餐柜"}
            """;
    private static EmbeddedPostgres pg;
    private static ConfigurableApplicationContext app;
    private static JdbcTemplate jdbc;
    private static String base, seller, buyer, other, pending;

    @BeforeAll
    static void start() throws Exception {
        pg = EmbeddedPostgres.builder().setPort(0).start();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(
                "--server.port=0", "--app.agent.base-url=",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + pg.getPort() + "/postgres",
                "--spring.datasource.username=postgres", "--spring.datasource.password=postgres");
        base = "http://127.0.0.1:" + app.getEnvironment().getProperty("local.server.port");
        jdbc = new JdbcTemplate(app.getBean(DataSource.class));
        seller = session("seller"); buyer = session("approved"); other = session("other"); pending = session("pending");
    }
    @AfterAll
    static void stop() throws Exception {
        if (app != null) app.close();
        if (pg != null) pg.close();
    }

    @Test
    void newlyOpenedOfferIsBookableAndReplaysCannotReplenishSharedStock() throws Exception {
        UUID post = mealPost();
        String url = "/api/v1/posts/" + post + "/offer";
        String key = UUID.randomUUID().toString();
        var offer = send(request(url, seller, key, TERMS), 201);
        var mapper = app.getBean(JsonMapper.class);
        var oldTerms = mapper.readValue(TERMS, LegacyTerms.class);
        var legacyHash = app.getBean(TokenHasher.class).sha256(mapper.writeValueAsString(List.of(post, oldTerms)));
        assertArrayEquals(legacyHash, jdbc.queryForObject(
                "SELECT request_hash FROM board.idempotency_record WHERE request_key=?", byte[].class, key));
        String id = offer.path("offerId").asText();
        assertEquals(2800, offer.path("unitPriceFen").asInt());
        assertEquals("花园取餐柜", offer.path("pickupNote").asText());
        assertEquals(1, offer.path("termsVersion").asInt());
        assertEquals(3, offer.path("remainingQty").asInt());
        for (String slot : List.of("lunch", "dinner")) {
            var menu = send(request("/api/v1/offers?serviceDate=2030-04-01&slot=" + slot, buyer, null, null), 200);
            assertTrue(menu.path("items").valueStream().anyMatch(item -> id.equals(item.path("offerId").asText())));
        }
        var draft = send(request("/api/v1/order-drafts", buyer, "first-open-draft", JSON.writeValueAsString(
                Map.of("offerId", id, "slot", "dinner", "qty", 2))), 200);
        assertEquals(5600, draft.path("totalFen").asInt());
        send(request("/api/v1/order-drafts/" + draft.path("draftId").asText() + "/confirm", buyer, "first-open-confirm", ""), 200);
        var replay = send(request(url, seller, key, TERMS), 201);
        assertEquals(id, replay.path("offerId").asText());
        assertEquals(1, replay.path("remainingQty").asInt());
        assertEquals("IDEMPOTENCY_CONFLICT", send(request(url, seller, key, TERMS.replace("2800", "3100")), 409).path("code").asText());
        send(request(url, seller, UUID.randomUUID().toString(), TERMS), 409);
        assertEquals(1, jdbc.queryForObject("SELECT count(*) FROM board.meal_offer WHERE post_id=?", Integer.class, post));
    }

    @Test
    void ownerVisibilityStateAndTermsAreCheckedAndFailedClaimsRollBack() throws Exception {
        UUID post = mealPost();
        String url = "/api/v1/posts/" + post + "/offer", key = UUID.randomUUID().toString();
        send(request(url, null, key, TERMS), 401);
        send(request(url, pending, key, TERMS), 403);
        send(request(url, buyer, key, TERMS), 404);
        send(request(url, other, key, TERMS), 404);
        send(request(url, seller, null, TERMS), 400);
        for (String bad : List.of(TERMS.replace("2030-04-01T10:", "2030-04-01T11:"),
                TERMS.replace("2030-04-01\"", "2030-04-02\""), TERMS.replace("\"lunch\",\"dinner\"", "\"lunch\""),
                TERMS.replace("\"lunch\",\"dinner\"", "\"lunch\",\"lunch\""), TERMS.replace("2800", "-1"),
                TERMS.replace("花园取餐柜", " "))) send(request(url, seller, key, bad), 422);
        jdbc.update("UPDATE board.post SET state='closed' WHERE id=?", post);
        send(request(url, seller, key, TERMS), 422);
        jdbc.update("UPDATE board.post SET state='hidden' WHERE id=?", post);
        send(request(url, seller, key, TERMS), 404);
        jdbc.update("UPDATE board.post SET state='open' WHERE id=?", post);
        send(request(url, seller, key, TERMS), 201);
    }

    @Test
    void sameKeyConcurrentFirstOpeningGetsOneResourceAndSwaggerMatchesDesign() throws Exception {
        UUID post = mealPost();
        String url = "/api/v1/posts/" + post + "/offer";
        var req = request(url, seller, UUID.randomUUID().toString(), TERMS);
        var a = HTTP.sendAsync(req, HttpResponse.BodyHandlers.ofString());
        var b = HTTP.sendAsync(req, HttpResponse.BodyHandlers.ofString());
        assertEquals(201, a.join().statusCode()); assertEquals(201, b.join().statusCode());
        assertEquals(JSON.readTree(a.join().body()).path("offerId"), JSON.readTree(b.join().body()).path("offerId"));
        assertEquals(1, jdbc.queryForObject("SELECT count(*) FROM board.meal_offer WHERE post_id=?", Integer.class, post));
        var swagger = send(request("/v3/api-docs/public-admin", null, null, null), 200);
        var terms = swagger.at("/components/schemas/OfferTerms");
        assertTrue(terms.path("properties").has("pickupCode"));
        assertEquals(2, terms.path("anyOf").size());
        var op = swagger.path("paths").path("/api/v1/posts/{id}/offer").path("post");
        assertEquals("enableExistingMealOffer", op.path("operationId").asText());
        assertEquals("#/components/schemas/OfferTerms", op.at("/requestBody/content/application~1json/schema/$ref").asText());
        assertTrue(op.path("responses").has("201"));
    }

    @Test
    void publishingSnapshotsAnEnabledPickupFromTheSellersCommunity() throws Exception {
        String code = "TEST_COURTYARD", foreign = "TEST_OTHER_COMMUNITY";
        jdbc.update("""
                INSERT INTO board.dict_item(community_id,type,code,label,enabled) VALUES
                ('00000000-0000-4000-8000-000000000001','pickup',?,'中庭取餐桌',true),
                ('00000000-0000-4000-8000-000000000002','pickup',?,'其他小区取餐桌',true),
                ('00000000-0000-4000-8000-000000000001','reason',?,'同码处置原因',true)
                """, code, foreign, foreign);
        var options = send(request("/api/v1/form-options/pickup", seller, null, null), 200).path("items");
        assertTrue(options.valueStream().anyMatch(row -> code.equals(row.path("code").asText())));
        assertFalse(options.valueStream().anyMatch(row -> foreign.equals(row.path("code").asText())));

        var terms = JSON.readValue(TERMS, ObjectNode.class);
        terms.remove("pickupNote");
        String post = """
                {"category":"meal","title":"取餐点快照测试","body":"堂食自提","displayPriceFen":1200,
                 "serviceDate":"2030-04-01","slots":["lunch","dinner"],"cutoffAt":"2030-04-01T10:00:00+08:00","offer":%s}
                """;
        String key = UUID.randomUUID().toString();
        send(request("/api/v1/posts", seller, key, post.formatted(terms)), 422);
        var rejected = send(request("/api/v1/posts", seller, key, post.formatted(terms.put("pickupCode", foreign))), 422);
        assertEquals("PICKUP_UNAVAILABLE", rejected.path("code").asText());
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.post WHERE request_key=?", Integer.class, key));
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.idempotency_record WHERE request_key=?", Integer.class, key));

        String original = post.formatted(terms.put("pickupCode", code));
        var published = send(request("/api/v1/posts", seller, key, original), 201);
        String offer = published.at("/offer/offerId").asText();
        assertEquals("中庭取餐桌", published.at("/offer/pickupNote").asText());
        jdbc.update("UPDATE board.dict_item SET label='南门取餐桌' WHERE type='pickup' AND code=?", code);
        UUID laterPost = mealPost();
        String open = "/api/v1/posts/" + laterPost + "/offer";
        String openKey = UUID.randomUUID().toString();
        String staleLabel = terms.put("pickupNote", "中庭取餐桌").toString();
        var latest = send(request(open, seller, openKey, staleLabel), 201);
        assertEquals("南门取餐桌", latest.path("pickupNote").asText());
        var hall = send(request("/api/v1/posts?category=meal&date=2030-04-01&minPriceFen=2800&maxPriceFen=2800",
                buyer, null, null), 200).path("items");
        for (String postId : List.of(published.path("postId").asText(), laterPost.toString())) {
            assertTrue(hall.valueStream().anyMatch(row -> postId.equals(row.path("postId").asText())));
            assertEquals(2800, send(request("/api/v1/posts/" + postId, buyer, null, null), 200).path("displayPriceFen").asInt());
        }
        jdbc.update("UPDATE board.dict_item SET enabled=false WHERE type='pickup' AND code=?", code);
        assertEquals(published.path("postId"), send(request("/api/v1/posts", seller, key, original), 201).path("postId"));
        assertEquals(latest.path("offerId"), send(request(open, seller, openKey, staleLabel), 201).path("offerId"));
        send(request("/api/v1/posts", seller, UUID.randomUUID().toString(), post.formatted(terms)), 422);
        var buyerOffer = send(request("/api/v1/offers/" + offer, buyer, null, null), 200);
        assertEquals("中庭取餐桌", buyerOffer.path("pickupNote").asText());
        var draft = send(request("/api/v1/order-drafts", buyer, UUID.randomUUID().toString(),
                JSON.writeValueAsString(Map.of("offerId", offer, "slot", "dinner", "qty", 2))), 200);
        assertEquals("中庭取餐桌", draft.path("pickupNote").asText());
        assertEquals(5600, draft.path("totalFen").asInt());
        var order = send(request("/api/v1/order-drafts/" + draft.path("draftId").asText() + "/confirm", buyer,
                UUID.randomUUID().toString(), ""), 200);
        assertEquals("中庭取餐桌", order.path("pickupNote").asText());
    }

    private record LegacyTerms(Boolean enabled, LocalDate serviceDate, List<String> slots, OffsetDateTime cutoffAt,
                               Integer unitPriceFen, Integer remainingQty, String pickupNote) {}

    private static UUID mealPost() {
        var id = UUID.randomUUID();
        jdbc.update("""
                INSERT INTO board.post(id,community_id,owner_id,category,title,body,service_date,slots,cutoff_at,request_key)
                VALUES (?,'00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000102',
                        'meal','首次开通测试餐','测试','2030-04-01',ARRAY['lunch','dinner'],'2030-04-01 10:00+08',?)
                """, id, id.toString());
        return id;
    }

    private static String session(String persona) throws Exception {
        return send(request("/api/v1/dev/sessions", null, null, JSON.writeValueAsString(Map.of("persona", persona))), 200)
                .path("accessToken").asText();
    }
    private static HttpRequest request(String path, String token, String key, String body) {
        var req = HttpRequest.newBuilder(URI.create(base + path));
        if (token != null) req.header("Authorization", "Bearer " + token);
        if (key != null) req.header("Idempotency-Key", key);
        return body == null ? req.GET().build() : req.header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
    }
    private static JsonNode send(HttpRequest req, int status) throws Exception {
        var response = HTTP.send(req, HttpResponse.BodyHandlers.ofString());
        assertEquals(status, response.statusCode(), response.body());
        return JSON.readTree(response.body());
    }
}
