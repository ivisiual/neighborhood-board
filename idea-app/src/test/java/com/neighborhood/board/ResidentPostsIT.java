package com.neighborhood.board;

import com.neighborhood.board.admin.AdminModels.ModerateRequest;
import com.neighborhood.board.admin.AdminModels.PinRequest;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.security.AdminPrincipal;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import javax.sql.DataSource;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class ResidentPostsIT {
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static EmbeddedPostgres pg;
    private static ConfigurableApplicationContext app;
    private static JdbcTemplate jdbc;
    private static String base;
    private static String buyer, seller, other, pending;
    private static final UUID COMMUNITY = id(1);
    private static final UUID PICK = id(901);
    private static final UUID ANOTHER = id(902);
    private static final UUID PHOTO = id(903);
    private static final UUID HIDDEN = id(904);

    private static UUID id(int n) {
        return UUID.fromString("00000000-0000-4000-8000-%012d".formatted(n));
    }

    @BeforeAll
    static void start() throws Exception {
        pg = EmbeddedPostgres.builder().setPort(0).start();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(
                "--server.port=0", "--app.agent.base-url=",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + pg.getPort() + "/postgres",
                "--spring.datasource.username=postgres", "--spring.datasource.password=postgres");
        jdbc = new JdbcTemplate(app.getBean(DataSource.class));
        base = "http://127.0.0.1:" + app.getEnvironment().getProperty("local.server.port");
        buyer = login("approved"); seller = login("seller"); other = login("other"); pending = login("pending");
        for (UUID post : List.of(PICK, ANOTHER, HIDDEN)) {
            jdbc.update("""
                    INSERT INTO board.post (id, community_id, owner_id, title, body, category, state, request_key, created_at)
                    VALUES (?, ?, ?, '书架', '已整理', 'idle', 'open', ?, '2026-12-01 07:30+08')
                    """, post, COMMUNITY, id(101), post.toString());
        }
        jdbc.update("""
                INSERT INTO board.post_photo (id,community_id,owner_id,post_id,sort_index,draft_request_key,
                                              upload_request_key,object_key,thumbnail_key)
                VALUES (?,?,?,?,0,?,'fixture','private/object','private/thumb')
                """, PHOTO, COMMUNITY, id(101), PICK, PICK.toString());
        var admin = app.getBean(AdminService.class);
        var ops = new AdminPrincipal(id(707), COMMUNITY, id(107), "ops", 1);
        admin.pin(ops, PICK, new PinRequest(true, 1L), UUID.randomUUID().toString());
        admin.hidePost(ops, HIDDEN, new ModerateRequest("PRIVATE_INFO", "测试", 1L), UUID.randomUUID().toString());
    }

    @AfterAll
    static void stop() throws Exception {
        if (app != null) app.close();
        if (pg != null) pg.close();
    }

    @Test
    void adminModerationAndBoundPhotosAppearInTheResidentFeed() throws Exception {
        JsonNode page = get("/posts?category=idle&limit=1", seller, 200);
        assertEquals(PICK.toString(), page.at("/items/0/postId").asText());
        assertTrue(page.at("/items/0/pinned").asBoolean());
        assertEquals(PHOTO.toString(), page.at("/items/0/photos/0/photoId").asText());
        String cursor = page.path("nextCursor").asText();
        assertFalse(cursor.isBlank());
        JsonNode second = get("/posts?category=idle&limit=1&cursor=" + cursor, seller, 200);
        assertEquals(ANOTHER.toString(), second.at("/items/0/postId").asText());
        assertTrue(second.path("nextCursor").isNull());
        get("/posts/" + HIDDEN, buyer, 404);
        get("/posts?category=meal&cursor=" + cursor, seller, 400);
        get("/posts?category=idle&mine=true&cursor=" + cursor, seller, 400);
        get("/posts?category=idle&cursor=" + cursor, other, 400);
        get("/posts?limit=101", seller, 400);
        get("/posts?category=unknown", seller, 400);
    }

    @Test
    void detailsAndOwnListRespectOwnershipStateAndCommunity() throws Exception {
        JsonNode idle = get("/posts/" + PICK, buyer, 200);
        assertTrue(idle.get("mine").asBoolean());
        assertEquals("住户甲", idle.get("authorLabel").asText());
        assertTrue(idle.get("displayPriceFen").isNull());
        assertFalse(idle.has("offer"));
        var food = get("/posts/" + id(201), buyer, 200);
        assertFalse(food.get("mine").asBoolean());
        assertEquals(id(301).toString(), food.at("/offer/offerId").asText());
        assertEquals(1800, food.at("/offer/unitPriceFen").asInt());
        assertEquals(2, food.get("slots").size());
        get("/posts/" + id(204), buyer, 404);
        assertTrue(get("/posts?category=idle&mine=true", seller, 200).path("items").isEmpty());
        var hall = ids(get("/posts?category=meal", seller, 200));
        assertFalse(hall.contains(id(202).toString())); // past cutoff
        assertFalse(hall.contains(id(203).toString())); // closed
        var mine = ids(get("/posts?category=meal&mine=true", seller, 200));
        assertTrue(mine.containsAll(List.of(id(202).toString(), id(203).toString())));
        assertFalse(mine.contains(id(204).toString()));
    }

    @Test
    void theSameMemberSessionReflectsApprovalAndRevocation() throws Exception {
        get("/posts", null, 401);
        get("/posts", pending, 403);
        jdbc.update("UPDATE board.member SET status='approved' WHERE id=?", id(103));
        try {
            get("/posts/" + PICK, pending, 200);
            jdbc.update("UPDATE board.member SET status='revoked' WHERE id=?", id(103));
            assertEquals("MEMBER_REVOKED", get("/posts/" + PICK, pending, 403).get("code").asText());
        } finally {
            jdbc.update("UPDATE board.member SET status='pending' WHERE id=?", id(103));
        }
    }

    @Test
    void residentPublishesFromOneRequestAndAdminSeesTheSamePost() throws Exception {
        String key = UUID.randomUUID().toString();
        String meal = """
                {"category":"meal","title":"周五午餐测试","body":"公共取餐处见","displayPriceFen":2450,
                 "slots":["lunch"],"serviceDate":"2026-12-04","cutoffAt":"2026-12-03T10:00:00+08:00",
                 "offer":{"enabled":true,"slots":["lunch"],"serviceDate":"2026-12-04","cutoffAt":"2026-12-03T10:00:00+08:00",
                          "unitPriceFen":2450,"remainingQty":4,"pickupNote":"北门"}}
                """;
        get("/posts?category=meal", buyer, 200);
        write("/posts", meal.replace("\"offer\":{\"enabled\":true,\"slots\":[\"lunch\"]",
                "\"offer\":{\"enabled\":true,\"slots\":[\"dinner\"]"), seller, key, 422);
        var created = write("/posts", meal, seller, key, 201);
        UUID id = UUID.fromString(created.get("postId").asText());
        String offer = created.at("/offer/offerId").asText();
        assertTrue(created.get("mine").asBoolean());
        assertEquals(id.toString(), write("/posts", meal, seller, key, 201).get("postId").asText());
        write("/posts", meal.replace("周五午餐测试", "另一单"), seller, key, 409);
        assertEquals(1, jdbc.queryForObject("SELECT count(*) FROM board.business_event WHERE name='post_published' AND business_key=?", Integer.class, id));
        assertEquals(2450, get("/offers/" + offer, buyer, 200).get("unitPriceFen").asInt());
        var ops = new AdminPrincipal(id(707), COMMUNITY, id(107), "ops", 1);
        var desk = app.getBean(AdminService.class);
        assertEquals(id, desk.posts(ops, "meal", "open", "周五午餐测试", null, 10).items().getFirst().postId());
        assertEquals(id, desk.post(ops, id).postId());

        String draft = "{\"offerId\":\"" + offer + "\",\"slot\":\"lunch\",\"qty\":1}";
        String draftId = write("/order-drafts", draft, buyer, UUID.randomUUID().toString(), 200).get("draftId").asText();
        var submitted = write("/order-drafts/" + draftId + "/confirm", "", buyer, UUID.randomUUID().toString(), 200);
        String own = "/posts/" + id + "/close";
        write(own, "{\"version\":1}", other, null, 404);
        write(own, "{\"version\":1}", buyer, null, 404);
        write(own, "{\"version\":10}", seller, null, 409);
        assertEquals(2, write(own, "{\"version\":1}", seller, null, 200).get("version").asInt());
        assertEquals(2, write(own, "{\"version\":1}", seller, null, 200).get("version").asInt());
        assertEquals("closed", get("/posts/" + id, buyer, 200).get("state").asText());
        assertFalse(ids(get("/posts?category=meal", buyer, 200)).contains(id.toString()));
        assertTrue(ids(get("/posts?category=meal&mine=true", seller, 200)).contains(id.toString()));
        assertEquals("closed", desk.post(ops, id).state());
        assertEquals("TERMS_CHANGED", write("/order-drafts", draft, buyer, UUID.randomUUID().toString(), 409).get("code").asText());
        assertEquals(3, jdbc.queryForObject("SELECT remaining_qty FROM board.meal_offer WHERE post_id=?", Integer.class, id));
        assertEquals("SUBMITTED", get("/orders/" + submitted.get("orderId").asText(), buyer, 200).get("status").asText());
    }

    @Test
    void postingChecksMembershipCategoryAndMatchedOfferTerms() throws Exception {
        String idle = "{\"category\":\"idle\",\"title\":\"无配图书桌\",\"body\":\"邻居自提\"}";
        write("/posts", idle, null, UUID.randomUUID().toString(), 401);
        write("/posts", idle, pending, UUID.randomUUID().toString(), 403);
        write("/posts", idle.replace("idle", "sams"), buyer, UUID.randomUUID().toString(), 422);
        write("/posts", idle.replace("idle", "meal"), buyer, UUID.randomUUID().toString(), 422);
        write("/posts", idle.replace("}", ",\"slots\":[\"lunch\"]}"), buyer, UUID.randomUUID().toString(), 422);
        var group = write("/posts", idle.replace("idle", "sams").replace("}", ",\"cutoffAt\":\"2026-12-04T10:00:00+08:00\"}"),
                buyer, UUID.randomUUID().toString(), 201);
        assertEquals("sams", group.get("category").asText());
        assertFalse(group.has("offer"));
    }

    @Test
    void photosCanOnlyBeClaimedOnceByTheirOwnerInThisCommunity() throws Exception {
        UUID first = stagePhoto(id(101), COMMUNITY);
        UUID second = stagePhoto(id(101), COMMUNITY);
        UUID foreign = stagePhoto(id(105), id(2));
        UUID expired = stagePhoto(id(101), COMMUNITY);
        jdbc.update("UPDATE board.post_photo SET staged_until='2020-01-01' WHERE id=?", expired);
        String body = "{\"category\":\"idle\",\"title\":\"有配图书桌\",\"body\":\"按序显示\",\"photoIds\":[\"%s\",\"%s\"]}";
        String key = UUID.randomUUID().toString();
        write("/posts", body.formatted(second, first), seller, key, 404);
        write("/posts", body.formatted(second, foreign), buyer, key, 404);
        write("/posts", body.formatted(first, expired), buyer, key, 404);
        write("/posts", body.formatted(first, first), buyer, key, 422);
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.post WHERE request_key=?", Integer.class, key));
        var post = write("/posts", body.formatted(second, first), buyer, key, 201);
        assertEquals(second.toString(), post.at("/photos/0/photoId").asText());
        assertEquals(first.toString(), post.at("/photos/1/photoId").asText());
        assertEquals(post.get("postId"), write("/posts", body.formatted(second, first), buyer, key, 201).get("postId"));
        write("/posts", body.formatted(second, first), buyer, UUID.randomUUID().toString(), 404);
        assertEquals(2, jdbc.queryForObject("SELECT count(*) FROM board.post_photo WHERE post_id=? AND draft_request_key=?",
                Integer.class, UUID.fromString(post.get("postId").asText()), key));
        write("/posts/" + post.get("postId").asText() + "/close", "{\"version\":1}", buyer, null, 200);
    }

    @Test
    void swaggerExportsPostFiltersAndNullableSubtype() throws Exception {
        var response = HTTP.send(HttpRequest.newBuilder(URI.create(base + "/v3/api-docs/public-admin")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, response.statusCode());
        JsonNode spec = JSON.readTree(response.body());
        JsonNode feed = spec.path("paths").path("/api/v1/posts").path("get");
        var parameters = new java.util.HashMap<String, JsonNode>();
        feed.path("parameters").forEach(p -> parameters.put(p.path("name").asText(), p.path("schema")));
        for (String bound : List.of("minPriceFen", "maxPriceFen")) {
            assertEquals("int32", parameters.get(bound).path("format").asText());
            assertEquals(0, parameters.get(bound).get("minimum").asInt());
            assertEquals(Integer.MAX_VALUE, parameters.get(bound).get("maximum").asInt());
        }
        assertEquals("date", parameters.get("date").path("format").asText());
        assertEquals(List.of("lunch", "dinner"), parameters.get("slot").path("enum").valueStream()
                .map(JsonNode::asText).toList());
        assertTrue(parameters.get("subtype").path("enum").valueStream().anyMatch(v -> "unclassified".equals(v.asText())));
        JsonNode schemas = spec.path("components").path("schemas");
        JsonNode allowed = schemas.path("PostSubtype");
        assertTrue(allowed.path("nullable").asBoolean());
        assertTrue(allowed.path("enum").valueStream().anyMatch(JsonNode::isNull));
        assertFalse(allowed.path("enum").valueStream().anyMatch(v -> "unclassified".equals(v.asText())));
        for (String type : List.of("Post", "PostDetail", "PostWrite")) {
            JsonNode schema = schemas.path(type);
            assertEquals("#/components/schemas/PostSubtype", schema.at("/properties/subtype/$ref").asText());
            assertEquals(!type.equals("PostWrite"), schema.path("required").valueStream().anyMatch(v -> "subtype".equals(v.asText())));
        }
        assertEquals(3, schemas.path("PostWrite").path("oneOf").size());
    }

    @Test
    void hallFiltersUseTheDisplayedPriceAndTheShanghaiDateForEachCategory() throws Exception {
        String day = "2027-01-03";
        String start = "2027-01-02T16:00:00Z";       // Shanghai midnight
        String last = "2027-01-03T15:59:59.999999Z";
        String next = "2027-01-03T16:00:00Z";        // midnight the next day
        try {
            hallPost(921, 1, 101, "idle", "books", 400, start, null, "", null);
            hallPost(922, 1, 102, "idle", "books", 600, last, null, "", null);
            hallPost(923, 1, 101, "idle", "books", 450, next, null, "", null);
            hallPost(924, 1, 101, "idle", null, 0, last, null, "", null);
            hallPost(925, 1, 101, "idle", "books", null, last, null, "", null);
            hallPost(926, 2, 105, "idle", "books", 450, last, null, "", null);
            hallPost(927, 1, 101, "meal", null, 500, next, day, "lunch,dinner", start);
            hallPost(928, 1, 101, "meal", null, 500, start, "2027-01-04", "dinner", last);
            hallPost(929, 1, 101, "sams", "food", 500, next, null, "", last);
            hallPost(930, 1, 101, "sams", "other", 500, start, null, "", next);
            hallPost(931, 1, 101, "meal", null, 700, next, day, "lunch", start);
            jdbc.update("UPDATE board.post SET pinned_at=created_at WHERE id=?", id(921));

            String range = "/posts?category=idle&date=" + day + "&subtype=books&minPriceFen=400&maxPriceFen=600";
            var first = get(range + "&limit=1", buyer, 200);
            assertEquals(List.of(id(921).toString()), ids(first));
            assertEquals("books", first.at("/items/0/subtype").asText());
            String nextPage = "&limit=1&cursor=" + first.get("nextCursor").asText();
            var second = get(range + nextPage, buyer, 200);
            assertEquals(List.of(id(922).toString()), ids(second));
            assertTrue(second.get("nextCursor").isNull());
            for (String changed : List.of(range.replace("minPriceFen=400", "minPriceFen=399"),
                    range.replace("maxPriceFen=600", "maxPriceFen=601"), range.replace(day, "2027-01-04"),
                    range.replace("subtype=books", "subtype=furniture"), range + "&mine=true")) {
                get(changed + nextPage, buyer, 400);
            }
            get(range + nextPage, other, 400);
            assertEquals(List.of(id(921).toString()), ids(get(range + "&mine=true", buyer, 200)));
            assertEquals(List.of(id(926).toString()), ids(get(range, other, 200)));
            assertEquals(List.of(id(924).toString()), ids(get("/posts?category=idle&date=" + day
                    + "&subtype=unclassified&minPriceFen=0&maxPriceFen=0", buyer, 200)));
            assertTrue(ids(get("/posts?category=idle&date=" + day + "&subtype=books", buyer, 200)).contains(id(925).toString()));
            assertTrue(get("/posts/" + id(924), buyer, 200).get("subtype").isNull());
            assertEquals("books", get("/posts/" + id(921), seller, 200).get("subtype").asText());

            assertEquals(List.of(id(927).toString()), ids(get("/posts?category=meal&date=" + day + "&slot=lunch&maxPriceFen=600", buyer, 200)));
            assertEquals(List.of(id(929).toString()), ids(get("/posts?category=sams&date=" + day + "&subtype=food", buyer, 200)));
            var all = ids(get("/posts?date=" + day + "&minPriceFen=400&maxPriceFen=600", buyer, 200));
            assertEquals(java.util.Set.of(id(921).toString(), id(922).toString(), id(927).toString(), id(929).toString()),
                    java.util.Set.copyOf(all));
            String mealPage = "/posts?category=meal&date=" + day + "&slot=lunch&limit=1";
            var lunch = get(mealPage, buyer, 200);
            assertFalse(lunch.get("nextCursor").isNull());
            get(mealPage.replace("slot=lunch", "slot=dinner") + "&cursor=" + lunch.get("nextCursor").asText(), buyer, 400);
            var ops = new AdminPrincipal(id(707), COMMUNITY, id(107), "ops", 1);
            var desk = app.getBean(AdminService.class);
            assertEquals("books", desk.post(ops, id(921)).subtype());
            assertEquals("books", desk.posts(ops, "idle", "open", "大厅筛选921", null, 20).items().getFirst().subtype());
        } finally {
            jdbc.update("DELETE FROM board.post WHERE request_key LIKE 'hall-filter-it-%'");
        }
    }

    @Test
    void invalidOrInapplicableHallFiltersReturnBadRequests() throws Exception {
        for (String query : List.of("minPriceFen=-1", "minPriceFen=5&maxPriceFen=4", "maxPriceFen=2147483648",
                "minPriceFen=1.50", "date=2027-02-29", "date=2027-1-03", "slot=lunch",
                "category=idle&slot=dinner", "category=meal&slot=breakfast", "subtype=daily",
                "category=meal&subtype=unclassified", "category=idle&subtype=food", "category=sams&subtype=books")) {
            assertEquals("INVALID_REQUEST", get("/posts?" + query, buyer, 400).get("code").asText(), query);
        }
    }

    private static void hallPost(int post, int community, int member, String category, String subtype, Integer price,
                                 String created, String day, String slots, String cutoff) {
        jdbc.update("""
                INSERT INTO board.post(id,community_id,owner_id,category,subtype,title,body,display_price_fen,
                                       created_at,service_date,slots,cutoff_at,request_key)
                VALUES (?,?,?,?,?,?,'大厅日期用例',?,?::timestamptz,?::date,string_to_array(?,','),?::timestamptz,?)
                """, id(post), id(community), id(member), category, subtype, "大厅筛选" + post, price, created,
                day, slots, cutoff, "hall-filter-it-" + post);
    }

    @Test
    void postSubtypesFollowCategoryAndFailedWritesCanBeCorrected() throws Exception {
        var idle = JSON.createObjectNode().put("category", "idle").put("title", "细分类验收").put("body", "测试住户发布");
        var sams = idle.deepCopy().put("category", "sams").put("cutoffAt", "2026-12-04T10:00:00+08:00");
        var meal = idle.deepCopy().put("category", "meal").put("serviceDate", "2026-12-04").put("cutoffAt", "2026-12-03T10:00:00+08:00");
        meal.putArray("slots").add("dinner");
        for (String value : List.of("furniture", "digital", "kids", "books", "daily", "other")) {
            UUID id = UUID.fromString(write("/posts", idle.deepCopy().put("subtype", value).toString(), other,
                    UUID.randomUUID().toString(), 201).path("postId").asText());
            assertEquals(value, jdbc.queryForObject("SELECT subtype FROM board.post WHERE id=?", String.class, id));
        }
        for (String value : List.of("food", "daily", "other")) {
            UUID id = UUID.fromString(write("/posts", sams.deepCopy().put("subtype", value).toString(), other,
                    UUID.randomUUID().toString(), 201).path("postId").asText());
            assertEquals(value, jdbc.queryForObject("SELECT subtype FROM board.post WHERE id=?", String.class, id));
        }
        String key = UUID.randomUUID().toString();
        for (var invalid : List.of(idle.deepCopy().put("subtype", "food"), sams.deepCopy().put("subtype", "furniture"),
                idle.deepCopy().put("subtype", ""), sams.deepCopy().put("subtype", "unclassified"),
                meal.deepCopy().put("subtype", "dinner"))) {
            write("/posts", invalid.toString(), other, key, 422);
        }
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.idempotency_record WHERE request_key=?", Integer.class, key));
        assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.post WHERE request_key=?", Integer.class, key));
        String corrected = sams.deepCopy().put("subtype", "food").toString();
        UUID id = UUID.fromString(write("/posts", corrected, other, key, 201).path("postId").asText());
        assertEquals(id.toString(), write("/posts", corrected, other, key, 201).path("postId").asText());
        write("/posts", sams.deepCopy().put("subtype", "other").toString(), other, key, 409);
        assertThrows(org.springframework.dao.DataIntegrityViolationException.class,
                () -> jdbc.update("UPDATE board.post SET subtype='furniture' WHERE id=?", id));
    }

    @Test
    void replayingAnUntypedPostAcceptsThePreMigrationReceipt() throws Exception {
        var legacy = new LegacyPostWrite("idle", "原客户端", "仍可重放", null, null, null, null, null, null, null);
        String body = app.getBean(JsonMapper.class).writeValueAsString(legacy);
        String key = UUID.randomUUID().toString();
        String id = write("/posts", body, other, key, 201).path("postId").asText();
        assertNull(jdbc.queryForObject("SELECT subtype FROM board.post WHERE id=?::uuid", String.class, id));
        byte[] hash = app.getBean(com.neighborhood.board.security.TokenHasher.class).sha256(body);
        assertArrayEquals(hash, jdbc.queryForObject("SELECT request_hash FROM board.idempotency_record WHERE request_key=?", byte[].class, key));
        var explicitNull = JSON.createObjectNode().put("category","idle").put("title","原客户端").put("body","仍可重放").putNull("subtype");
        assertEquals(id, write("/posts", explicitNull.toString(), other, key, 201).path("postId").asText());
        write("/posts", explicitNull.put("subtype","other").toString(), other, key, 409);
    }

    private record LegacyPostWrite(String category, String title, String body, Integer displayPriceFen,
                                   java.time.LocalDate serviceDate, List<String> slots, java.time.OffsetDateTime cutoffAt,
                                   List<UUID> photoIds, com.neighborhood.board.post.PostWrite.OfferTerms offer,
                                   Boolean reminderEnabled) {}

    private static UUID stagePhoto(UUID owner, UUID community) {
        UUID id = UUID.randomUUID();
        jdbc.update("""
                INSERT INTO board.post_photo (id,community_id,owner_id,draft_request_key,upload_request_key,object_key,thumbnail_key,staged_until)
                VALUES (?,?,?,?,?,?,?,'2027-01-01')
                """, id, community, owner, id.toString(), id.toString(), "full/" + id, "thumb/" + id);
        return id;
    }

    private static JsonNode write(String path, String body, String token, String key, int expected) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create(base + "/api/v1" + path))
                .header("Content-Type", "application/json");
        if (token != null) builder.header("Authorization", "Bearer " + token);
        if (key != null) builder.header("Idempotency-Key", key);
        var response = HTTP.send(builder.POST(HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(expected, response.statusCode(), response.body());
        return JSON.readTree(response.body());
    }

    private static List<String> ids(JsonNode page) {
        var ids = new ArrayList<String>();
        page.path("items").forEach(post -> ids.add(post.get("postId").asText()));
        return ids;
    }

    private static String login(String persona) throws Exception {
        var req = HttpRequest.newBuilder(URI.create(base + "/api/v1/dev/sessions"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString("{\"persona\":\"" + persona + "\"}")).build();
        var response = HTTP.send(req, HttpResponse.BodyHandlers.ofString());
        assertEquals(200, response.statusCode(), response.body());
        return JSON.readTree(response.body()).get("accessToken").asText();
    }

    private static JsonNode get(String path, String token, int status) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create(base + "/api/v1" + path));
        if (token != null) builder.header("Authorization", "Bearer " + token);
        var response = HTTP.send(builder.GET().build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(status, response.statusCode(), response.body());
        return JSON.readTree(response.body());
    }
}
