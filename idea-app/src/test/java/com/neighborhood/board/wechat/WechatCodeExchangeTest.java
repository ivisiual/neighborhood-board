package com.neighborhood.board.wechat;

import com.neighborhood.board.security.ApiException;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertThrows;

class WechatCodeExchangeTest {
    private static final String KEY = "test-identity-key-used-only-in-unit-tests";
    private static final String APP = "unit-test-app";
    private static final String SECRET = "test-secret-with-+&";

    private static WechatCodeExchange client(String app, String key, String endpoint, String... profiles) {
        var env = new MockEnvironment();
        env.setActiveProfiles(profiles);
        return new WechatCodeExchange(JsonMapper.builder().build(), env, app, SECRET, key, endpoint);
    }

    @Test
    void credentialsOnlyGoToOfficialEndpointExceptForAnExplicitLoopbackTest() {
        assertThrows(IllegalStateException.class, () -> client(APP, KEY, "http://127.0.0.1:1/stub", "prod"));
        assertThrows(IllegalStateException.class, () -> client(APP, KEY, "http://127.0.0.1:1/stub", "test", "prod"));
        assertThrows(IllegalStateException.class, () -> client(APP, KEY, "https://example.com/wechat", "test"));
        assertThrows(IllegalStateException.class, () -> client(APP, KEY, "http://localhost@elsewhere.example/x", "test"));
        var exception = assertThrows(ApiException.class, () -> client(APP, "", "", "test").exchange("one-use-code"));
        assertThat(exception.status()).isEqualTo(503);
    }

    @Test
    void encodesQueryAndReturnsAnAppScopedStableDigest() throws IOException {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        String endpoint = "http://127.0.0.1:" + server.getAddress().getPort() + "/sns/jscode2session";
        var query = new java.util.concurrent.atomic.AtomicReference<Map<String, String>>();
        server.createContext("/sns/jscode2session", req -> {
            try (req) {
                var parameters = new HashMap<String,String>();
                for (String pair : req.getRequestURI().getRawQuery().split("&")) {
                    String[] kv = pair.split("=", 2);
                    parameters.put(kv[0], URLDecoder.decode(kv[1], StandardCharsets.UTF_8));
                }
                query.set(parameters);
                byte[] body = "{\"openid\":\"platform-user\",\"session_key\":\"sensitive\",\"errcode\":0}".getBytes(StandardCharsets.UTF_8);
                req.sendResponseHeaders(200, body.length);
                req.getResponseBody().write(body);
            }
        });
        server.start();
        try {
            var exchange = client(APP, KEY, endpoint, "test");
            var id = exchange.exchange("code+/=&");
            assertThat(query.get()).containsExactlyInAnyOrderEntriesOf(Map.of(
                    "appid", APP, "secret", SECRET, "grant_type", "authorization_code", "js_code", "code+/=&"));
            assertThat(id.appId()).isEqualTo(APP);
            assertThat(id.openidHmac()).matches("[a-f0-9]{64}");
            assertThat(exchange.exchange("fresh-code")).isEqualTo(id);
            assertThat(client("second-app", KEY, endpoint, "test").exchange("code").openidHmac()).isNotEqualTo(id.openidHmac());
        } finally {
            server.stop(0);
        }
    }

    @Test
    void rejectsRedirectOrMalformedReplyWithoutReturningUpstreamDetails() throws IOException {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        String origin = "http://127.0.0.1:" + server.getAddress().getPort();
        var redirected = new AtomicInteger();
        server.createContext("/moved", req -> {
            try (req) {
                req.getResponseHeaders().set("Location", origin + "/other");
                req.sendResponseHeaders(302, -1);
            }
        });
        server.createContext("/other", req -> {
            try (req) { redirected.incrementAndGet(); req.sendResponseHeaders(500, -1); }
        });
        server.createContext("/bad", req -> {
            try (req) {
                byte[] body = "{\"openid\":\"private-id\",\"session_key\":\"private-key\",\"errcode\":\"oops\"}".getBytes(StandardCharsets.UTF_8);
                req.sendResponseHeaders(200, body.length);
                req.getResponseBody().write(body);
            }
        });
        server.start();
        try {
            for (String path : new String[]{"/moved", "/bad"}) {
                var failure = assertThrows(ApiException.class, () -> client(APP, KEY, origin + path, "test").exchange("private-code"));
                assertThat(failure.status()).isEqualTo(503);
                assertThat(failure.getCause()).isNull();
                assertThat(failure.getMessage()).doesNotContain("private-code", "private-id", "private-key", SECRET);
            }
            assertThat(redirected.get()).isZero();
        } finally {
            server.stop(0);
        }
    }
}
