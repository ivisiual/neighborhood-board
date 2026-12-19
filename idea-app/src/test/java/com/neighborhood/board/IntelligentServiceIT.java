package com.neighborhood.board;

import com.neighborhood.board.admin.AdminDemo;
import com.neighborhood.board.chat.DelegationTokens;
import com.neighborhood.board.chat.FaqIds;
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
import tools.jackson.databind.node.ObjectNode;

import javax.sql.DataSource;
import java.io.IOException;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.security.interfaces.RSAPrivateCrtKey;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * I01 against a real Spring process, the existing Python agent and embedded PostgreSQL.
 * The business clock is frozen at Shanghai noon so the seeded meal is still orderable;
 * delegation tokens use the wall clock inside the application.
 */
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class IntelligentServiceIT {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    private static final UUID COMMUNITY = id(1);
    private static final UUID BUYER = id(101);
    private static final UUID PENDING = id(103);
    private static final UUID VISITOR = id(106);
    private static final UUID REVOKED = id(107);
    private static final UUID LIMITED = id(108);
    private static final UUID OFFER = id(301);
    private static final String AGENT_TOKEN = "agent-service-token-i01-0001";
    private static final String JAVA_TOKEN = "java-service-token-i01-0002";
    private static final String INDEX_TOKEN = "agent-index-token-i01-0003";
    private static final String ISSUER = "neighborhood-board";
    private static final String AGENT_AUDIENCE = "neighborhood-agent";
    private static final String TOOLS_AUDIENCE = "neighborhood-java-tools";
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(3))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();

    private static EmbeddedPostgres postgres;
    private static TcpProxy proxy;
    private static ConfigurableApplicationContext app;
    private static Process python;
    private static int port;
    private static int pythonPort;
    private static Path moduleDir;
    private static Path pythonLog;
    private static Path evidenceFile;
    private static Path privateKeyFile;
    private static RSAPrivateCrtKey privateKey;
    private static LocalDate day;
    private static String noon;
    private static String buyer;
    private static UUID conversationId;
    private static UUID askMessageId;
    private static UUID bookMessageId;
    private static UUID draftId;
    private static UUID orderId;
    private static UUID manualDraftId;
    private static String confirmKey;
    private static ObjectNode evidence;

    @BeforeAll
    static void start() throws Exception {
        try {
            moduleDir = Path.of("").toAbsolutePath();
            day = LocalDate.now(SHANGHAI);
            noon = day + "T12:00:00+08:00";
            pythonPort = freePort();
            Path target = moduleDir.resolve("target");
            Files.createDirectories(target);
            Path keys = target.resolve("i01-keys");
            deleteTree(keys);
            Files.createDirectories(keys);
            privateKeyFile = keys.resolve("delegation-private.pem");
            Path publicKeyFile = keys.resolve("delegation-public.pem");
            writeKeyPair(privateKeyFile, publicKeyFile);
            deleteTree(target.resolve("i01-agent-data"));
            pythonLog = target.resolve("i01-agent.log");
            evidenceFile = target.resolve("i01-evidence.json");
            evidence = JSON.createObjectNode();
            evidence.put("clock", noon);
            evidence.put("shanghaiDate", day.toString());
            evidence.put("model", "mock");
            evidence.put("realModel", realModelNote());
            evidence.put("pythonPortPlanned", pythonPort);
            saveEvidence();

            postgres = EmbeddedPostgres.builder().setPort(0).start();
            proxy = TcpProxy.open("127.0.0.1", postgres.getPort());
            app = new SpringApplicationBuilder(BoardApplication.class)
                    .profiles("test")
                    .run(args(
                            "--app.clock=" + noon,
                            "--app.seed.now=" + noon,
                            "--app.agent.base-url=http://127.0.0.1:" + pythonPort,
                            "--app.agent.service-token=" + AGENT_TOKEN,
                            "--app.agent.index-token=" + INDEX_TOKEN,
                            "--app.agent.java-service-token=" + JAVA_TOKEN,
                            "--app.delegation.issuer=" + ISSUER,
                            "--app.delegation.agent-audience=" + AGENT_AUDIENCE,
                            "--app.delegation.tools-audience=" + TOOLS_AUDIENCE,
                            "--app.delegation.private-key-file=" + privateKeyFile,
                            "--app.delegation.ttl-seconds=90"));
            port = Integer.parseInt(app.getEnvironment().getProperty("local.server.port"));
            startPython(false);
            awaitPython();
            evidence.put("javaPort", port);
            evidence.put("pythonMode", "java");
            saveEvidence();
        } catch (Exception ex) {
            stop();
            throw ex;
        }
    }

    @AfterAll
    static void stop() throws Exception {
        stopPython();
        if (app != null) {
            app.close();
            app = null;
        }
        if (proxy != null) {
            proxy.close();
            proxy = null;
        }
        if (postgres != null) {
            postgres.close();
            postgres = null;
        }
    }

    @Test
    @Order(1)
    void contractAndFaqIdentityMatch() throws Exception {
        UUID conversation = UUID.fromString("11111111-1111-4111-8111-111111111111");
        UUID message = UUID.fromString("22222222-2222-4222-8222-222222222222");
        UUID expected = FaqIds.businessKey(COMMUNITY, BUYER, conversation, message);
        String script = "import uuid; ns=uuid.UUID('bfb72e31-692b-5a21-9d02-d6de7f248943');"
                + "print(uuid.uuid5(ns, '" + COMMUNITY + "/" + BUYER + "/" + conversation + "/" + message + "'.lower()))";
        assertEquals(expected.toString(), pythonOut(script).trim());

        Path scriptPath = moduleDir.resolve("src/test/contracts/harness/verify_i01_openapi.py").normalize();
        ProcessBuilder builder = new ProcessBuilder(
                pythonBinary().toString(), "-B", scriptPath.toString(),
                "--base-url", "http://127.0.0.1:" + port);
        builder.redirectErrorStream(true);
        Process check = builder.start();
        String output = new String(check.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        int code = check.waitFor();
        assertEquals(0, code, output);
        assertTrue(output.contains("PASS public-admin"), output);
        assertTrue(output.contains("PASS internal"), output);
        evidence.put("openapi", output.trim());
        saveEvidence();
    }

    @Test
    @Order(2)
    void mealDraftConfirmAndReplay() throws Exception {
        buyer = persona("approved");
        assertEquals(day.toString(), jdbc().queryForObject(
                "SELECT service_date::text FROM board.meal_offer WHERE id = ?", String.class, OFFER));
        assertEquals(7, remaining());
        assertEquals(0, count("SELECT count(*) FROM board.meal_order"));
        assertEquals(0, count("SELECT count(*) FROM board.order_draft"));

        askMessageId = UUID.randomUUID();
        ObjectNode ask = chatBody(null, askMessageId, "今晚有什么饭");
        HttpResult first = chat(buyer, ask);
        assertEquals(200, first.status, first.body);
        conversationId = UUID.fromString(first.json.path("conversationId").asText());
        assertEquals(askMessageId.toString(), first.json.path("messageId").asText());
        assertEquals("offers", first.json.path("kind").asText(), first.body);
        assertFalse(first.json.has("event"), first.body);
        assertEquals(0, first.json.path("citations").size());
        assertEquals(1, first.json.path("offers").size(), first.body);
        JsonNode card = first.json.path("offers").get(0);
        assertEquals(OFFER.toString(), card.path("offerId").asText());
        assertEquals("番茄牛腩饭", card.path("title").asText());
        assertEquals(1800, card.path("unitPriceFen").asInt());
        assertEquals(7, card.path("remainingQty").asInt());
        assertEquals(day.toString(), card.path("serviceDate").asText());
        assertEquals(List.of("lunch", "dinner"), textValues(card.path("slots")));
        assertEquals("北门取餐台", card.path("pickupNote").asText());
        assertEquals(java.time.Instant.parse(noon).plus(java.time.Duration.ofHours(2)),
                java.time.Instant.parse(card.path("cutoffAt").asText()), card.toString());
        HttpResult live = exchange("GET", "/api/v1/offers?serviceDate=" + day + "&slot=dinner&limit=20",
                null, buyer, null, null, null);
        assertEquals(200, live.status, live.body);
        assertEquals(OFFER.toString(), live.json.path("items").get(0).path("offerId").asText());
        sample("firstQuestion", "POST", "/api/v1/chat/messages", ask, first);

        HttpResult replayAsk = chat(buyer, ask);
        assertEquals(200, replayAsk.status, replayAsk.body);
        assertEquals(conversationId.toString(), replayAsk.json.path("conversationId").asText());
        assertEquals("offers", replayAsk.json.path("kind").asText());
        assertEquals(1, count("SELECT count(*) FROM board.chat_conversation WHERE member_id = ?", BUYER));

        bookMessageId = UUID.randomUUID();
        ObjectNode book = chatBody(conversationId, bookMessageId, "我要订番茄牛腩饭晚餐两份");
        HttpResult draft = chat(buyer, book);
        assertEquals(200, draft.status, draft.body);
        assertEquals("draft", draft.json.path("kind").asText(), draft.body);
        assertFalse(draft.json.has("event"), draft.body);
        JsonNode quote = draft.json.path("draft");
        draftId = UUID.fromString(quote.path("draftId").asText());
        assertEquals(OFFER.toString(), quote.path("offerId").asText());
        assertEquals("番茄牛腩饭", quote.path("title").asText());
        assertEquals("dinner", quote.path("slot").asText());
        assertEquals(2, quote.path("qty").asInt());
        assertEquals(1800, quote.path("unitPriceFen").asInt());
        assertEquals(3600, quote.path("totalFen").asLong());
        assertEquals("agent", quote.path("source").asText());
        assertEquals("北门取餐台", quote.path("pickupNote").asText());
        assertEquals(day.toString(), quote.path("serviceDate").asText());
        assertFalse(quote.path("expiresAt").asText().isBlank());
        assertEquals(7, remaining());
        assertEquals(0, count("SELECT count(*) FROM board.meal_order"));
        assertDraft(draftId, "agent", conversationId);
        sample("draftCard", "POST", "/api/v1/chat/messages", book, draft);

        HttpResult replayDraft = chat(buyer, book);
        assertEquals(200, replayDraft.status, replayDraft.body);
        assertEquals(draftId.toString(), replayDraft.json.path("draft").path("draftId").asText());
        assertEquals(quote.path("expiresAt").asText(), replayDraft.json.path("draft").path("expiresAt").asText());
        assertEquals(1, count("SELECT count(*) FROM board.order_draft"));
        assertEquals(0, count("SELECT count(*) FROM board.meal_order"));
        assertEquals(7, remaining());

        int used = rate(BUYER);
        HttpResult conflict = chat(buyer, chatBody(conversationId, bookMessageId, "我要订番茄牛腩饭午餐一份"));
        assertError(conflict, 409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertEquals(used, rate(BUYER));
        assertEquals(1, count("SELECT count(*) FROM board.order_draft"));

        confirmKey = "confirm-" + UUID.randomUUID();
        HttpResult order = confirm(buyer, draftId, confirmKey);
        assertEquals(200, order.status, order.body);
        orderId = UUID.fromString(order.json.path("orderId").asText());
        assertEquals("SUBMITTED", order.json.path("status").asText());
        assertEquals(3600, order.json.path("totalFen").asLong());
        assertEquals(2, order.json.path("qty").asInt());
        assertEquals("agent", order.json.path("source").asText());
        assertEquals(draftId.toString(), order.json.path("draftId").asText());
        assertEquals(1, count("SELECT count(*) FROM board.meal_order"));
        assertEquals(5, remaining());
        sample("confirm", "POST", "/api/v1/order-drafts/" + draftId + "/confirm", null, order);

        HttpResult confirmReplay = confirm(buyer, draftId, confirmKey);
        assertEquals(200, confirmReplay.status, confirmReplay.body);
        assertEquals(orderId.toString(), confirmReplay.json.path("orderId").asText());
        assertEquals(5, remaining());
        HttpResult listed = exchange("GET", "/api/v1/orders?draftId=" + draftId, null, buyer, null, null, null);
        assertEquals(200, listed.status, listed.body);
        assertTrue(listed.json.path("nextCursor").isNull(), listed.body);
        assertEquals(1, listed.json.path("items").size());
        assertEquals(orderId.toString(), listed.json.path("items").get(0).path("orderId").asText());
        assertEquals(3600, listed.json.path("items").get(0).path("totalFen").asLong());
        sample("lookup", "GET", "/api/v1/orders?draftId=" + draftId, null, listed);
        evidence.put("stockAfterConfirm", 5);
        evidence.put("ordersAfterConfirm", 1);
        saveEvidence();
    }

    @Test
    @Order(3)
    void otherResidentCannotSeeConversation() throws Exception {
        String visitor = sessionFor(VISITOR);
        int before = rate(VISITOR);
        HttpResult hidden = chat(visitor, chatBody(conversationId, UUID.randomUUID(), "今晚有什么饭"));
        assertError(hidden, 404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
        assertEquals(before, rate(VISITOR));
        assertEquals(0, count("SELECT count(*) FROM board.chat_conversation WHERE member_id = ?", VISITOR));
    }

    @Test
    @Order(4)
    void toolAuthAndDraftIdempotency() throws Exception {
        HttpResult missing = tool("GET", "/internal/no-such", null, null, null);
        assertEquals(404, missing.status, missing.body);
        HttpResult wrongMethod = tool("POST", "/internal/tools/offers", "{}", null, null);
        assertEquals(405, wrongMethod.status, wrongMethod.body);
        assertError(exchange("GET", "/internal/tools/offers", null, null, null, null, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        assertError(exchange("GET", "/internal/tools/offers", null, "wrong-service-token-value", null, null, null),
                401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
        assertError(tool("GET", "/internal/tools/offers", null, null, null),
                401, "DELEGATION_REQUIRED", "凭据缺失、无效、过期或账号会话失效。");

        String valid = tokens().issue(BUYER, COMMUNITY, conversationId);
        int signatureStart = valid.lastIndexOf('.') + 1;
        byte[] invalidSignature = Base64.getUrlDecoder().decode(valid.substring(signatureStart));
        invalidSignature[0] ^= 1;
        String broken = valid.substring(0, signatureStart) + encode(invalidSignature);
        assertError(tool("GET", "/internal/tools/offers", null, null, broken),
                401, "INVALID_DELEGATION", "凭据缺失、无效、过期或账号会话失效。");
        assertError(tool("GET", "/internal/tools/offers", null, null, sign(claims("actor.turn offers.read", List.of(AGENT_AUDIENCE), 90))),
                401, "INVALID_DELEGATION", "凭据缺失、无效、过期或账号会话失效。");
        assertError(tool("GET", "/internal/tools/offers", null, null, sign(claims("actor.turn", List.of(AGENT_AUDIENCE, TOOLS_AUDIENCE), 90))),
                403, "FORBIDDEN", "缺少所需权限");
        long past = Instant.now().getEpochSecond() - 180;
        ObjectNode expired = claims("actor.turn offers.read orders.self.read drafts.create",
                List.of(AGENT_AUDIENCE, TOOLS_AUDIENCE), 90);
        expired.put("iat", past);
        expired.put("nbf", past);
        expired.put("exp", past + 30);
        assertError(tool("GET", "/internal/tools/offers", null, null, sign(expired)),
                401, "INVALID_DELEGATION", "凭据缺失、无效、过期或账号会话失效。");
        ObjectNode foreign = claims("actor.turn offers.read orders.self.read drafts.create",
                List.of(AGENT_AUDIENCE, TOOLS_AUDIENCE), 90);
        foreign.put("communityId", id(2).toString());
        assertError(tool("GET", "/internal/tools/offers", null, null, sign(foreign)),
                403, "FORBIDDEN", "缺少所需权限");
        assertError(tool("GET", "/internal/tools/offers", null, null, tokens().issue(PENDING, COMMUNITY, conversationId)),
                403, "MEMBER_PENDING", "住宅申请待审核");

        HttpResult offers = tool("GET", "/internal/tools/offers", null, null, valid);
        assertEquals(200, offers.status, offers.body);
        assertTrue(offers.json.path("nextCursor").isNull());
        assertEquals(OFFER.toString(), offers.json.path("items").get(0).path("offerId").asText());

        String extraKey = "extra-" + UUID.randomUUID();
        String body = "{\"offerId\":\"" + OFFER + "\",\"slot\":\"lunch\",\"qty\":1}";
        HttpResult extra = tool("POST", "/internal/tools/order-drafts", body, extraKey, valid);
        assertEquals(200, extra.status, extra.body);
        assertEquals("agent", extra.json.path("source").asText());
        assertEquals(1800, extra.json.path("totalFen").asLong());
        UUID extraId = UUID.fromString(extra.json.path("draftId").asText());
        HttpResult same = tool("POST", "/internal/tools/order-drafts", body, extraKey, valid);
        assertEquals(200, same.status, same.body);
        assertEquals(extraId.toString(), same.json.path("draftId").asText());
        assertEquals(extra.json.path("expiresAt").asText(), same.json.path("expiresAt").asText());
        assertError(tool("POST", "/internal/tools/order-drafts",
                        "{\"offerId\":\"" + OFFER + "\",\"slot\":\"lunch\",\"qty\":2}", extraKey, valid),
                409, "IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        assertDraft(extraId, "agent", conversationId);
        assertEquals(5, remaining());
        assertEquals(1, count("SELECT count(*) FROM board.meal_order"));
        HttpResult hiddenDraft = tool("GET", "/internal/tools/my-orders?draftId=" + UUID.randomUUID(),
                null, null, valid);
        assertEquals(200, hiddenDraft.status, hiddenDraft.body);
        assertEquals(0, hiddenDraft.json.path("items").size());
        HttpResult own = tool("GET", "/internal/tools/my-orders?draftId=" + draftId, null, null, valid);
        assertEquals(200, own.status, own.body);
        assertEquals(1, own.json.path("items").size());
        assertEquals(orderId.toString(), own.json.path("items").get(0).path("orderId").asText());
    }

    @Test
    @Order(5)
    void revokedResidentLosesChatAndTools() throws Exception {
        String ops = sessionFor(REVOKED);
        HttpResult opened = chat(ops, chatBody(null, UUID.randomUUID(), "今晚有什么饭"));
        assertEquals(200, opened.status, opened.body);
        assertEquals("offers", opened.json.path("kind").asText(), opened.body);
        jdbc().update("UPDATE board.member SET status = 'revoked' WHERE id = ?", REVOKED);
        HttpResult blocked = chat(ops, chatBody(null, UUID.randomUUID(), "还有饭吗"));
        assertError(blocked, 403, "MEMBER_REVOKED", "当前成员资格已撤销");
        assertError(tool("GET", "/internal/tools/offers", null, null,
                        tokens().issue(REVOKED, COMMUNITY, UUID.randomUUID())),
                403, "MEMBER_REVOKED", "当前成员资格已撤销");
    }

    @Test
    @Order(6)
    void draftRetrievalIsPrivateAndReadOnly() throws Exception {
        String path = "/api/v1/admin/knowledge/test";
        String request = """
                {"title":"取餐规则","sections":[{"section":"取餐地点","text":"请在北门\\n公共交接点取餐，不要上门。"}],"query":"怎么取餐"}
                """;
        Desk desk = login("demo-super");
        assertError(exchange(port, "POST", path, request, null, null, null, desk, null, null),
                403, "CSRF_INVALID", "请重新获取 CSRF token");
        for (String query : new String[]{" ", "问".repeat(301)}) {
            assertError(call("POST", path, request.replace("怎么取餐", query), desk, null, null),
                    422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        }
        int before = count("SELECT count(*) FROM board.knowledge_version");
        HttpResult reply = call("POST", path, request, desk, null, null);
        assertEquals(200, reply.status, reply.body);
        assertFalse(reply.json.path("vectorEnabled").asBoolean(true));
        JsonNode hits = reply.json.path("hits");
        assertEquals(1, hits.size(), reply.body);
        assertEquals("取餐地点", hits.get(0).path("section").asText());
        assertEquals("请在北门 公共交接点取餐，不要上门。", hits.get(0).path("quote").asText());
        assertTrue(hits.get(0).path("lexical").asDouble() > 0);
        assertTrue(hits.get(0).path("score").asDouble() > 0);
        assertFalse(hits.get(0).hasNonNull("vector"));
        assertFalse(hits.get(0).has("docId"));
        HttpResult empty = call("POST", path, request.replace("怎么取餐", "天文望远镜"), desk, null, null);
        assertEquals(200, empty.status, empty.body);
        assertEquals(0, empty.json.path("hits").size());
        assertEquals(before, count("SELECT count(*) FROM board.knowledge_version"));
    }

    @Test
    @Order(6)
    void publishedRuleCanBeCitedUntilWithdrawn() throws Exception {
        Desk desk = login("demo-super");
        HttpResult created = call("POST", "/api/v1/admin/knowledge",
                "{\"title\":\"取餐与公共交接\",\"sections\":[{\"section\":\"取餐地点\",\"text\":\"请在公共交接点取餐，不要上门。\"}]}",
                desk, key(), null);
        assertEquals(201, created.status, created.body);
        UUID docId = UUID.fromString(created.json.path("docId").asText());
        assertEquals(1, created.json.path("version").asLong());
        HttpResult published = call("POST", "/api/v1/admin/knowledge/" + docId + "/publish",
                "{\"version\":1}", desk, key(), null);
        assertEquals(202, published.status, published.body);
        assertEquals("ready", published.json.path("indexStatus").asText(), published.body);
        assertEquals(1, published.json.path("publishedVersion").asInt());

        UUID ruleMessage = UUID.randomUUID();
        HttpResult rule = chat(buyer, chatBody(conversationId, ruleMessage, "怎么取餐"));
        assertEquals(200, rule.status, rule.body);
        assertEquals("sources", rule.json.path("kind").asText(), rule.body);
        assertFalse(rule.json.has("event"), rule.body);
        JsonNode citation = rule.json.path("citations").get(0);
        assertEquals(docId.toString(), citation.path("docId").asText());
        assertEquals(1, citation.path("version").asInt());
        assertTrue(citation.path("quote").asText().contains("取餐"), rule.body);
        HttpResult original = exchange("GET", "/api/v1/knowledge/" + docId + "/versions/1", null, buyer, null, null, null);
        assertEquals(200, original.status, original.body);
        assertEquals("取餐与公共交接", original.json.path("title").asText());
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'faq_answered'",
                FaqIds.businessKey(COMMUNITY, BUYER, conversationId, ruleMessage)));
        sample("rule", "POST", "/api/v1/chat/messages", chatBody(conversationId, ruleMessage, "怎么取餐"), rule);

        UUID hello = UUID.randomUUID();
        HttpResult other = chat(buyer, chatBody(null, hello, "你好"));
        assertEquals(200, other.status, other.body);
        UUID second = UUID.fromString(other.json.path("conversationId").asText());
        assertFalse(second.equals(conversationId));
        HttpResult repeated = chat(buyer, chatBody(second, ruleMessage, "怎么取餐"));
        assertEquals(200, repeated.status, repeated.body);
        assertEquals("sources", repeated.json.path("kind").asText(), repeated.body);
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'faq_answered'",
                FaqIds.businessKey(COMMUNITY, BUYER, second, ruleMessage)));

        HttpResult edited = call("PATCH", "/api/v1/admin/knowledge/" + docId,
                "{\"title\":\"取餐与公共交接\",\"sections\":[{\"section\":\"取餐地点\",\"text\":\"新版本尚未发布，请仍到公共交接点取餐。\"}],\"version\":"
                        + published.json.path("version").asLong() + "}",
                desk, key(), null);
        assertEquals(200, edited.status, edited.body);
        assertError(call("POST", "/api/v1/admin/knowledge/" + docId + "/retry",
                        "{\"version\":" + edited.json.path("version").asLong() + "}", desk, key(), null),
                422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
        HttpResult failed = call("POST", "/api/v1/admin/knowledge/" + docId + "/publish",
                "{\"version\":" + edited.json.path("version").asLong() + "}",
                desk, key(), java.util.Map.of("X-Knowledge-Index", "fail"));
        assertEquals(202, failed.status, failed.body);
        assertEquals("failed", failed.json.path("indexStatus").asText(), failed.body);
        assertEquals(1, failed.json.path("publishedVersion").asInt());
        assertEquals(200, exchange("GET", "/api/v1/knowledge/" + docId + "/versions/1", null, buyer, null, null, null).status);
        assertError(exchange("GET", "/api/v1/knowledge/" + docId + "/versions/2", null, buyer, null, null, null),
                404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");

        HttpResult withdrawn = call("POST", "/api/v1/admin/knowledge/" + docId + "/withdraw",
                "{\"version\":" + failed.json.path("version").asLong() + "}", desk, key(), null);
        assertEquals(200, withdrawn.status, withdrawn.body);
        assertTrue(withdrawn.json.path("publishedVersion").isNull(), withdrawn.body);
        assertError(exchange("GET", "/api/v1/knowledge/" + docId + "/versions/1", null, buyer, null, null, null),
                404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");

        HttpResult again = chat(buyer, chatBody(conversationId, ruleMessage, "怎么取餐"));
        assertEquals(200, again.status, again.body);
        assertFalse(again.json.has("event"), again.body);
        assertEquals("fallback", again.json.path("kind").asText(), again.body);
        UUID firstKey = FaqIds.businessKey(COMMUNITY, BUYER, conversationId, ruleMessage);
        assertEquals(1, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'faq_answered'", firstKey));
        assertEquals(0, count("SELECT count(*) FROM board.business_event WHERE business_key = ? AND name = 'faq_unanswered'", firstKey));
        // A failed response may hide a completed remote write. Edits must use a fresh version.
        HttpResult replacement = call("PATCH", "/api/v1/admin/knowledge/" + docId,
                "{\"title\":\"取餐与公共交接\",\"sections\":[{\"section\":\"取餐地点\",\"text\":\"在新交接点取餐。\"}],\"version\":"
                        + withdrawn.json.path("version").asLong() + "}", desk, key(), null);
        assertEquals(200, replacement.status, replacement.body);
        HttpResult restored = call("POST", "/api/v1/admin/knowledge/" + docId + "/publish",
                "{\"version\":" + replacement.json.path("version").asLong() + "}", desk, key(), null);
        assertEquals(3, restored.json.path("publishedVersion").asInt(), restored.body);
        assertEquals(1, count("SELECT count(*) FROM board.knowledge_version WHERE doc_id=? AND version=2 AND index_state='failed'", docId));
        assertEquals(200, call("POST", "/api/v1/admin/knowledge/" + docId + "/withdraw",
                "{\"version\":" + restored.json.path("version").asLong() + "}", desk, key(), null).status);
        evidence.put("buyerRateAfterRules", rate(BUYER));
        saveEvidence();
    }

    @Test
    @Order(6)
    void withdrawnContentRequiresANewVersionBeforePublishingAgain() throws Exception {
        Desk desk = login("demo-super");
        String base = "/api/v1/admin/knowledge";
        HttpResult created = call("POST", base,
                "{\"title\":\"门禁卡办理\",\"sections\":[{\"section\":\"办理处\",\"text\":\"在东门登记。\"}]}",
                desk, key(), null);
        assertEquals(201, created.status, created.body);
        String doc = base + "/" + created.json.path("docId").asText();
        HttpResult published = call("POST", doc + "/publish", "{\"version\":1}", desk, key(), null);
        assertEquals(1, published.json.path("publishedVersion").asInt(), published.body);
        HttpResult withdrawn = call("POST", doc + "/withdraw",
                "{\"version\":" + published.json.path("version").asLong() + "}", desk, key(), null);
        assertEquals(200, withdrawn.status, withdrawn.body);
        long version = withdrawn.json.path("version").asLong();
        HttpResult rejected = call("POST", doc + "/publish", "{\"version\":" + version + "}", desk, key(), null);
        assertEquals(422, rejected.status, rejected.body);
        HttpResult next = call("PATCH", doc,
                "{\"title\":\"门禁卡办理\",\"sections\":[{\"section\":\"办理处\",\"text\":\"在西门登记。\"}],\"version\":"
                        + version + "}", desk, key(), null);
        assertEquals(200, next.status, next.body);
        HttpResult republished = call("POST", doc + "/publish",
                "{\"version\":" + next.json.path("version").asLong() + "}", desk, key(), null);
        assertEquals(2, republished.json.path("publishedVersion").asInt(), republished.body);
        String rules = "/api/v1/knowledge/" + created.json.path("docId").asText() + "/versions/";
        assertEquals(404, exchange("GET", rules + "1", null, buyer, null, null, null).status);
        assertEquals(200, exchange("GET", rules + "2", null, buyer, null, null, null).status);
        assertEquals(200, call("POST", doc + "/withdraw",
                "{\"version\":" + republished.json.path("version").asLong() + "}", desk, key(), null).status);
    }

    @Test
    @Order(7)
    void assistantOffStillAllowsManualDraft() throws Exception {
        int used = rate(BUYER);
        jdbc().update("UPDATE board.feature_flag SET enabled = false WHERE community_id = ? AND code = 'assistant'", COMMUNITY);
        try {
            HttpResult blocked = chat(buyer, chatBody(conversationId, UUID.randomUUID(), "今晚有什么饭"));
            assertError(blocked, 403, "FEATURE_DISABLED", "该功能目前关闭");
            assertEquals(used, rate(BUYER));
            HttpResult draft = exchange("POST", "/api/v1/order-drafts",
                    "{\"offerId\":\"" + OFFER + "\",\"slot\":\"lunch\",\"qty\":1}", buyer, key(), null, null);
            assertEquals(200, draft.status, draft.body);
            assertEquals("manual", draft.json.path("source").asText());
            assertEquals(1800, draft.json.path("totalFen").asLong());
            manualDraftId = UUID.fromString(draft.json.path("draftId").asText());
            assertEquals("manual", jdbc().queryForObject(
                    "SELECT source FROM board.order_draft WHERE id = ?", String.class, manualDraftId));
            assertEquals(0, count("SELECT count(*) FROM board.order_draft WHERE id = ? AND conversation_id IS NOT NULL", manualDraftId));
            assertEquals(5, remaining());
        } finally {
            jdbc().update("UPDATE board.feature_flag SET enabled = true WHERE community_id = ? AND code = 'assistant'", COMMUNITY);
        }
    }

    @Test
    @Order(8)
    void eleventhMessageInTheSameMinuteIsLimited() throws Exception {
        String resident = sessionFor(LIMITED);
        for (int i = 1; i <= 10; i++) {
            HttpResult sent = chat(resident, chatBody(null, UUID.randomUUID(), "你好" + i));
            assertEquals(200, sent.status, sent.body);
        }
        HttpResult limited = chat(resident, chatBody(null, UUID.randomUUID(), "你好11"));
        assertError(limited, 429, "RATE_LIMITED", "请求过多，按 Retry-After 秒数等待。");
        assertTrue(limited.retryAfter >= 1, limited.body);
        assertEquals(60, limited.retryAfter);
        assertEquals(11, rate(LIMITED));
        HttpResult stream = exchange("POST", "/api/v1/chat/messages/stream",
                chatBody(null, UUID.randomUUID(), "你好12").toString(), resident, null, null, null);
        assertError(stream, 429, "RATE_LIMITED", "请求过多，按 Retry-After 秒数等待。");
        assertEquals(60, stream.retryAfter);
    }

    @Test
    @Order(9)
    void pythonDownStillConfirmsTheManualDraft() throws Exception {
        stopPython();
        int faqs = count("SELECT count(*) FROM board.business_event WHERE name IN ('faq_answered','faq_unanswered')");
        int used = rate(BUYER);
        HttpResult down = chat(buyer, chatBody(null, UUID.randomUUID(), "今晚有什么饭"));
        assertError(down, 503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
        assertEquals(faqs, count("SELECT count(*) FROM board.business_event WHERE name IN ('faq_answered','faq_unanswered')"));
        assertEquals(used + 1, rate(BUYER));

        String manualKey = key();
        HttpResult order = confirm(buyer, manualDraftId, manualKey);
        assertEquals(200, order.status, order.body);
        assertEquals("manual", order.json.path("source").asText());
        assertEquals("SUBMITTED", order.json.path("status").asText());
        assertEquals(1800, order.json.path("totalFen").asLong());
        assertEquals(4, remaining());
        HttpResult replay = confirm(buyer, manualDraftId, manualKey);
        assertEquals(order.json.path("orderId").asText(), replay.json.path("orderId").asText());
        HttpResult listed = exchange("GET", "/api/v1/orders?draftId=" + manualDraftId, null, buyer, null, null, null);
        assertEquals(1, listed.json.path("items").size());
        assertEquals(0, count("""
                SELECT count(*) FROM board.order_draft
                 WHERE (source = 'agent') <> (conversation_id IS NOT NULL)
                """));
        evidence.put("stockAfterManualConfirm", 4);
        evidence.put("ordersAfterManualConfirm", count("SELECT count(*) FROM board.meal_order"));
        evidence.put("buyerRateAtEnd", rate(BUYER));
        evidence.put("degradeTraceId", down.traceId);
        saveEvidence();
        noteRealModel();
    }

    private static void noteRealModel() throws Exception {
        String provider = System.getenv("LLM_PROVIDER");
        String key = System.getenv("LLM_API_KEY");
        String model = System.getenv("LLM_MODEL");
        boolean configured = key != null && !key.isBlank()
                && provider != null && !provider.isBlank() && !"mock".equals(provider)
                && model != null && !model.isBlank();
        if (!configured) {
            evidence.put("realModelRound", "待验: 未配置已授权的真实模型");
            saveEvidence();
            return;
        }
        try {
            startPython(true);
            awaitPython();
            HttpResult extra = chat(sessionForRealModel(), chatBody(null, UUID.randomUUID(), "今晚有什么饭"));
            evidence.put("realModelRound", extra.status + " " + extra.json.path("kind").asText(""));
            evidence.put("realModelProvider", provider);
        } catch (Exception ex) {
            evidence.put("realModelRound", "失败: " + ex.getClass().getSimpleName());
            evidence.put("realModelProvider", provider);
        } finally {
            stopPython();
            saveEvidence();
        }
    }

    private static String realModelNote() {
        String provider = System.getenv("LLM_PROVIDER");
        String key = System.getenv("LLM_API_KEY");
        String model = System.getenv("LLM_MODEL");
        if (key == null || key.isBlank() || provider == null || provider.isBlank() || "mock".equals(provider)
                || model == null || model.isBlank()) {
            return "待验: 未配置已授权的真实模型";
        }
        return "已配置 " + provider + "，验收进程强制 mock，另跑一轮";
    }

    private static void startPython(boolean realModel) throws Exception {
        stopPython();
        Path data = moduleDir.resolve("target/i01-agent-data");
        if (!realModel) {
            deleteTree(data);
        }
        Files.createDirectories(data);
        ProcessBuilder builder = new ProcessBuilder(
                pythonBinary().toString(), "src/main.py", "serve", "--port", Integer.toString(pythonPort));
        builder.directory(moduleDir.resolve("../ai-agent").normalize().toFile());
        builder.redirectErrorStream(true);
        builder.redirectOutput(ProcessBuilder.Redirect.appendTo(pythonLog.toFile()));
        builder.environment().put("PYTHONUNBUFFERED", "1");
        builder.environment().put("AGENT_MODE", "java");
        builder.environment().put("LLM_PROVIDER", realModel ? System.getenv("LLM_PROVIDER") : "mock");
        builder.environment().put("AGENT_SERVICE_TOKEN", AGENT_TOKEN);
        builder.environment().put("JAVA_SERVICE_TOKEN", JAVA_TOKEN);
        builder.environment().put("AGENT_INDEX_TOKEN", INDEX_TOKEN);
        builder.environment().put("JAVA_BASE_URL", "http://127.0.0.1:" + port);
        builder.environment().put("JAVA_DELEGATION_PUBLIC_KEY_FILE",
                moduleDir.resolve("target/i01-keys/delegation-public.pem").toString());
        builder.environment().put("JAVA_DELEGATION_ISSUER", ISSUER);
        builder.environment().put("AGENT_DELEGATION_AUDIENCE", AGENT_AUDIENCE);
        builder.environment().put("AGENT_DATA_DIR", data.toString());
        python = builder.start();
    }

    private static void awaitPython() throws Exception {
        long deadline = System.nanoTime() + Duration.ofSeconds(30).toNanos();
        String last = "";
        while (System.nanoTime() < deadline) {
            if (!python.isAlive()) {
                throw new IllegalStateException("Python 退出 " + python.exitValue() + "\n" + tail(pythonLog));
            }
            try {
                HttpResult health = exchange(pythonPort, "GET", "/healthz", null, null, null, null, null);
                if (health.status == 200 && "java".equals(health.json.path("mode").asText())) {
                    return;
                }
                last = health.body;
            } catch (IOException ignored) {
                last = ignored.getMessage();
            }
            Thread.sleep(200);
        }
        throw new IllegalStateException("Python 健康检查超时 " + last + "\n" + tail(pythonLog));
    }

    private static void stopPython() throws Exception {
        if (python == null) {
            return;
        }
        python.descendants().forEach(ProcessHandle::destroy);
        python.destroy();
        if (!python.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)) {
            python.descendants().forEach(ProcessHandle::destroyForcibly);
            python.destroyForcibly();
            python.waitFor(5, java.util.concurrent.TimeUnit.SECONDS);
        }
        python = null;
    }

    @Test
    @Order(10)
    void visiblePostFeedUsesResidentScopePublicationTimeAndBoundCursors() throws Exception {
        String route = "/internal/tools/posts";
        String recent = route + "?mode=history&sinceDate=" + day.minusDays(9);
        UUID conversation = UUID.randomUUID();
        String resident = tokens().issue(BUYER, COMMUNITY, conversation);
        UUID otherMember = id(105);
        String visitor = tokens().issue(otherMember, id(2), conversation);
        assertEquals(401, exchange("GET", recent, null, null, null, null, null).status);
        assertEquals(401, tool("GET", recent, null, null, null).status);
        // Narrow the issued token to the previous set of scopes using the integration test signing key.
        ObjectNode narrow = (ObjectNode) JSON.readTree(Base64.getUrlDecoder().decode(resident.split("\\.")[1]));
        narrow.put("scope", "actor.turn offers.read");
        assertEquals(403, tool("GET", recent, null, null, sign(narrow)).status);
        assertEquals(403, tool("GET", recent, null, null, tokens().issue(BUYER, id(2), conversation)).status);
        assertEquals(403, tool("GET", recent, null, null, tokens().issue(PENDING, COMMUNITY, conversation)).status);
        assertError(tool("GET", route, null, null, resident), 400, "INVALID_REQUEST", "请求格式、筛选区间或游标无效。");
        assertEquals(400, tool("GET", route + "?mode=other", null, null, resident).status);
        assertEquals(400, tool("GET", recent + "&limit=101", null, null, resident).status);
        assertEquals(400, tool("GET", recent + "&cursor=malformed", null, null, resident).status);

        var start = day.minusDays(9).atStartOfDay(SHANGHAI).toOffsetDateTime();
        UUID current = fixturePost(COMMUNITY, BUYER, "open", start, null);
        UUID closed = fixturePost(COMMUNITY, BUYER, "closed", start, null);
        UUID expired = fixturePost(COMMUNITY, BUYER, "open", start, start.plusDays(1));
        UUID hidden = fixturePost(COMMUNITY, BUYER, "hidden", start, null);
        UUID tooOld = fixturePost(COMMUNITY, BUYER, "open", start.minusNanos(1000), null);
        UUID future = fixturePost(COMMUNITY, BUYER, "open", day.plusDays(1).atStartOfDay(SHANGHAI).toOffsetDateTime(), null);
        UUID foreign = fixturePost(id(2), otherMember, "open", start, null);

        HttpResult first = tool("GET", recent + "&limit=1", null, null, resident);
        assertEquals(200, first.status, first.body);
        String cursor = first.json.path("nextCursor").asText();
        assertFalse(cursor.isBlank());
        assertEquals(400, tool("GET", recent + "&limit=1&cursor=" + cursor, null, null, visitor).status);
        assertEquals(400, tool("GET", recent.replace("history", "current") + "&cursor=" + cursor, null, null, resident).status);

        var history = postIds(recent + "&limit=2", resident);
        assertTrue(history.containsAll(List.of(current, closed, expired)));
        assertTrue(java.util.Collections.disjoint(history, List.of(hidden, foreign, tooOld, future)));
        var available = postIds(recent.replace("history", "current"), resident);
        assertTrue(available.contains(current));
        assertTrue(java.util.Collections.disjoint(available, List.of(closed, expired, hidden, foreign, tooOld, future)));
        var other = postIds(recent, visitor);
        assertTrue(other.contains(foreign));
        assertTrue(java.util.Collections.disjoint(other, List.of(current, closed, expired, hidden, tooOld, future)));
    }

    @Test
    @Order(11)
    void adminCanRestorePublishedRuleAfterAgentLosesItsIndex() throws Exception {
        startPython(false);
        awaitPython();
        Desk desk = login("demo-super");
        HttpResult created = call("POST", "/api/v1/admin/knowledge",
                "{\"title\":\"取餐与公共交接\",\"sections\":[{\"section\":\"取餐地点\",\"text\":\"请在北门公共交接点取餐。\"}]}",
                desk, key(), null);
        assertEquals(201, created.status, created.body);
        String id = created.json.path("docId").asText();
        String path = "/api/v1/admin/knowledge/" + id;
        HttpResult published = call("POST", path + "/publish", "{\"version\":1}", desk, key(), null);
        assertEquals(202, published.status, published.body);
        assertEquals("ready", published.json.path("indexStatus").asText());
        assertEquals(1, published.json.path("publishedVersion").asInt());
        String body = "{\"version\":" + published.json.path("version").asLong() + "}";
        String requestKey = key();
        stopPython();
        assertError(call("POST", path + "/retry", body, desk, requestKey, null),
                503, "SERVICE_UNAVAILABLE", "知识索引同步失败，已发布版本保持不变，请稍后重试。");
        assertEquals(published.json, call("GET", path, null, desk, null, null).json);

        // Restart with an empty Agent data directory while keeping Java and PostgreSQL running.
        startPython(false);
        awaitPython();
        String resident = insertSession(VISITOR, "member-reindex-" + UUID.randomUUID());
        HttpResult missing = chat(resident, chatBody(null, UUID.randomUUID(), "怎么取餐"));
        assertEquals("fallback", missing.json.path("kind").asText(), missing.body);
        HttpResult synced = call("POST", path + "/retry", body, desk, requestKey, null);
        assertEquals(202, synced.status, synced.body);
        assertEquals(published.json, synced.json);
        HttpResult replay = call("POST", path + "/retry", body, desk, requestKey,
                java.util.Map.of("X-Knowledge-Index", "fail"));
        assertEquals(202, replay.status, replay.body);
        assertEquals(published.json, replay.json);
        assertEquals(1, count("SELECT count(*) FROM board.admin_audit WHERE object_id = ? AND action = 'knowledge.retry'", id));
        HttpResult restored = chat(resident, chatBody(null, UUID.randomUUID(), "怎么取餐"));
        assertEquals("sources", restored.json.path("kind").asText(), restored.body);
        JsonNode citation = restored.json.path("citations").get(0);
        assertEquals(id, citation.path("docId").asText());
        assertEquals(1, citation.path("version").asInt());
        assertTrue(citation.path("quote").asText().contains("北门"), restored.body);
    }

    @Test
    @Order(12)
    void menuHistoryRequiresOffersReadAndValidShanghaiDay() throws Exception {
        String route = "/internal/tools/menu-history";
        String today = route + "?serviceDate=" + day;
        UUID conversation = UUID.randomUUID();
        String resident = tokens().issue(BUYER, COMMUNITY, conversation);
        assertEquals(401, exchange("GET", today, null, null, null, resident, null).status);
        assertEquals(401, tool("GET", today, null, null, null).status);
        ObjectNode claims = (ObjectNode) JSON.readTree(Base64.getUrlDecoder().decode(resident.split("\\.")[1]));
        claims.put("scope", "posts.read");
        assertEquals(403, tool("GET", today, null, null, sign(claims)).status);
        assertEquals(403, tool("GET", today, null, null, tokens().issue(PENDING, COMMUNITY, conversation)).status);
        assertEquals(403, tool("GET", today, null, null, tokens().issue(BUYER, id(2), conversation)).status);
        for (String query : List.of("", "?serviceDate=", "?serviceDate=2026-02-30", "?serviceDate=0000-01-01",
                "?serviceDate=" + day.plusDays(1), "?serviceDate=" + day + "&limit=0",
                "?serviceDate=" + day + "&limit=101", "?serviceDate=" + day + "&cursor=bogus")) {
            assertEquals(400, tool("GET", route + query, null, null, resident).status, query);
        }
        claims.put("scope", "offers.read");
        historyMeal(COMMUNITY, id(102), "恰到截单", day, "open", true);
        historyMeal(COMMUNITY, id(102), "已关闭", day, "closed", true);
        HttpResult page = tool("GET", today, null, null, sign(claims));
        assertEquals(200, page.status, page.body);
        var titles = new java.util.HashSet<String>();
        for (JsonNode item : page.json.path("items")) {
            assertEquals(java.util.Set.of("title", "serviceDate", "slots", "unitPriceFen"), item.propertyNames());
            titles.add(item.path("title").asText());
        }
        assertEquals(java.util.Set.of("已过截单时间的餐食", "已售罄的餐食", "恰到截单"), titles);
        JsonNode schema = exchange("GET", "/v3/api-docs/internal", null, null, null, null, null)
                .json.path("paths").path(route).path("get");
        assertEquals("offers.read", schema.path("x-required-scope").asText());
        assertEquals(2, schema.path("security").get(0).size());
    }

    @Test
    @Order(13)
    void menuHistoryPaginatesBySupplyDayAndRechecksVisibility() throws Exception {
        UUID conversation = UUID.randomUUID();
        String resident = tokens().issue(BUYER, COMMUNITY, conversation);
        LocalDate yesterday = day.minusDays(1);
        String route = "/internal/tools/menu-history?serviceDate=";
        String query = route + yesterday + "&limit=1";
        UUID seller = id(102);
        historyMeal(COMMUNITY, seller, "昨日午餐", yesterday, "open", true);
        historyMeal(COMMUNITY, seller, "昨日晚餐", yesterday, "open", true);
        historyMeal(COMMUNITY, seller, "已隐藏", yesterday, "hidden", true);
        historyMeal(COMMUNITY, seller, "禁用", yesterday, "open", false);
        historyMeal(id(2), id(105), "外小区", yesterday, "open", true);
        historyMeal(COMMUNITY, seller, "前日午餐", yesterday.minusDays(1), "open", true);
        HttpResult first = tool("GET", query, null, null, resident);
        assertEquals(200, first.status, first.body);
        assertEquals(1, first.json.path("items").size());
        JsonNode meal = first.json.path("items").get(0);
        assertEquals(yesterday.toString(), meal.path("serviceDate").asText());
        assertEquals(1685, meal.path("unitPriceFen").asInt());
        assertEquals(JSON.readTree("[\"dinner\"]"), meal.path("slots"));
        String suffix = "&cursor=" + first.json.path("nextCursor").asText();
        HttpResult last = tool("GET", query + suffix, null, null, resident);
        assertEquals(1, last.json.path("items").size(), last.body);
        assertTrue(last.json.path("nextCursor").isNull());
        assertEquals(java.util.Set.of("昨日午餐", "昨日晚餐"), java.util.Set.of(
                meal.path("title").asText(), last.json.path("items").get(0).path("title").asText()));
        assertEquals(400, tool("GET", route + day + suffix, null, null, resident).status);
        assertEquals(400, tool("GET", query + suffix, null, null, tokens().issue(seller, COMMUNITY, conversation)).status);
        String altered = suffix.substring(0, suffix.length() - 1) + (suffix.endsWith("0") ? "1" : "0");
        assertEquals(400, tool("GET", query + altered, null, null, resident).status);
        HttpResult available = tool("GET", "/internal/tools/offers?serviceDate=" + yesterday, null, null, resident);
        assertEquals(200, available.status);
        assertEquals(0, available.json.path("items").size());
        jdbc().update("UPDATE board.member SET status='revoked' WHERE id=?", seller);
        try {
            assertEquals(403, tool("GET", query, null, null, tokens().issue(seller, COMMUNITY, conversation)).status);
            HttpResult revoked = tool("GET", query + suffix, null, null, resident);
            assertEquals(200, revoked.status);
            assertTrue(revoked.json.path("items").isEmpty());
        } finally {
            jdbc().update("UPDATE board.member SET status='approved' WHERE id=?", seller);
        }
    }

    @Test
    @Order(14)
    void streamAndLegacyShareOneRealAgentDraft() throws Exception {
        String resident = insertSession(VISITOR, "stream-" + UUID.randomUUID());
        var message = chatBody(null, UUID.randomUUID(), "我要订番茄牛腩饭晚餐两份");
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/chat/messages/stream"))
                .timeout(Duration.ofSeconds(25)).header("Authorization", "Bearer " + resident)
                .header("Content-Type", "application/json").header("Accept", "application/x-ndjson")
                .POST(HttpRequest.BodyPublishers.ofString(message.toString())).build();
        int drafts = count("SELECT count(*) FROM board.order_draft");
        int orders = count("SELECT count(*) FROM board.meal_order");
        int stock = remaining();
        var result = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
        assertEquals(200, result.statusCode(), result.body());
        var frames = result.body().lines().map(JSON::readTree).toList();
        assertEquals("start", frames.getFirst().path("type").asString());
        assertEquals("done", frames.getLast().path("type").asString(), result.body());
        for (var frame : frames.subList(0, frames.size() - 1)) {
            assertFalse(frame.has("draft") || frame.has("reply") || frame.has("event"));
        }
        var reply = frames.getLast().path("reply");
        assertEquals("draft", reply.path("kind").asString(), result.body());
        assertFalse(reply.has("event"));
        var replay = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
        assertEquals(200, replay.statusCode());
        var end = replay.body().lines().map(JSON::readTree).toList().getLast();
        assertEquals("done", end.path("type").asString());
        assertEquals(reply.at("/draft/draftId"), end.at("/reply/draft/draftId"));
        HttpResult retry = chat(resident, message);
        assertEquals(200, retry.status, retry.body);
        assertEquals(reply.at("/draft/draftId"), retry.json.at("/draft/draftId"));
        assertEquals(drafts + 1, count("SELECT count(*) FROM board.order_draft"));
        assertEquals(orders, count("SELECT count(*) FROM board.meal_order"));
        assertEquals(stock, remaining());
    }

    @Test
    @Order(15)
    void mealPopularityRequiresAuthorizedResidentAndBoundedDates() throws Exception {
        String route = "/internal/tools/meal-popularity";
        String valid = route + "?fromDate=" + day.minusDays(30) + "&toDate=" + day;
        UUID conversation = UUID.randomUUID();
        String resident = tokens().issue(BUYER, COMMUNITY, conversation);
        assertEquals(401, exchange("GET", valid, null, null, null, resident, null).status);
        assertEquals(401, tool("GET", valid, null, null, null).status);
        ObjectNode claims = (ObjectNode) JSON.readTree(Base64.getUrlDecoder().decode(resident.split("\\.")[1]));
        claims.put("scope", "orders.self.read posts.read");
        assertEquals(403, tool("GET", valid, null, null, sign(claims)).status);
        assertEquals(403, tool("GET", valid, null, null, tokens().issue(PENDING, COMMUNITY, conversation)).status);
        assertEquals(403, tool("GET", valid, null, null, tokens().issue(BUYER, id(2), conversation)).status);
        claims.put("scope", "offers.read");
        assertEquals(200, tool("GET", valid, null, null, sign(claims)).status);
        for (String query : List.of("", "?fromDate=" + day, "?toDate=" + day,
                "?fromDate=2026-02-30&toDate=" + day, "?fromDate=0000-01-01&toDate=0000-01-02",
                "?fromDate=" + day.minusDays(31) + "&toDate=" + day,
                "?fromDate=" + day + "&toDate=" + day.minusDays(1),
                "?fromDate=" + day + "&toDate=" + day.plusDays(1),
                "?fromDate=" + day + "&toDate=" + day + "&slot=breakfast")) {
            assertEquals(400, tool("GET", route + query, null, null, resident).status, query);
        }
        JsonNode schema = exchange("GET", "/v3/api-docs/internal", null, null, null, null, null)
                .json.path("paths").path(route).path("get");
        assertEquals("offers.read", schema.path("x-required-scope").asText());
        assertEquals(2, schema.path("security").get(0).size());
    }

    @Test
    @Order(16)
    void mealPopularityRanksVisiblePortionsByShanghaiSubmissionDateWithoutDisclosingOrders() throws Exception {
        LocalDate target = day.minusDays(5);
        var start = target.atStartOfDay(SHANGHAI).toOffsetDateTime();
        var tomorrow = target.plusDays(1);
        UUID seller = id(102);
        String resident = tokens().issue(VISITOR, COMMUNITY, UUID.randomUUID());
        String path = "/internal/tools/meal-popularity?fromDate=" + target + "&toDate=" + target;
        var dinner = path + "&slot=dinner";
        var empty = JSON.readTree("{\"items\":[],\"nextCursor\":null}");
        assertEquals(empty, tool("GET", path, null, null, resident).json);
        // Two independent offers for the same dish, one completed and one still submitted.
        var completed = bookMeal(historyMeal(COMMUNITY, seller, "香菇鸡饭", tomorrow, "open", true), BUYER, 2, start);
        jdbc().update("UPDATE board.meal_order SET status='COMPLETED',completed_at=? WHERE id=?",
                start.plusHours(1), completed);
        bookMeal(historyMeal(COMMUNITY, seller, "香菇鸡饭", tomorrow, "open", true), BUYER, 2, start.plusDays(1).minusSeconds(1));
        bookMeal(historyMeal(COMMUNITY, seller, "鱼香肉丝饭", tomorrow, "open", true), BUYER, 4, start);
        bookMeal(historyMeal(COMMUNITY, seller, "时蔬饭", tomorrow, "open", true), BUYER, 3, start);
        var other = historyMeal(COMMUNITY, seller, "小炒黄牛肉", tomorrow, "open", true);
        bookMeal(other, BUYER, 1, start);
        bookMeal(other, BUYER, 5, start.minusSeconds(1));
        bookMeal(other, BUYER, 5, start.plusDays(1));
        var cancelled = bookMeal(other, BUYER, 5, start);
        jdbc().update("UPDATE board.meal_order SET status='CANCELLED',cancelled_at=? WHERE id=?",
                start.plusHours(1), cancelled);
        bookMeal(historyMeal(COMMUNITY, seller, "已隐藏", tomorrow, "hidden", true), BUYER, 5, start);
        bookMeal(historyMeal(COMMUNITY, seller, "已关闭", tomorrow, "closed", true), BUYER, 5, start);
        bookMeal(historyMeal(COMMUNITY, seller, "停用", tomorrow, "open", false), BUYER, 5, start);
        var otherBuyer = jdbc().queryForObject("""
                INSERT INTO board.member(community_id,identity_id,nickname,status,source)
                SELECT ?,identity_id,'外区买家','approved','direct' FROM board.member WHERE id=? RETURNING id
                """, UUID.class, id(2), BUYER);
        bookMeal(historyMeal(id(2), id(105), "外区", tomorrow, "open", true), otherBuyer, 5, start);
        var expected = JSON.readTree("""
                {"items":[{"title":"香菇鸡饭","rank":1},{"title":"鱼香肉丝饭","rank":1},{"title":"时蔬饭","rank":2}],"nextCursor":null}
                """);
        assertEquals(expected, tool("GET", path, null, null, resident).json);
        assertEquals(expected, tool("GET", dinner, null, null, resident).json);
        assertEquals(empty, tool("GET", path + "&slot=lunch", null, null, resident).json);
        // Over the past week the two orders straddling the daily boundaries count too.
        var session = insertSession(VISITOR, "popularity-" + UUID.randomUUID());
        String daily = "/api/v1/meal-rankings?date=" + target;
        var ranked = JSON.readTree("""
                {"date":"%s","slot":null,"items":[
                  {"title":"香菇鸡饭","rank":1,"portions":4},
                  {"title":"鱼香肉丝饭","rank":1,"portions":4},
                  {"title":"时蔬饭","rank":2,"portions":3}]}
                """.formatted(target));
        assertEquals(401, exchange("GET", daily, null, null, null, null, null).status);
        String pending = insertSession(PENDING, "waiting-" + UUID.randomUUID());
        assertEquals(403, exchange("GET", daily, null, pending, null, null, null).status);
        for (String invalid : List.of("", "?date=2026-02-30", "?date=" + day.plusDays(1),
                "?date=" + day + "&slot=breakfast", "?date=" + day + "&slot=")) {
            assertEquals(400, exchange("GET", "/api/v1/meal-rankings" + invalid, null, session, null, null, null).status);
        }
        assertEquals(ranked, exchange("GET", daily, null, session, null, null, null).json);
        assertEquals(((ObjectNode) ranked).put("slot", "dinner"),
                exchange("GET", daily + "&slot=dinner", null, session, null, null, null).json);
        assertEquals(JSON.readTree("""
                {"date":"%s","slot":"lunch","items":[]}
                """.formatted(target)), exchange("GET", daily + "&slot=lunch", null, session, null, null, null).json);
        var result = chat(session, chatBody(null, UUID.randomUUID(), "最近小区里什么吃的最火"));
        assertEquals(200, result.status, result.body);
        assertEquals("text", result.json.path("kind").asText(), result.body);
        String answer = result.json.path("text").asText();
        assertTrue(answer.contains("小炒黄牛肉") && answer.indexOf("小炒黄牛肉") < answer.indexOf("香菇鸡饭"), answer);
        assertFalse(result.json.has("draft") || result.json.has("offers"), result.body);
        assertFalse(answer.contains("已隐藏") || answer.contains("外区"), answer);
        jdbc().update("UPDATE board.member SET status='revoked' WHERE id=?", seller);
        try {
            assertEquals(empty, tool("GET", dinner, null, null, resident).json);
            assertEquals(0, exchange("GET", daily, null, session, null, null, null).json.required("items").size());
        } finally {
            jdbc().update("UPDATE board.member SET status='approved' WHERE id=?", seller);
        }
    }

    private static UUID bookMeal(UUID offer, UUID buyer, int qty, java.time.OffsetDateTime submitted) {
        return jdbc().queryForObject("""
                WITH draft AS (
                    INSERT INTO board.order_draft(community_id,buyer_id,offer_id,seller_id,title,service_date,
                        cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source,created_at,expires_at,
                        request_key,request_hash)
                    SELECT o.community_id,?,o.id,o.seller_id,p.title,o.service_date,o.cutoff_at,o.pickup_note,
                           'dinner',?,o.unit_price_fen,o.terms_version,'manual',?,?,?,?
                      FROM board.meal_offer o JOIN board.post p ON o.post_id=p.id WHERE o.id=? RETURNING *
                )
                INSERT INTO board.meal_order(community_id,draft_id,buyer_id,seller_id,offer_id,title,service_date,
                    cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source,submitted_at)
                SELECT community_id,id,buyer_id,seller_id,offer_id,title,service_date,
                       cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source,? FROM draft RETURNING id
                """, UUID.class, buyer, qty, submitted.minusMinutes(1), submitted.plusMinutes(1), key(),
                new byte[32], offer, submitted);
    }

    private static UUID historyMeal(UUID community, UUID seller, String title, LocalDate serviceDay,
                                    String state, boolean enabled) {
        var cutoff = serviceDay.atTime(12, 0).atZone(SHANGHAI).toOffsetDateTime();
        return jdbc().queryForObject("""
                WITH posted AS (
                    INSERT INTO board.post(community_id,owner_id,category,title,body,state,created_at,service_date,
                                           slots,cutoff_at,request_key)
                    VALUES(?,?,'meal',?,'测试',?,?,?,ARRAY['dinner'],?,?)
                    RETURNING *
                )
                INSERT INTO board.meal_offer(community_id,post_id,seller_id,service_date,slots,cutoff_at,
                                             unit_price_fen,remaining_qty,pickup_note,enabled)
                SELECT community_id,id,owner_id,service_date,slots,cutoff_at,1685,5,'不得回传',? FROM posted
                RETURNING id
                """, UUID.class, community, seller, title, state, cutoff.minusDays(2), serviceDay, cutoff, key(), enabled);
    }

    private static UUID fixturePost(UUID community, UUID owner, String state, java.time.OffsetDateTime created,
                                    java.time.OffsetDateTime cutoff) {
        UUID post = UUID.randomUUID();
        jdbc().update("""
                INSERT INTO board.post(id,community_id,owner_id,category,title,body,state,created_at,cutoff_at,request_key)
                VALUES(?,?,?,'idle','住户证据测试','公开的帖子文本',?,?,?,?)
                """, post, community, owner, state, created, cutoff, post.toString());
        return post;
    }

    private static java.util.Set<UUID> postIds(String route, String token) throws Exception {
        var ids = new java.util.HashSet<UUID>();
        String cursor = null;
        do {
            HttpResult response = tool("GET", route + (cursor == null ? "" : "&cursor=" + cursor), null, null, token);
            assertEquals(200, response.status, response.body);
            for (JsonNode item : response.json.path("items")) {
                assertEquals(java.util.Set.of("postId", "title", "body", "category", "state", "createdAt", "serviceDate",
                        "cutoffAt"), item.propertyNames());
                assertTrue(ids.add(UUID.fromString(item.path("postId").asText())), "duplicate post across pages");
            }
            cursor = response.json.path("nextCursor").asString(null);
        } while (cursor != null);
        return ids;
    }

    private static ObjectNode claims(String scope, List<String> audience, int ttlSeconds) {
        long now = Instant.now().getEpochSecond();
        ObjectNode payload = JSON.createObjectNode();
        payload.put("iss", ISSUER);
        var aud = payload.putArray("aud");
        audience.forEach(aud::add);
        payload.put("sub", BUYER.toString());
        payload.put("communityId", COMMUNITY.toString());
        payload.put("conversationId", conversationId.toString());
        payload.put("scope", scope);
        payload.put("iat", now);
        payload.put("nbf", now);
        payload.put("exp", now + ttlSeconds);
        return payload;
    }

    private static String sign(ObjectNode payload) throws Exception {
        String header = encode("{\"alg\":\"RS256\",\"typ\":\"JWT\"}".getBytes(StandardCharsets.UTF_8));
        String body = encode(JSON.writeValueAsBytes(payload));
        Signature signature = Signature.getInstance("SHA256withRSA");
        signature.initSign(privateKey);
        signature.update((header + "." + body).getBytes(StandardCharsets.US_ASCII));
        return header + "." + body + "." + encode(signature.sign());
    }

    private static ObjectNode chatBody(UUID conversation, UUID messageId, String text) {
        ObjectNode body = JSON.createObjectNode();
        if (conversation != null) {
            body.put("conversationId", conversation.toString());
        }
        body.put("messageId", messageId.toString());
        body.put("text", text);
        return body;
    }

    private static HttpResult chat(String token, ObjectNode body) throws Exception {
        return exchange(port, "POST", "/api/v1/chat/messages", JSON.writeValueAsString(body), token, null, null, null);
    }

    private static HttpResult confirm(String token, UUID id, String idempotencyKey) throws Exception {
        return exchange(port, "POST", "/api/v1/order-drafts/" + id + "/confirm", null, token, idempotencyKey, null, null);
    }

    private static HttpResult tool(String method, String path, String json, String idempotencyKey, String delegation)
            throws Exception {
        return exchange(port, method, path, json, JAVA_TOKEN, idempotencyKey, delegation, null);
    }

    private static void assertDraft(UUID id, String source, UUID conversation) {
        String actualSource = jdbc().queryForObject("SELECT source FROM board.order_draft WHERE id = ?", String.class, id);
        String actualConversation = jdbc().queryForObject(
                "SELECT conversation_id::text FROM board.order_draft WHERE id = ?", String.class, id);
        assertEquals(source, actualSource);
        assertEquals(conversation.toString(), actualConversation);
    }

    private static void assertError(HttpResult result, int status, String code, String message) {
        assertEquals(status, result.status, result.body);
        assertNotNull(result.json, result.body);
        assertEquals(code, result.json.path("code").asText(), result.body);
        assertEquals(message, result.json.path("message").asText(), result.body);
        assertFalse(result.json.path("traceId").asText().isBlank(), result.body);
        assertEquals(3, result.json.size(), result.body);
    }

    private static void sample(String name, String method, String path, JsonNode request, HttpResult result) {
        ObjectNode sample = evidence.putObject(name);
        sample.put("method", method);
        sample.put("path", path);
        sample.put("status", result.status);
        sample.put("traceId", result.traceId == null ? "" : result.traceId);
        if (request != null) {
            sample.set("request", request);
        }
        if (result.json != null) {
            sample.set("response", result.json);
        }
        saveEvidence();
    }

    private static void saveEvidence() {
        try {
            Files.writeString(evidenceFile, JSON.writerWithDefaultPrettyPrinter().writeValueAsString(evidence));
        } catch (IOException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static String persona(String name) throws Exception {
        HttpResult result = exchange(port, "POST", "/api/v1/dev/sessions",
                "{\"persona\":\"" + name + "\"}", null, null, null, null);
        assertEquals(200, result.status, result.body);
        return result.json.path("accessToken").asText();
    }

    private static String sessionForRealModel() {
        return insertSession(VISITOR, "member-real-" + UUID.randomUUID());
    }

    private static String sessionFor(UUID memberId) {
        return insertSession(memberId, "member-" + memberId);
    }

    private static String insertSession(UUID memberId, String token) {
        byte[] hash = new TokenHasher("test-only-session-key-32b").hash(token);
        jdbc().update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at)
                SELECT community_id, identity_id, id, ?, TIMESTAMP '2020-01-01 00:00:00+00', TIMESTAMP '2099-01-01 00:00:00+00'
                  FROM board.member WHERE id = ?
                """, hash, memberId);
        return token;
    }

    private static Desk login(String username) throws Exception {
        Desk desk = new Desk();
        HttpResult csrf = call("GET", "/api/v1/admin/csrf", null, desk, null, null);
        assertEquals(200, csrf.status, csrf.body);
        desk.csrf = csrf.json.path("token").asText();
        HttpResult logged = call("POST", "/api/v1/admin/session",
                "{\"username\":\"" + username + "\",\"password\":\"" + AdminDemo.PASSWORD + "\"}", desk, null, null);
        assertEquals(200, logged.status, logged.body);
        HttpResult rotated = call("GET", "/api/v1/admin/csrf", null, desk, null, null);
        assertEquals(200, rotated.status, rotated.body);
        desk.csrf = rotated.json.path("token").asText();
        return desk;
    }

    private static HttpResult call(String method, String path, String json, Desk desk, String idempotencyKey,
                                   java.util.Map<String, String> headers) throws Exception {
        HttpResult result = exchange(port, method, path, json, null, idempotencyKey,
                null, desk, "GET".equals(method) ? null : desk.csrf, headers);
        if (result.cookie != null) {
            desk.cookie = result.cookie.isBlank() ? null : result.cookie;
        }
        return result;
    }

    private static HttpResult exchange(String method, String path, String json, String token, String idempotencyKey,
                                       String delegation, java.util.Map<String, String> headers) throws Exception {
        return exchange(port, method, path, json, token, idempotencyKey, delegation, null, null, headers);
    }

    private static HttpResult exchange(int targetPort, String method, String path, String json, String token,
                                       String idempotencyKey, String delegation, java.util.Map<String, String> headers)
            throws Exception {
        return exchange(targetPort, method, path, json, token, idempotencyKey, delegation, null, null, headers);
    }

    private static HttpResult exchange(int targetPort, String method, String path, String json, String token,
                                       String idempotencyKey, String delegation, Desk desk, String csrf,
                                       java.util.Map<String, String> headers) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + targetPort + path))
                .timeout(Duration.ofSeconds(20))
                .header("Accept", "application/json");
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        if (idempotencyKey != null) {
            builder.header("Idempotency-Key", idempotencyKey);
        }
        if (delegation != null) {
            builder.header("X-Delegation-Token", delegation);
        }
        if (desk != null && desk.cookie != null) {
            builder.header("Cookie", "NB_ADMIN_SESSION=" + desk.cookie);
        }
        if (csrf != null) {
            builder.header("X-CSRF-Token", csrf);
        }
        if (headers != null) {
            headers.forEach(builder::header);
        }
        if ("GET".equals(method) || json == null && "POST".equals(method) && path.endsWith("/confirm")) {
            if ("GET".equals(method)) {
                builder.GET();
            } else {
                builder.POST(HttpRequest.BodyPublishers.noBody());
            }
        } else if (json == null) {
            builder.method(method, HttpRequest.BodyPublishers.noBody());
        } else {
            builder.header("Content-Type", "application/json").method(method, HttpRequest.BodyPublishers.ofString(json));
        }
        HttpResponse<String> response = HTTP.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        JsonNode node = null;
        if (response.body() != null && !response.body().isBlank()
                && (response.body().startsWith("{") || response.body().startsWith("["))) {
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
        String retry = response.headers().firstValue("retry-after").orElse(null);
        int retryAfter = 0;
        if (retry != null) {
            retryAfter = Integer.parseInt(retry.trim());
        }
        return new HttpResult(response.statusCode(), response.body() == null ? "" : response.body(), node,
                response.headers().firstValue("x-trace-id").orElse(null), retryAfter, cookie);
    }

    private static DelegationTokens tokens() {
        return app.getBean(DelegationTokens.class);
    }

    private static JdbcTemplate jdbc() {
        return new JdbcTemplate(app.getBean(DataSource.class));
    }

    private static int remaining() {
        return count("SELECT remaining_qty FROM board.meal_offer WHERE id = ?", OFFER);
    }

    private static int rate(UUID memberId) {
        return count("SELECT coalesce((SELECT used FROM board.chat_rate WHERE member_id = ?), 0)", memberId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc().queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static List<String> textValues(JsonNode array) {
        List<String> values = new ArrayList<>();
        array.forEach(node -> values.add(node.asText()));
        return values;
    }

    private static String key() {
        return "i01-" + UUID.randomUUID();
    }

    private static UUID id(int n) {
        return UUID.fromString(String.format("00000000-0000-4000-8000-%012d", n));
    }

    private static String[] args(String... extra) {
        List<String> values = new ArrayList<>(List.of(
                "--server.port=0",
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:" + proxy.port() + "/postgres",
                "--spring.datasource.username=postgres",
                "--spring.datasource.password=postgres"));
        values.addAll(List.of(extra));
        return values.toArray(String[]::new);
    }

    private static Path pythonBinary() {
        Path binary = moduleDir.resolve("../ai-agent/.venv/bin/python").normalize();
        if (!Files.isExecutable(binary)) {
            throw new IllegalStateException("缺少 Python 3.12 虚拟环境 " + binary);
        }
        return binary;
    }

    private static String pythonOut(String script) throws Exception {
        Process process = new ProcessBuilder(pythonBinary().toString(), "-c", script).start();
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        String error = new String(process.getErrorStream().readAllBytes(), StandardCharsets.UTF_8);
        assertEquals(0, process.waitFor(), error);
        return output;
    }

    private static void writeKeyPair(Path privatePem, Path publicPem) throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair pair = generator.generateKeyPair();
        privateKey = (RSAPrivateCrtKey) pair.getPrivate();
        Files.writeString(privatePem, pem("PRIVATE KEY", pair.getPrivate().getEncoded()));
        Files.writeString(publicPem, pem("PUBLIC KEY", pair.getPublic().getEncoded()));
    }

    private static String pem(String type, byte[] der) {
        String body = Base64.getMimeEncoder(64, "\n".getBytes(StandardCharsets.UTF_8)).encodeToString(der);
        return "-----BEGIN " + type + "-----\n" + body + "\n-----END " + type + "-----\n";
    }

    private static String encode(byte[] value) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(value);
    }

    private static int freePort() throws IOException {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        }
    }

    private static void deleteTree(Path root) throws IOException {
        if (!Files.exists(root)) {
            return;
        }
        try (var walk = Files.walk(root)) {
            walk.sorted(Comparator.reverseOrder()).forEach(path -> {
                try {
                    Files.deleteIfExists(path);
                } catch (IOException ex) {
                    throw new java.io.UncheckedIOException(ex);
                }
            });
        }
    }

    private static String tail(Path file) throws IOException {
        if (!Files.exists(file)) {
            return "";
        }
        List<String> lines = Files.readAllLines(file);
        int from = Math.max(0, lines.size() - 40);
        return String.join("\n", lines.subList(from, lines.size()));
    }

    private static final class Desk {
        private String cookie;
        private String csrf;
    }

    private record HttpResult(int status, String body, JsonNode json, String traceId, int retryAfter, String cookie) {
    }
}
