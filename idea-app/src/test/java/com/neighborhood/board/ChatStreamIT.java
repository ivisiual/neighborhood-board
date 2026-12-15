package com.neighborhood.board;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyPairGenerator;
import java.time.Duration;
import java.util.Base64;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.*;

class ChatStreamIT {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
    private static final String ROUTE = "/api/v1/chat/messages/stream";
    private static final String TEXT = "你好，今天的午餐有番茄牛腩饭🍲。\n也可以查看晚餐和我的订单。";
    private static HttpServer agent;
    private static EmbeddedPostgres postgres;
    private static ConfigurableApplicationContext app;
    private static JdbcTemplate jdbc;
    private static String base;
    private static String token;
    private static volatile Gate gate;
    private record Gate(CountDownLatch entered, CountDownLatch release) {
        Gate() { this(new CountDownLatch(1), new CountDownLatch(1)); }
    }

    @BeforeAll
    static void start(@TempDir Path dir) throws Exception {
        agent = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        agent.createContext("/internal/v1/turns", ChatStreamIT::turn);
        agent.start();
        Path privateKey = dir.resolve("key.pem");
        var generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        Files.writeString(privateKey, "-----BEGIN PRIVATE KEY-----\n"
                + Base64.getMimeEncoder().encodeToString(generator.generateKeyPair().getPrivate().getEncoded())
                + "\n-----END PRIVATE KEY-----\n");
        postgres = EmbeddedPostgres.builder().setPort(0).start();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("test").run(
                "--server.port=0", "--spring.datasource.username=postgres", "--spring.datasource.password=postgres",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + postgres.getPort() + "/postgres",
                "--app.agent.base-url=http://127.0.0.1:" + agent.getAddress().getPort(),
                "--app.agent.service-token=" + UUID.randomUUID(), "--app.agent.java-service-token=" + UUID.randomUUID(),
                "--app.delegation.private-key-file=" + privateKey);
        base = "http://127.0.0.1:" + app.getEnvironment().getRequiredProperty("local.server.port");
        jdbc = app.getBean(JdbcTemplate.class);
        token = login("approved");
    }

    @AfterAll
    static void stop() throws Exception {
        if (agent != null) agent.stop(0);
        if (app != null) app.close();
        if (postgres != null) postgres.close();
    }

    private static void turn(HttpExchange call) throws IOException {
        try (call) {
            var request = JSON.readTree(call.getRequestBody());
            String prompt = request.path("text").asString();
            Gate current = gate;
            if (current != null) {
                current.entered.countDown();
                try {
                    if (!current.release.await(10, TimeUnit.SECONDS)) return;
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
            var reply = JSON.createObjectNode().put("conversationId", request.path("conversationId").asString())
                    .put("messageId", request.path("messageId").asString()).put("kind", "text").put("text", TEXT);
            reply.putArray("citations");
            if ("错配".equals(prompt)) reply.put("messageId", UUID.randomUUID().toString()).put("text", "内部机密");
            if ("失败".equals(prompt)) reply.put("code", "TOOL_TIMEOUT").put("message", "内部机密");
            byte[] bytes = JSON.writeValueAsBytes(reply);
            call.getResponseHeaders().add("Content-Type", "application/json");
            call.sendResponseHeaders("失败".equals(prompt) ? 504 : 200, bytes.length);
            call.getResponseBody().write(bytes);
        }
    }

    private static String login(String name) throws Exception {
        var result = post("/api/v1/dev/sessions", null, "{\"persona\":\"" + name + "\"}");
        assertEquals(200, result.statusCode());
        return JSON.readTree(result.body()).path("accessToken").asString();
    }

    private static String body(String text) {
        return JSON.createObjectNode().put("messageId", UUID.randomUUID().toString()).put("text", text).toString();
    }

    private static HttpRequest request(String path, String bearer, String body) {
        var req = HttpRequest.newBuilder(URI.create(base + path)).timeout(Duration.ofSeconds(15))
                .header("Accept", path.endsWith("/stream") ? "application/x-ndjson" : "application/json")
                .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body));
        if (bearer != null) req.header("Authorization", "Bearer " + bearer);
        return req.build();
    }

    private static HttpResponse<String> post(String path, String bearer, String body) throws Exception {
        return HTTP.send(request(path, bearer, body), HttpResponse.BodyHandlers.ofString(UTF_8));
    }

    // The Agent cannot answer until the HTTP client has actually received a complete start line.
    private static List<JsonNode> blocked(String body, Runnable whileWaiting) throws Exception {
        Gate waiting = new Gate();
        gate = waiting;
        try {
            var response = HTTP.sendAsync(request(ROUTE, token, body), HttpResponse.BodyHandlers.ofInputStream())
                    .get(5, TimeUnit.SECONDS);
            try (var reader = new BufferedReader(new InputStreamReader(response.body(), UTF_8))) {
                assertEquals(200, response.statusCode());
                assertTrue(response.headers().firstValue("Content-Type").orElseThrow().startsWith("application/x-ndjson"));
                assertEquals("chunked", response.headers().firstValue("Transfer-Encoding").orElseThrow());
                assertTrue(waiting.entered.await(3, TimeUnit.SECONDS));
                var start = CompletableFuture.supplyAsync(() -> reader.lines().findFirst().orElseThrow())
                        .get(3, TimeUnit.SECONDS);
                assertEquals(JSON.readTree("{\"type\":\"start\"}"), JSON.readTree(start));
                whileWaiting.run();
                waiting.release.countDown();
                return reader.lines().map(JSON::readTree).toList();
            }
        } finally {
            waiting.release.countDown();
            gate = null;
        }
    }

    @Test
    void startBeforeAgentThenVerbatimDeltasDoneAndLegacyReplay() throws Exception {
        String message = body("查询");
        var frames = blocked(message, () -> {});
        var deltas = frames.stream().filter(f -> "delta".equals(f.path("type").asString())).toList();
        assertTrue(deltas.size() > 1);
        assertEquals(TEXT, String.join("", deltas.stream().map(f -> f.path("text").asString()).toList()));
        assertEquals("done", frames.getLast().path("type").asString());
        var old = post("/api/v1/chat/messages", token, message);
        assertEquals(200, old.statusCode());
        assertEquals(JSON.readTree(old.body()), frames.getLast().path("reply"));
        assertEquals(409, post(ROUTE, token, message.replace("查询", "换个问题")).statusCode());
        assertEquals(1, jdbc.queryForObject("select count(*) from board.chat_turn where message_id=?",
                Integer.class, UUID.fromString(JSON.readTree(message).path("messageId").asString())));
    }

    @Test
    void validationAndAuthenticationStayHttpErrors() throws Exception {
        assertEquals(401, post(ROUTE, null, body("查询")).statusCode());
        assertEquals(403, post(ROUTE, login("pending"), body("查询")).statusCode());
        var malformed = post(ROUTE, token, "{");
        assertEquals(400, malformed.statusCode());
        assertEquals("INVALID_REQUEST", JSON.readTree(malformed.body()).path("code").asString());
        var invalid = post(ROUTE, token, "{}");
        assertEquals(422, invalid.statusCode());
        assertEquals("VALIDATION_ERROR", JSON.readTree(invalid.body()).path("code").asString());
    }

    @Test
    void rejectedAndMismatchedResponsesNeverSendText() throws Exception {
        for (String prompt : List.of("失败", "错配")) {
            var result = post(ROUTE, token, body(prompt));
            assertEquals(200, result.statusCode());
            assertFalse(result.body().contains("内部机密"));
            assertTrue(result.body().endsWith("\n"));
            var frames = result.body().lines().map(JSON::readTree).toList();
            assertEquals("start", frames.getFirst().path("type").asString());
            assertOnlyError(frames.subList(1, frames.size()), "失败".equals(prompt) ? "UPSTREAM_TIMEOUT" : "UPSTREAM_FAILURE");
        }
    }

    @Test
    void revokedDuringAgentCallDoesNotReceiveReply() throws Exception {
        String sql = "update board.member set status=? where id='00000000-0000-4000-8000-000000000101'";
        try {
            var frames = blocked(body("撤权"), () -> jdbc.update(sql, "revoked"));
            assertOnlyError(frames, "MEMBER_REVOKED");
        } finally {
            jdbc.update(sql, "approved");
        }
    }

    @Test
    void disabledOrLoggedOutDuringWaitNeverSendsText() throws Exception {
        String flag = "update board.feature_flag set enabled=? where code='assistant'";
        try {
            assertOnlyError(blocked(body("关闭"), () -> jdbc.update(flag, false)), "FEATURE_DISABLED");
        } finally {
            jdbc.update(flag, true);
        }
        try {
            assertOnlyError(blocked(body("退出"), () -> jdbc.update(
                    "update board.member_session set revoked_at=now() where revoked_at is null")), "UNAUTHENTICATED");
        } finally {
            token = login("approved");
        }
    }

    @Test
    void swaggerExposesMemberStreamAlongsideOldReply() throws Exception {
        var request = HttpRequest.newBuilder(URI.create(base + "/v3/api-docs/public-admin")).build();
        var spec = JSON.readTree(HTTP.send(request, HttpResponse.BodyHandlers.ofString()).body());
        var op = spec.path("paths").path(ROUTE).path("post");
        assertTrue(op.path("security").get(0).has("MemberBearer"));
        assertEquals("#/components/schemas/ChatText", op.at("/requestBody/content/application~1json/schema/$ref").asString());
        assertEquals("#/components/schemas/ChatStreamFrame",
                op.at("/responses/200/content/application~1x-ndjson/schema/$ref").asString());
        assertTrue(spec.at("/components/schemas/ChatStreamFrame/oneOf").isArray());
        assertTrue(spec.path("paths").path("/api/v1/chat/messages").has("post"));
    }

    private static void assertOnlyError(List<JsonNode> frames, String code) {
        var terminal = frames.stream().filter(f -> !"status".equals(f.path("type").asString())).toList();
        assertEquals(1, terminal.size());
        assertEquals("error", terminal.getFirst().path("type").asString());
        assertEquals(code, terminal.getFirst().path("code").asString());
        assertFalse(terminal.getFirst().path("message").asString().isBlank());
    }
}
