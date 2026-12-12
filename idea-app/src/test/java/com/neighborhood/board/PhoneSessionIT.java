package com.neighborhood.board;

import com.neighborhood.board.community.PhoneDemo;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.MockHttpServletRequest;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.*;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.MapPropertySource;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;

import static org.junit.jupiter.api.Assertions.*;

@TestInstance(TestInstance.Lifecycle.PER_CLASS)
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class PhoneSessionIT {
    private static final String LOGIN = "/api/v1/auth/phone";
    private static final String CHANGE = "/api/v1/auth/password";
    private static final String LOGOUT = "/api/v1/auth/logout";
    private static final String ME = "/api/v1/me";
    private final JsonMapper json = JsonMapper.builder().build();
    private final HttpClient client = HttpClient.newHttpClient();
    private final String initial = secret();
    private final String lookupKey = secret();
    private EmbeddedPostgres pg;
    private ConfigurableApplicationContext app;
    private String base;
    private JdbcTemplate db;

    private static String secret() {
        return UUID.randomUUID().toString().replace("-", "");
    }

    @BeforeAll
    void upgrade() throws Exception {
        pg = EmbeddedPostgres.builder().setPort(0).start();
        var ds = pg.getPostgresDatabase();
        Flyway.configure().dataSource(ds).schemas("board").defaultSchema("board").target("006").load().migrate();
        try (var c = ds.getConnection(); var st = c.createStatement()) {
            st.execute("SET board.seed_mode='development'");
            st.execute(Files.readString(Path.of("src/main/resources/db/dev/seed.sql")));
        }
        db = new JdbcTemplate(ds);
        boot(true, initial);
    }

    private String sessionKey = secret();

    private void boot(boolean enabled, String provided) {
        boot(enabled, provided, true);
    }

    private void boot(boolean enabled, String provided, boolean rotate) {
        if (rotate) sessionKey = secret();
        if (app != null) app.close();
        app = new SpringApplicationBuilder(BoardApplication.class).profiles("dev")
                .initializers(ctx -> ctx.getEnvironment().getPropertySources().addFirst(
                        new MapPropertySource("ephemeral", Map.of("APP_PHONE_DEMO_PASSWORD", provided,
                                "app.security.phone-key", lookupKey, "app.security.session-key", sessionKey))))
                .run("--server.address=127.0.0.1", "--server.port=0", "--app.seed.enabled=false",
                        "--app.phone.demo.enabled=" + enabled, "--app.agent.base-url=",
                        "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + pg.getPort() + "/postgres",
                        "--spring.datasource.username=postgres", "--spring.datasource.password=postgres");
        base = "http://127.0.0.1:" + app.getEnvironment().getRequiredProperty("local.server.port");
    }

    @AfterAll
    void stop() throws Exception {
        try { if (app != null) app.close(); }
        finally { if (pg != null) pg.close(); }
    }

    @Test @Order(1)
    void fourExistingIdentitiesAndSwagger() throws Exception {
        var paths = send("/v3/api-docs/public-admin", null, null, 200).path("paths");
        assertEquals("loginByPhone", paths.path(LOGIN).path("post").path("operationId").asText());
        for (String path : Set.of(LOGOUT, CHANGE)) {
            JsonNode operation = paths.path(path).path("post");
            assertTrue(operation.path("responses").has("204"));
            assertTrue(operation.path("security").path(0).has("MemberBearer"));
        }
        String[] statuses = {"approved", "approved", "pending", "revoked"};
        for (int i=1; i<=4; i++) {
            String token = login(i, initial);
            JsonNode me = send(ME, null, token, 200);
            assertEquals("00000000-0000-4000-8000-00000000010" + i, me.path("memberId").asText());
            assertEquals(statuses[i-1], me.path("status").asText());
            send("/api/v1/offers", null, token, i<=2 ? 200 : 403);
        }
        assertEquals(4, db.queryForObject("SELECT count(*) FROM board.phone_credential WHERE is_demo AND password_hash LIKE '$2%'", Integer.class));
    }

    @Test @Order(2)
    void uniformFailuresAndForwardingHeaders() throws Exception {
        String token = login(3, initial);
        for (var body : Set.of(input(3, secret(), "D001"), input(9, initial, "D001"),
                input(3, initial, "D002"), input(3, initial, "missing"))) {
            JsonNode denied = send(LOGIN, body, null, 401);
            assertEquals("UNAUTHENTICATED", denied.path("code").asText());
            assertEquals(Set.of("code","message","traceId"), denied.propertyNames());
        }
        for (String header : Set.of("Forwarded","X-Forwarded-For","X-Forwarded-Proto","X-Real-IP")) {
            send(LOGIN, input(2, initial, "D001"), null, 401, header, "127.0.0.1");
            send(ME, null, token, 401, header, "127.0.0.1");
        }
        send(ME, null, token, 200);
        send("/api/v1/dev/sessions", Map.of("persona","approved"), null, 403, "Forwarded", "for=127.0.0.1");
        send(LOGIN, Map.of("phone", "13900001001","password",initial,"communityCode","D001","identityId",secret()),null,422);
    }

    @Test @Order(3)
    void logoutOnlyCurrentAndPasswordRevokesAllChannels() throws Exception {
        String one = login(1, initial), two = login(1, initial);
        String dev = send("/api/v1/dev/sessions", Map.of("persona","approved"), null, 200).path("accessToken").asText();
        String other = login(4, initial);
        send(ME, null, dev, 401, "X-Forwarded-Proto", "https");
        send(LOGOUT, Map.of(), one, 204);
        send(ME, null, one, 401);
        send(ME, null, two, 200);
        assertEquals("PHONE_LOGIN_REQUIRED", change(dev, initial, secret(), 403).path("code").asText());
        assertEquals("CURRENT_PASSWORD_INVALID", change(two, secret(), secret(), 422).path("code").asText());
        for (String bad : Set.of(initial, initial.substring(0,7), initial+"!", initial.substring(0,8)+" ", initial.substring(0,8)+"餐")) {
            change(two, initial, bad, 422);
        }
        String next = secret().substring(0,7) + "~";
        change(two, initial, next, 204);
        send(ME, null, two, 401);
        send(ME, null, dev, 401);
        send(ME, null, other, 200);
        send(LOGIN, input(1, initial, "D001"), null, 401);
        boot(true, "");
        send(LOGIN, input(1, initial, "D001"), null, 401);
        send(ME, null, login(1, next), 200);
    }

    @Test @Order(4)
    void throttlesUnknownAccounts() throws Exception {
        for (int i=0; i<8; i++) send(LOGIN, input(8, initial, "D001"), null, 401);
        send(LOGIN, input(8, initial, "D001"), null, 429);
    }

    @Test @Order(5)
    void simultaneousPasswordChangesHaveOneWinner() throws Exception {
        var a = changeRequest(login(4, initial), secret());
        var b = changeRequest(login(4, initial), secret());
        var first = client.sendAsync(a, HttpResponse.BodyHandlers.discarding());
        var second = client.sendAsync(b, HttpResponse.BodyHandlers.discarding());
        CompletableFuture.allOf(first, second).join();
        assertEquals(Set.of(204,401), Set.of(first.join().statusCode(), second.join().statusCode()));
    }

    @Test @Order(6)
    void disablingDemoAlsoBlocksExistingSessions() throws Exception {
        String token = login(3, initial);
        boot(false, "", false);
        send(ME, null, token, 401);
        send(LOGIN, input(3, initial, "D001"), null, 401);
    }

    @Test @Order(7)
    void missingCredentialRequiresSecretAndBadLinkNeverGetsReassigned() {
        // Invoke the same transactional runner against a synthetic DB, without starting another server.
        var env = new MockEnvironment();
        env.setActiveProfiles("dev");
        env.setProperty("app.phone.demo.enabled", "true");
        var hasher = app.getBean(TokenHasher.class);
        var encoder = app.getBean(PasswordEncoder.class);
        var runner = new PhoneDemo(db, hasher, encoder, env);
        runner.run(null);
        byte[] missing = hasher.phone("13900001004");
        byte[] wrong = hasher.phone("13900001009");
        assertEquals(1, db.update("UPDATE board.phone_credential SET phone_hmac=? WHERE phone_hmac=?", wrong, missing));
        assertThrows(IllegalStateException.class, () -> runner.run(null));
        env.setProperty("APP_PHONE_DEMO_PASSWORD", secret());
        assertThrows(IllegalStateException.class, () -> runner.run(null));
        assertEquals(1, db.update("DELETE FROM board.phone_credential WHERE phone_hmac=?", wrong));
        env.setProperty("APP_PHONE_DEMO_PASSWORD", "");
        assertThrows(IllegalStateException.class, () -> runner.run(null));
        env.setProperty("APP_PHONE_DEMO_PASSWORD", secret());
        runner.run(null);
        assertEquals(4, db.queryForObject("SELECT count(*) FROM board.phone_credential WHERE is_demo", Integer.class));
        env.setActiveProfiles("prod");
        assertThrows(IllegalStateException.class, () -> new PhoneDemo(db, hasher, encoder, env));
        var remote = new MockHttpServletRequest();
        remote.setRemoteAddr("192.0.2.1");
        assertFalse(runner.allowed(remote));
    }

    private HttpRequest changeRequest(String token, String next) throws Exception {
        return request(CHANGE, Map.of("currentPassword", initial, "newPassword", next), token);
    }

    private JsonNode change(String token, String current, String next, int expected) throws Exception {
        return send(CHANGE, Map.of("currentPassword", current, "newPassword", next), token, expected);
    }

    private Map<String,String> input(int number, String password, String community) {
        return Map.of("phone", "1390000100"+number, "password", password, "communityCode", community);
    }

    private String login(int number, String password) throws Exception {
        var session = send(LOGIN, input(number, password, "D001"), null, 200);
        assertEquals(Set.of("accessToken","tokenType","expiresAt"), session.propertyNames());
        return session.path("accessToken").asText();
    }

    private HttpRequest request(String path, Object body, String token, String... headers) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create(base+path));
        if (body != null) builder.header("Content-Type","application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)));
        if (token != null) builder.header("Authorization","Bearer "+token);
        if (headers.length != 0) builder.headers(headers);
        return builder.build();
    }

    private JsonNode send(String path, Object body, String token, int status, String... headers) throws Exception {
        var r = client.send(request(path,body,token,headers), HttpResponse.BodyHandlers.ofString());
        assertEquals(status, r.statusCode(), path);
        if (status == 429) assertTrue(r.headers().firstValue("Retry-After").isPresent());
        if (status == 204) assertTrue(r.body().isEmpty());
        assertFalse(r.body().contains(initial));
        return json.readTree(r.body());
    }
}
