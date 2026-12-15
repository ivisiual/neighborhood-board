package com.neighborhood.board.chat;

import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import com.neighborhood.board.feature.FeatureGate;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.dao.CannotAcquireLockException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.Arrays;
import java.util.Set;
import java.util.UUID;
import java.util.function.Supplier;

@Service
public class ChatService {

    private static final Logger log = LoggerFactory.getLogger(ChatService.class);
    private static final Set<String> FIELDS = Set.of("conversationId", "messageId", "text");
    private static final Set<String> KINDS = Set.of("sources", "clarify", "offers", "draft", "orders", "text", "fallback");

    private final MemberRepository members;
    private final ChatRepository chats;
    private final FeatureGate features;
    private final AgentSettings settings;
    private final AgentClient agent;
    private final DelegationTokens tokens;
    private final TokenHasher hasher;
    private final Clock clock;
    private final TransactionTemplate transactions;

    public ChatService(MemberRepository members, ChatRepository chats, FeatureGate features, AgentSettings settings,
                       AgentClient agent, DelegationTokens tokens, TokenHasher hasher, Clock clock,
                       PlatformTransactionManager transactions) {
        this.members = members;
        this.chats = chats;
        this.features = features;
        this.settings = settings;
        this.agent = agent;
        this.tokens = tokens;
        this.hasher = hasher;
        this.clock = clock;
        this.transactions = new TransactionTemplate(transactions);
    }

    /** Validate and reserve once, before an HTTP response is committed. No DB locks during the Agent call. */
    public Supplier<JsonNode> prepare(MemberPrincipal principal, JsonNode body) {
        if (principal == null || principal.memberId() == null) throw ApiException.unauthorized();
        UUID memberId = principal.memberId();
        ChatText text = parse(body);
        Reserved reserved = retry(() -> reserve(memberId, text));
        if (reserved.limited()) {
            throw ApiException.rateLimited(retryAfter());
        }
        String delegation = tokens.issue(reserved.memberId(), reserved.communityId(), reserved.conversationId());
        return () -> complete(reserved, text, delegation, principal.sessionId());
    }

    private JsonNode complete(Reserved reserved, ChatText text, String delegation, UUID sessionId) {
        JsonNode reply = agent.turn(reserved.communityId(), reserved.memberId(), reserved.conversationId(),
                text.messageId(), text.text(), delegation);
        JsonNode pub = transactions.execute(tx -> {
            requireAccess(reserved.communityId(), reserved.memberId());
            if (!chats.sessionActive(reserved.communityId(), reserved.memberId(), sessionId, OffsetDateTime.now(clock))) {
                throw ApiException.unauthorized();
            }
            return publish(reply, reserved, text.messageId());
        });
        log.info("chat completed conversation={} message={} kind={}",
                reserved.conversationId(), text.messageId(), pub.path("kind").asText());
        return pub;
    }

    private void requireAccess(UUID communityId, UUID memberId) {
        String status = chats.lockMember(communityId, memberId).orElse("revoked");
        if (!"approved".equals(status)) throw statusException(status);
        features.require(communityId, "assistant");
    }

    private Reserved reserve(UUID memberId, ChatText text) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        requireAccess(member.communityId(), member.memberId());
        if (!settings.turnConfigured()) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
        }
        byte[] hash = hasher.sha256(text.text());
        OffsetDateTime now = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS);
        UUID conversationId = text.conversationId();
        if (conversationId == null) {
            var opening = chats.lockOpening(member.communityId(), member.memberId(), text.messageId());
            if (opening.isPresent()) {
                if (!Arrays.equals(opening.get().payloadHash(), hash)) {
                    throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
                }
                conversationId = opening.get().conversationId();
            } else {
                conversationId = UUID.randomUUID();
                chats.insertConversation(member.communityId(), member.memberId(), conversationId, now);
                try {
                    chats.insertTurn(member.communityId(), member.memberId(), conversationId, text.messageId(),
                            hash, true, now);
                } catch (DuplicateKeyException ex) {
                    throw new CannotAcquireLockException("首条消息冲突，重新读取", ex);
                }
            }
        } else if (!chats.ownsConversation(member.communityId(), conversationId, member.memberId())) {
            throw ApiException.notFound();
        } else {
            var existing = chats.lockTurn(member.communityId(), conversationId, text.messageId());
            if (existing.isPresent()) {
                if (!Arrays.equals(existing.get().payloadHash(), hash)) {
                    throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
                }
            } else {
                try {
                    chats.insertTurn(member.communityId(), member.memberId(), conversationId, text.messageId(),
                            hash, false, now);
                } catch (DuplicateKeyException ex) {
                    throw new CannotAcquireLockException("会话消息冲突，重新读取", ex);
                }
            }
        }
        long minute = OffsetDateTime.now(clock).toEpochSecond() / 60;
        int used = chats.incrementRate(member.communityId(), member.memberId(), minute);
        return new Reserved(member.memberId(), member.communityId(), conversationId, used > 10);
    }

    private JsonNode publish(JsonNode reply, Reserved reserved, UUID messageId) {
        if (reply == null || !reply.isObject()) {
            throw upstream();
        }
        if (!sameId(reply, "conversationId", reserved.conversationId()) || !sameId(reply, "messageId", messageId)) {
            throw upstream();
        }
        String kind = reply.path("kind").asText("");
        if (!KINDS.contains(kind) || !reply.path("text").isTextual() || !reply.path("citations").isArray()) {
            throw upstream();
        }
        if (!shape(reply, kind)) {
            throw upstream();
        }
        JsonNode event = reply.get("event");
        String faq = null;
        if (event != null) {
            if (event.isNull() || !event.isTextual()) {
                throw upstream();
            }
            faq = event.asText();
            boolean allowed = ("sources".equals(kind) && "faq_answered".equals(faq))
                    || ("fallback".equals(kind) && "faq_unanswered".equals(faq));
            if (!allowed) {
                throw upstream();
            }
        }
        if (!(reply instanceof ObjectNode object)) {
            throw upstream();
        }
        object.remove("event");
        if (faq != null) {
            OffsetDateTime at = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS);
            chats.insertFaq(reserved.communityId(), faq, at,
                    hasher.actorKey(reserved.communityId(), reserved.memberId()), trace(),
                    FaqIds.businessKey(reserved.communityId(), reserved.memberId(), reserved.conversationId(), messageId));
        }
        return object;
    }

    private static boolean shape(JsonNode reply, String kind) {
        return switch (kind) {
            case "sources" -> reply.path("citations").size() >= 1;
            case "offers" -> reply.path("offers").isArray();
            case "draft" -> reply.path("draft").isObject();
            case "orders" -> reply.path("orders").isArray();
            case "fallback" -> reply.path("actions").isArray() && reply.path("actions").size() >= 1;
            case "clarify", "text" -> true;
            default -> false;
        };
    }

    private static boolean sameId(JsonNode reply, String field, UUID expected) {
        JsonNode node = reply.get(field);
        if (node == null || !node.isTextual()) {
            return false;
        }
        try {
            return expected.equals(UUID.fromString(node.asText()));
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    private ChatText parse(JsonNode body) {
        if (body == null || !body.isObject()) {
            throw ApiException.validation();
        }
        for (var field : body.properties()) {
            if (!FIELDS.contains(field.getKey())) {
                throw ApiException.validation();
            }
        }
        UUID conversationId = null;
        if (body.has("conversationId")) {
            conversationId = requiredUuid(body.get("conversationId"));
        }
        if (!body.has("messageId") || !body.has("text")) {
            throw ApiException.validation();
        }
        UUID messageId = requiredUuid(body.get("messageId"));
        JsonNode text = body.get("text");
        if (text == null || !text.isTextual()) {
            throw ApiException.validation();
        }
        String value = text.asText();
        if (value.isEmpty() || value.length() > 2000) {
            throw ApiException.validation();
        }
        return new ChatText(conversationId, messageId, value);
    }

    private static UUID requiredUuid(JsonNode node) {
        if (node == null || !node.isTextual() || node.asText().isBlank()) {
            throw ApiException.validation();
        }
        try {
            UUID parsed = UUID.fromString(node.asText());
            if (!parsed.toString().equalsIgnoreCase(node.asText())) {
                throw ApiException.validation();
            }
            return parsed;
        } catch (IllegalArgumentException ex) {
            throw ApiException.validation();
        }
    }

    private int retryAfter() {
        int second = OffsetDateTime.now(clock).getSecond();
        return second == 0 ? 60 : 60 - second;
    }

    private <T> T retry(Supplier<T> work) {
        TransientDataAccessException last = null;
        for (int attempt = 0; attempt < 3; attempt++) {
            try {
                return transactions.execute(status -> work.get());
            } catch (TransientDataAccessException ex) {
                last = ex;
            }
        }
        throw last;
    }

    private static ApiException statusException(String status) {
        return switch (status) {
            case "pending" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        };
    }

    private static ApiException upstream() {
        return ApiException.status(502, "UPSTREAM_FAILURE", "依赖服务响应不可解析。");
    }

    private static String trace() {
        String traceId = MDC.get("traceId");
        return traceId == null || traceId.isBlank() ? "missing-trace" : traceId;
    }

    private record ChatText(UUID conversationId, UUID messageId, String text) {
    }

    private record Reserved(UUID memberId, UUID communityId, UUID conversationId, boolean limited) {
    }
}
