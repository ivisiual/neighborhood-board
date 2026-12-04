package com.neighborhood.board.wechat;

import com.neighborhood.board.security.ApiException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.stereotype.Component;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.HexFormat;

@Component
public final class WechatCodeExchange {
    public record Identity(String appId, String openidHmac) {}

    private static final URI OFFICIAL = URI.create("https://api.weixin.qq.com/sns/jscode2session");
    private static final int MAX_RESPONSE = 16 * 1024;
    private final JsonMapper json;
    private final String appId;
    private final String appSecret;
    private final byte[] identityKey;
    private final URI endpoint;

    public WechatCodeExchange(JsonMapper json, Environment environment,
                              @Value("${app.wechat.app-id:}") String appId,
                              @Value("${app.wechat.app-secret:}") String appSecret,
                              @Value("${app.wechat.identity-hmac-key:}") String identityKey,
                              @Value("${app.wechat.code-session-url:}") String endpoint) {
        this.json = json;
        this.appId = appId;
        this.appSecret = appSecret;
        this.identityKey = identityKey.isBlank() ? new byte[0] : identityKey.getBytes(StandardCharsets.UTF_8);
        this.endpoint = resolveEndpoint(endpoint, environment);
    }

    public Identity exchange(String code) {
        if (appId.isBlank() || appId.length() > 64 || appSecret.isBlank() || identityKey.length < 32) {
            throw unavailable();
        }
        String query = "?appid=" + encode(appId) + "&secret=" + encode(appSecret)
                + "&js_code=" + encode(code) + "&grant_type=authorization_code";
        JsonNode reply = request(URI.create(endpoint + query));
        if (reply == null || !reply.isObject()) throw unavailable();
        JsonNode error = reply.get("errcode");
        if (error != null) {
            if (!error.isIntegralNumber() || !error.canConvertToInt()) throw unavailable();
            switch (error.intValue()) {
                case 0 -> { }
                case 40029, 40163, 40226 -> throw ApiException.unauthorized();
                case 45011 -> throw ApiException.rateLimited(60);
                default -> throw unavailable();
            }
        }
        var openid = reply.path("openid");
        var key = reply.path("session_key");
        if (!openid.isString() || openid.asString().isBlank() || !key.isString() || key.asString().isBlank()) {
            throw unavailable();
        }
        return new Identity(appId, digest(openid.asString()));
    }

    private JsonNode request(URI url) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) url.toURL().openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(2500);
            connection.setReadTimeout(4000);
            int status = connection.getResponseCode();
            if (status == 429) throw ApiException.rateLimited(60);
            if (status != 200) throw unavailable();
            try (var stream = connection.getInputStream()) {
                byte[] reply = stream.readNBytes(MAX_RESPONSE + 1);
                if (reply.length > MAX_RESPONSE) throw unavailable();
                return json.readTree(reply);
            }
        } catch (IOException | JacksonException e) {
            // The request URI includes the app secret and the raw response contains platform credentials.
            throw unavailable();
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private String digest(String openid) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(identityKey, "HmacSHA256"));
            byte[] value = (appId + "\u0000" + openid).getBytes(StandardCharsets.UTF_8);
            return HexFormat.of().formatHex(mac.doFinal(value));
        } catch (GeneralSecurityException e) {
            throw unavailable();
        }
    }

    private static URI resolveEndpoint(String configured, Environment environment) {
        if (configured.isBlank() || OFFICIAL.toString().equals(configured)) return OFFICIAL;
        // Only the local HTTP test fixture may replace WeChat. Production never accepts a mock.
        if (environment.acceptsProfiles(Profiles.of("test & !prod"))) {
            URI value = URI.create(configured);
            if ("http".equals(value.getScheme())
                    && ("127.0.0.1".equals(value.getHost()) || "localhost".equals(value.getHost()))
                    && value.getRawUserInfo() == null && value.getRawQuery() == null && value.getRawFragment() == null) {
                return value;
            }
        }
        throw new IllegalStateException("微信换码地址配置无效。");
    }

    private static String encode(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8);
    }

    private static ApiException unavailable() {
        return ApiException.status(503, "SERVICE_UNAVAILABLE", "微信登录服务暂时不可用。");
    }
}
