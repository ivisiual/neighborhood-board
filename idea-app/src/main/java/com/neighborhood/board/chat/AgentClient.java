package com.neighborhood.board.chat;

import com.neighborhood.board.admin.AdminModels.DraftHit;
import com.neighborhood.board.admin.AdminModels.DraftQuery;
import com.neighborhood.board.admin.AdminModels.DraftRetrieval;
import com.neighborhood.board.admin.AdminModels.KnowledgeSection;
import com.neighborhood.board.admin.AdminModels.ParsedDocument;
import com.neighborhood.board.security.ApiException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** Calls the existing Python agent. Knowledge indexing does not call back into Java. */
@Component
public class AgentClient {

    private static final Logger log = LoggerFactory.getLogger(AgentClient.class);

    private final AgentSettings settings;
    private final JsonMapper json;
    private final HttpClient http = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(3))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();

    public AgentClient(AgentSettings settings, JsonMapper json) {
        this.settings = settings;
        this.json = json;
    }

    public JsonNode turn(UUID communityId, UUID memberId, UUID conversationId, UUID messageId, String text,
                         String delegation) {
        ObjectNode body = json.createObjectNode();
        body.put("communityId", communityId.toString());
        body.put("memberId", memberId.toString());
        body.put("conversationId", conversationId.toString());
        body.put("messageId", messageId.toString());
        body.put("text", text);
        HttpResult result = call("POST", "/internal/v1/turns", settings.serviceToken(), delegation, null,
                json.writeValueAsString(body));
        if (result.status() != 200) {
            throw map(result);
        }
        return result.body();
    }

    public boolean putKnowledge(UUID communityId, UUID docId, int version, String title, List<KnowledgeSection> sections) {
        ObjectNode body = json.createObjectNode();
        body.put("version", version);
        body.put("title", title);
        var array = body.putArray("sections");
        for (KnowledgeSection section : sections) {
            ObjectNode item = array.addObject();
            item.put("section", section.section());
            item.put("text", section.text());
        }
        try {
            HttpResult result = call("PUT", knowledgePath(communityId, docId), settings.indexToken(), null, null,
                    json.writeValueAsString(body));
            return result.status() == 200
                    && result.body() != null
                    && version == result.body().path("version").asInt()
                    && "ready".equals(result.body().path("state").asText());
        } catch (ApiException ex) {
            log.warn("knowledge index failed status={} code={}", ex.status(), ex.code());
            return false;
        }
    }

    public void deleteKnowledge(UUID communityId, UUID docId, int version) {
        HttpResult result = call("DELETE", knowledgePath(communityId, docId) + "?version=" + version,
                settings.indexToken(), null, null, null);
        if (result.status() != 200
                || result.body() == null
                || version != result.body().path("version").asInt()
                || !"withdrawn".equals(result.body().path("state").asText())) {
            throw map(result.status() >= 400 ? result : new HttpResult(502, null, null));
        }
    }

    private String knowledgePath(UUID communityId, UUID docId) {
        return "/internal/v1/knowledge/" + communityId + "/" + docId;
    }

    public ParsedDocument preview(String name, byte[] data) {
        HttpResult result = call("POST", "/internal/v1/knowledge/preview", settings.indexToken(), null,
                new Upload(name, data), null);
        if (result.status() == 422 || result.status() == 413) {
            throw ApiException.status(422, "INVALID_DOCUMENT", "无法提取正文，请检查文件编码、页数或加密状态。扫描件请先做文字识别。");
        }
        if (result.status() != 200 || result.body() == null) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "文档解析暂不可用，请稍后重试。");
        }
        ParsedDocument parsed = json.treeToValue(result.body(), ParsedDocument.class);
        if (parsed.title() == null || parsed.sections() == null || parsed.sections().isEmpty()
                || parsed.chunks() == null || parsed.chunks().isEmpty()) {
            throw ApiException.status(502, "INVALID_PREVIEW", "文档解析结果不完整。");
        }
        return parsed;
    }

    public DraftRetrieval testDraft(DraftQuery draft) {
        HttpResult result = call("POST", "/internal/v1/knowledge/test", settings.indexToken(), null,
                null, json.writeValueAsString(draft));
        if (result.status() == 422 || result.status() == 413) {
            throw ApiException.status(422, "INVALID_DOCUMENT", "请核对草稿内容、长度和试问问题。");
        }
        if (result.status() != 200) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "草稿检索暂不可用，请稍后重试。");
        }
        JsonNode response = result.body();
        if (response == null || !response.path("vectorEnabled").isBoolean()
                || !response.path("hits").isArray() || response.path("hits").size() > 4) {
            throw invalidRetrieval();
        }
        boolean vectors = response.path("vectorEnabled").asBoolean();
        var hits = new ArrayList<DraftHit>();
        for (JsonNode hit : response.path("hits")) {
            String section = hit.path("section").asText("");
            String quote = hit.path("quote").asText("");
            // Match the whitespace folding in the indexer. Only echo excerpts from this request.
            if (section.isBlank() || quote.isBlank() || quote.codePointCount(0, quote.length()) > 180
                    || draft.sections().stream().noneMatch(s -> s.section().strip().equals(section)
                    && s.text().replaceAll("(?U)[\\s\\x1c-\\x1f]+", " ").contains(quote))
                    || !numeric(hit.path("score")) || !numeric(hit.path("lexical"))
                    || (vectors ? !numeric(hit.path("vector")) : hit.hasNonNull("vector"))) {
                throw invalidRetrieval();
            }
            hits.add(new DraftHit(section, quote, hit.path("score").asDouble(), hit.path("lexical").asDouble(),
                    vectors ? hit.path("vector").asDouble() : null));
        }
        return new DraftRetrieval(vectors, hits);
    }

    private static boolean numeric(JsonNode node) {
        return node.isNumber() && Double.isFinite(node.asDouble());
    }

    private static ApiException invalidRetrieval() {
        return ApiException.status(502, "INVALID_RETRIEVAL", "试问结果与当前草稿不符，请重试。");
    }

    private record Upload(String name, byte[] data) {
    }

    private HttpResult call(String method, String path, String bearer, String delegation, Upload upload,
                            String body) {
        URI origin = settings.origin().orElseThrow(() ->
                ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。"));
        HttpRequest.Builder request = HttpRequest.newBuilder(origin.resolve(path))
                .timeout(Duration.ofSeconds(20))
                .header("Authorization", "Bearer " + bearer)
                .header("Accept", "application/json");
        if (delegation != null) {
            request.header("X-Delegation-Token", delegation);
        }
        if (upload != null) {
            request.header("Content-Type", "application/octet-stream");
            request.header("X-Document-Name", URLEncoder.encode(upload.name(), StandardCharsets.UTF_8));
            request.method(method, HttpRequest.BodyPublishers.ofByteArray(upload.data()));
        } else if (body == null) {
            request.method(method, HttpRequest.BodyPublishers.noBody());
        } else {
            request.header("Content-Type", "application/json");
            request.method(method, HttpRequest.BodyPublishers.ofString(body));
        }
        try {
            HttpResponse<String> response = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            JsonNode node = null;
            if (response.body() != null && response.body().startsWith("{")) {
                node = json.readTree(response.body());
            }
            String retry = response.headers().firstValue("Retry-After").orElse(null);
            if (response.statusCode() >= 400) {
                log.warn("agent call failed status={} code={}", response.statusCode(),
                        node == null ? "" : node.path("code").asText());
            }
            return new HttpResult(response.statusCode(), node, retry);
        } catch (HttpTimeoutException ex) {
            throw ApiException.status(504, "UPSTREAM_TIMEOUT", "依赖服务超时。");
        } catch (IOException | InterruptedException ex) {
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
        }
    }

    private ApiException map(HttpResult result) {
        String code = result.body() == null ? "" : result.body().path("code").asText("");
        int retry = parseRetry(result.retryAfter());
        ApiException mapped = switch (code) {
            case "SERVICE_UNAUTHORIZED" -> ApiException.unauthorized();
            case "INVALID_INPUT", "INVALID_DRAFT_ARGUMENTS", "INVALID_IDENTIFIER" -> ApiException.validation();
            case "DRAFT_NOT_FOUND" -> ApiException.notFound();
            case "INVALID_TOOL_RESPONSE", "TOOL_REJECTED" ->
                    ApiException.status(502, "UPSTREAM_FAILURE", "依赖服务响应不可解析。");
            case "TOOL_UNAVAILABLE" -> ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
            case "TOOL_TIMEOUT" -> ApiException.status(504, "UPSTREAM_TIMEOUT", "依赖服务超时。");
            case "DELEGATION_REQUIRED" ->
                    ApiException.status(401, "DELEGATION_REQUIRED", "凭据缺失、无效、过期或账号会话失效。");
            case "INVALID_DELEGATION" ->
                    ApiException.status(401, "INVALID_DELEGATION", "凭据缺失、无效、过期或账号会话失效。");
            case "RATE_LIMITED" -> ApiException.rateLimited(retry > 0 ? retry : 60);
            case "TURN_IN_PROGRESS" ->
                    ApiException.conflict("TURN_IN_PROGRESS", "上轮对话处理中").withRetryAfter(retry > 0 ? retry : 2);
            case "IDEMPOTENCY_CONFLICT" -> ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
            case "STALE_TURN" -> ApiException.conflict("STALE_TURN", "对话已更新");
            case "FORBIDDEN" -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
            case "MEMBER_REVOKED" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            case "MEMBER_PENDING" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "FEATURE_DISABLED" -> ApiException.forbidden("FEATURE_DISABLED", "该功能目前关闭");
            case "NOT_FOUND" -> ApiException.notFound();
            case "OUT_OF_STOCK" -> ApiException.conflict("OUT_OF_STOCK", "餐食剩余份数不足");
            case "TERMS_CHANGED" -> ApiException.conflict("TERMS_CHANGED", "请重新核对报价");
            case "CUTOFF_REACHED" -> ApiException.gone("CUTOFF_REACHED", "餐食已截单");
            case "DRAFT_EXPIRED" -> ApiException.gone("DRAFT_EXPIRED", "草稿已过期");
            default -> result.status() == 504
                    ? ApiException.status(504, "UPSTREAM_TIMEOUT", "依赖服务超时。")
                    : result.status() == 503
                    ? ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。")
                    : ApiException.status(502, "UPSTREAM_FAILURE", "依赖服务响应不可解析。");
        };
        if (retry > 0 && (result.status() == 409 || result.status() == 429) && mapped.retryAfterSeconds() == null) {
            return mapped.withRetryAfter(retry);
        }
        return mapped;
    }

    private static int parseRetry(String header) {
        if (header == null || header.isBlank()) {
            return 0;
        }
        try {
            int value = Integer.parseInt(header.trim());
            return value > 0 ? value : 0;
        } catch (NumberFormatException ex) {
            return 0;
        }
    }

    private record HttpResult(int status, JsonNode body, String retryAfter) {
    }
}
