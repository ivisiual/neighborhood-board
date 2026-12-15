package com.neighborhood.board.order;

import com.neighborhood.board.api.CreateDraftRequest;
import com.neighborhood.board.api.DraftResponse;
import com.neighborhood.board.api.OrderDetailResponse;
import com.neighborhood.board.api.OrderHistoryItem;
import com.neighborhood.board.api.OrderPageResponse;
import com.neighborhood.board.api.OrderResponse;
import com.neighborhood.board.admin.AdminRepository;
import com.neighborhood.board.chat.ChatRepository;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import com.neighborhood.board.feature.FeatureGate;
import com.neighborhood.board.order.OrderRepository.DraftRow;
import com.neighborhood.board.order.OrderRepository.IdempotencyRow;
import com.neighborhood.board.order.OrderRepository.OfferLock;
import com.neighborhood.board.order.OrderRepository.OrderRow;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.TokenHasher;
import org.slf4j.MDC;
import org.springframework.dao.CannotAcquireLockException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;

@Service
public class OrderService {

    private final OrderRepository orders;
    private final MemberRepository members;
    private final ChatRepository chats;
    private final TokenHasher hasher;
    private final FeatureGate features;
    private final AdminRepository audits;
    private final Clock clock;
    private final TransactionTemplate transactions;

    public OrderService(OrderRepository orders, MemberRepository members, ChatRepository chats, TokenHasher hasher,
                        FeatureGate features, AdminRepository audits, Clock clock,
                        PlatformTransactionManager transactions) {
        this.orders = orders;
        this.members = members;
        this.chats = chats;
        this.hasher = hasher;
        this.features = features;
        this.audits = audits;
        this.clock = clock;
        this.transactions = new TransactionTemplate(transactions);
    }

    public DraftResponse create(UUID memberId, String requestKey, CreateDraftRequest request) {
        requireKey(requestKey);
        MemberRow member = requireApproved(memberId);
        CreateDraftRequest body = request == null ? new CreateDraftRequest(null, null, null) : request;
        if (body.offerId() == null || body.qty() == null || body.slot() == null) {
            throw ApiException.validation();
        }
        if (body.qty() < 1 || body.qty() > 5 || (!"lunch".equals(body.slot()) && !"dinner".equals(body.slot()))) {
            throw ApiException.validation();
        }
        byte[] hash = sha256(body.offerId() + "\n" + body.slot() + "\n" + body.qty());
        return retry(() -> createDraft(member, requestKey, hash, body.offerId(), body.slot(), body.qty(), "manual", null));
    }

    public DraftResponse createForAgent(UUID memberId, UUID conversationId, String requestKey, CreateDraftRequest request) {
        requireKey(requestKey);
        MemberRow member = requireApproved(memberId);
        CreateDraftRequest body = request == null ? new CreateDraftRequest(null, null, null) : request;
        if (body.offerId() == null || body.qty() == null || body.slot() == null || conversationId == null) {
            throw ApiException.validation();
        }
        if (body.qty() < 1 || body.qty() > 5 || (!"lunch".equals(body.slot()) && !"dinner".equals(body.slot()))) {
            throw ApiException.validation();
        }
        byte[] hash = sha256(body.offerId() + "\n" + body.slot() + "\n" + body.qty() + "\n" + conversationId);
        return retry(() -> createDraft(member, requestKey, hash, body.offerId(), body.slot(), body.qty(),
                "agent", conversationId));
    }

    public OrderPageResponse listForAgent(UUID memberId, UUID conversationId, String draftId, String status,
                                          String cursor, Integer limit) {
        MemberRow member = requireApproved(memberId);
        UUID parsed = parseUuid(draftId);
        if (parsed != null && !agentDraftVisible(member, parsed, conversationId)) {
            return new OrderPageResponse(List.of(), null);
        }
        return page(member, "buyer", parsed, null, status, cursor, limit);
    }

    public OrderResponse confirm(UUID memberId, UUID draftId, String requestKey) {
        requireKey(requestKey);
        MemberRow member = requireApproved(memberId);
        byte[] hash = sha256(draftId.toString());
        UUID proposed = UUID.randomUUID();
        return retry(() -> confirmDraft(member, draftId, requestKey, hash, proposed));
    }

    public OrderResponse cancel(UUID memberId, UUID orderId, String requestKey) {
        requireKey(requestKey);
        MemberRow member = requireApproved(memberId);
        return retry(() -> finish(member, orderId, requestKey, sha256("cancel\n" + orderId), true));
    }

    public OrderResponse completeByAdmin(UUID communityId, UUID adminAccountId, UUID adminMemberId, UUID orderId,
                                         long expectedVersion, String requestKey) {
        requireKey(requestKey);
        byte[] hash = sha256(orderId + "\n" + expectedVersion);
        return retry(() -> completeAdmin(communityId, adminAccountId, adminMemberId, orderId, expectedVersion, requestKey, hash));
    }

    public OrderResponse complete(UUID memberId, UUID orderId, String requestKey) {
        requireKey(requestKey);
        MemberRow member = requireApproved(memberId);
        return retry(() -> finish(member, orderId, requestKey, sha256("complete\n" + orderId), false));
    }

    public OrderPageResponse listMine(UUID memberId, String draftId, String status, String cursor, Integer limit) {
        MemberRow member = requireApproved(memberId);
        return page(member, "buyer", parseUuid(draftId), null, status, cursor, limit);
    }

    public OrderPageResponse listForSeller(UUID memberId, String offerId, String status, String cursor, Integer limit) {
        MemberRow member = requireApproved(memberId);
        return page(member, "seller", null, parseUuid(offerId), status, cursor, limit);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public OrderDetailResponse detail(UUID memberId, UUID orderId) {
        MemberRow member = requireApproved(memberId);
        OrderRow order = orders.findVisibleOrder(member.communityId(), orderId, member.memberId())
                .orElseThrow(ApiException::notFound);
        List<OrderHistoryItem> history = orders.history(member.communityId(), order.id(), order.buyerId(), order.sellerId())
                .stream()
                .map(item -> new OrderHistoryItem(item.status(), item.at(), item.actorKind()))
                .toList();
        OrderResponse body = toOrder(order);
        return new OrderDetailResponse(
                body.draftId(), body.offerId(), body.title(), body.unitPriceFen(), body.serviceDate(), body.slot(),
                body.qty(), body.totalFen(), body.cutoffAt(), body.termsVersion(), body.source(), body.pickupNote(),
                body.orderId(), body.status(), body.createdAt(), body.version(), history);
    }

    private DraftResponse createDraft(MemberRow member, String requestKey, byte[] hash, UUID offerId, String slot,
                                      int qty, String source, UUID conversationId) {
        requireLocked(member.communityId(), member.memberId());
        var existing = orders.lockDraftByKey(member.communityId(), member.memberId(), requestKey);
        if (existing.isPresent()) {
            return replayDraft(existing.get(), hash);
        }
        requireBooking(member.communityId());
        OfferLock offer = orders.lockOffer(member.communityId(), offerId).orElseThrow(ApiException::notFound);
        requireLocked(member.communityId(), offer.sellerId());
        var raced = orders.lockDraftByKey(member.communityId(), member.memberId(), requestKey);
        if (raced.isPresent()) {
            return replayDraft(raced.get(), hash);
        }
        if (offer.sellerId().equals(member.memberId())) {
            throw ApiException.validation();
        }
        ensureOrderable(offer, slot);
        OffsetDateTime now = now();
        if (!offer.cutoffAt().isAfter(now)) {
            throw ApiException.gone("CUTOFF_REACHED", "餐食已截单");
        }
        if ("agent".equals(source) && (conversationId == null
                || !chats.ownsConversation(member.communityId(), conversationId, member.memberId()))) {
            throw ApiException.notFound();
        }
        OffsetDateTime expires = now.plusMinutes(10);
        if (offer.cutoffAt().isBefore(expires)) {
            expires = offer.cutoffAt();
        }
        try {
            DraftRow saved = orders.insertDraft(new OrderRepository.DraftInsert(
                    UUID.randomUUID(), member.communityId(), member.memberId(), offer.id(), offer.sellerId(),
                    offer.title(), offer.serviceDate(), offer.cutoffAt(), offer.pickupNote(), slot, qty,
                    offer.unitPriceFen(), offer.termsVersion(), now, expires, requestKey, hash, source, conversationId));
            orders.insertEvent(member.communityId(), "order_draft_created", now,
                    hasher.actorKey(member.communityId(), member.memberId()), trace(), saved.id(),
                    "agent".equals(source) ? "agent" : "manual");
            return toDraft(saved);
        } catch (DuplicateKeyException ex) {
            throw new CannotAcquireLockException("草稿键冲突，重新读取", ex);
        }
    }

    private boolean agentDraftVisible(MemberRow member, UUID draftId, UUID conversationId) {
        return orders.findDraftOwner(member.communityId(), draftId)
                .filter(row -> member.memberId().equals(row.buyerId()))
                .filter(row -> "agent".equals(row.source()))
                .filter(row -> conversationId != null && conversationId.equals(row.conversationId()))
                .isPresent();
    }

    private OrderResponse confirmDraft(MemberRow member, UUID draftId, String requestKey, byte[] hash, UUID proposed) {
        requireLocked(member.communityId(), member.memberId());
        IdempotencyRow fresh = beginIdempotency(member, "confirm-draft", requestKey, hash, proposed);
        if (fresh == null) {
            return replayOrder(member, "confirm-draft", requestKey, hash, true);
        }
        DraftRow draft = orders.lockDraft(member.communityId(), draftId, member.memberId()).orElseThrow(ApiException::notFound);
        var existing = orders.findOrderByDraft(member.communityId(), draft.id());
        if (existing.isPresent()) {
            orders.pointIdempotency(fresh.id(), existing.get().id());
            return toOrder(existing.get());
        }
        requireBooking(member.communityId());
        OfferLock offer = orders.lockOffer(member.communityId(), draft.offerId()).orElseThrow(ApiException::notFound);
        requireLocked(member.communityId(), offer.sellerId());
        if (!sameTerms(draft, offer)) {
            throw ApiException.conflict("TERMS_CHANGED", "请重新核对报价");
        }
        OffsetDateTime now = now();
        if (!offer.cutoffAt().isAfter(now)) {
            throw ApiException.gone("CUTOFF_REACHED", "餐食已截单");
        }
        if (!draft.expiresAt().isAfter(now)) {
            throw ApiException.gone("DRAFT_EXPIRED", "草稿已过期");
        }
        if (!orders.deduct(member.communityId(), offer.id(), draft.qty())) {
            throw ApiException.conflict("OUT_OF_STOCK", "餐食剩余份数不足");
        }
        OrderRow order = orders.insertOrder(member.communityId(), fresh.resultId(), draft.id(), now);
        orders.insertAction(member.communityId(), order.id(), null, "SUBMITTED", member.memberId(), requestKey, now);
        orders.insertEvent(member.communityId(), "order_submitted", now,
                hasher.actorKey(member.communityId(), member.memberId()), trace(), order.id());
        return toOrder(order);
    }

    private OrderResponse finish(MemberRow member, UUID orderId, String requestKey, byte[] hash, boolean cancel) {
        requireLocked(member.communityId(), member.memberId());
        String operation = cancel ? "cancel-order" : "complete-order";
        IdempotencyRow fresh = beginIdempotency(member, operation, requestKey, hash, orderId);
        if (fresh == null) {
            return replayOrder(member, operation, requestKey, hash, cancel);
        }
        OrderRow peeked = orders.findVisibleOrder(member.communityId(), orderId, member.memberId())
                .orElseThrow(ApiException::notFound);
        if (cancel && !peeked.buyerId().equals(member.memberId())) {
            throw ApiException.notFound();
        }
        if (!cancel && !peeked.sellerId().equals(member.memberId())) {
            throw ApiException.notFound();
        }
        orders.lockOffer(member.communityId(), peeked.offerId()).orElseThrow(ApiException::notFound);
        OrderRow order = orders.lockOrder(member.communityId(), orderId).orElseThrow(ApiException::notFound);
        String target = cancel ? "CANCELLED" : "COMPLETED";
        if (target.equals(order.status())) {
            orders.pointIdempotency(fresh.id(), order.id());
            return toOrder(order);
        }
        if (!"SUBMITTED".equals(order.status())) {
            throw ApiException.conflict("ALREADY_FINAL", "该订单已有终态");
        }
        OffsetDateTime now = now();
        if (!orders.finish(member.communityId(), order.id(), target, now)) {
            throw ApiException.conflict("ALREADY_FINAL", "该订单已有终态");
        }
        if (cancel) {
            orders.restock(member.communityId(), order.offerId(), order.qty());
        }
        orders.insertAction(member.communityId(), order.id(), "SUBMITTED", target, member.memberId(), requestKey, now);
        orders.insertEvent(member.communityId(), cancel ? "order_cancelled" : "order_completed", now,
                hasher.actorKey(member.communityId(), member.memberId()), trace(), order.id());
        return toOrder(orders.lockOrder(member.communityId(), order.id()).orElseThrow());
    }

    private IdempotencyRow beginIdempotency(MemberRow member, String operation, String requestKey, byte[] hash,
                                            UUID resultId) {
        var inserted = orders.insertIdempotency(member.communityId(), member.memberId(), operation, requestKey, hash, resultId);
        return inserted.orElse(null);
    }

    private OrderResponse replayOrder(MemberRow member, String operation, String requestKey, byte[] hash, boolean buyer) {
        IdempotencyRow row = orders.lockIdempotency(member.communityId(), member.memberId(), operation, requestKey)
                .orElseThrow(ApiException::notFound);
        if (!Arrays.equals(row.requestHash(), hash)) {
            throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        }
        OrderRow order = orders.findVisibleOrder(member.communityId(), row.resultId(), member.memberId())
                .orElseThrow(() -> new CannotAcquireLockException("幂等结果尚未可见"));
        if (buyer && !order.buyerId().equals(member.memberId())) {
            throw ApiException.notFound();
        }
        if (!buyer && !order.sellerId().equals(member.memberId())) {
            throw ApiException.notFound();
        }
        return toOrder(order);
    }

    private OrderPageResponse page(MemberRow member, String audience, UUID draftId, UUID offerId, String status,
                                   String cursor, Integer limit) {
        if (cursor != null && cursor.isBlank()) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        String normalized = parseStatus(status);
        int pageSize = parseLimit(limit);
        String filter = draftId != null ? draftId.toString() : offerId == null ? "" : offerId.toString();
        OrderCursor position = cursor == null
                ? null
                : OrderCursor.decode(cursor, member.communityId(), audience, normalized, filter);
        List<OrderRow> rows = "seller".equals(audience)
                ? orders.listSeller(member.communityId(), member.memberId(), normalized, offerId,
                position == null ? null : position.submittedAt(), position == null ? null : position.orderId(), pageSize + 1)
                : orders.listBuyer(member.communityId(), member.memberId(), normalized, draftId,
                position == null ? null : position.submittedAt(), position == null ? null : position.orderId(), pageSize + 1);
        String next = null;
        if (rows.size() > pageSize) {
            OrderRow last = rows.get(pageSize - 1);
            next = OrderCursor.encode(last.createdAt(), last.id(), member.communityId(), audience, normalized, filter);
            rows = rows.subList(0, pageSize);
        }
        return new OrderPageResponse(rows.stream().map(OrderService::toOrder).toList(), next);
    }

    private DraftResponse replayDraft(DraftRow draft, byte[] hash) {
        if (!Arrays.equals(draft.requestHash(), hash)) {
            throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        }
        return toDraft(draft);
    }

    private void requireBooking(UUID communityId) {
        features.require(communityId, "booking");
    }

    private OrderResponse completeAdmin(UUID communityId, UUID adminAccountId, UUID adminMemberId, UUID orderId,
                                        long expectedVersion, String requestKey, byte[] hash) {
        var fresh = orders.insertIdempotency(communityId, adminMemberId, "admin-complete-order", requestKey, hash, orderId);
        if (fresh.isEmpty()) {
            IdempotencyRow row = orders.lockIdempotency(communityId, adminMemberId, "admin-complete-order", requestKey)
                    .orElseThrow(() -> new CannotAcquireLockException("幂等结果尚未可见"));
            if (!Arrays.equals(row.requestHash(), hash)) {
                throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
            }
            OrderRow done = orders.lockOrder(communityId, row.resultId())
                    .orElseThrow(() -> new CannotAcquireLockException("幂等结果尚未可见"));
            if (!"COMPLETED".equals(done.status())) {
                throw new CannotAcquireLockException("幂等结果尚未可见");
            }
            return toOrder(done);
        }
        OrderRow peeked = orders.findInCommunity(communityId, orderId).orElseThrow(ApiException::notFound);
        orders.lockOffer(communityId, peeked.offerId()).orElseThrow(ApiException::notFound);
        OrderRow order = orders.lockOrder(communityId, orderId).orElseThrow(ApiException::notFound);
        if (!"SUBMITTED".equals(order.status())) {
            throw ApiException.conflict("ALREADY_FINAL", "该订单已有终态");
        }
        if (order.version() != expectedVersion) {
            throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
        }
        OffsetDateTime at = now();
        if (!orders.finish(communityId, order.id(), "COMPLETED", at, expectedVersion)) {
            throw ApiException.conflict("ALREADY_FINAL", "该订单已有终态");
        }
        orders.insertAdminAction(communityId, order.id(), "SUBMITTED", "COMPLETED", adminAccountId, requestKey, at);
        orders.insertEvent(communityId, "order_completed", at, hasher.actorKey(communityId, adminMemberId),
                trace(), order.id(), "admin");
        OrderRow done = orders.lockOrder(communityId, order.id()).orElseThrow();
        audits.insertAudit(communityId, adminAccountId, "order.complete", "order", order.id().toString(), requestKey,
                trace(),
                "{\"state\":\"SUBMITTED\",\"version\":" + expectedVersion + "}",
                "{\"state\":\"COMPLETED\",\"version\":" + done.version() + "}",
                "登记交接", at);
        return toOrder(done);
    }

    // Take the actor's shared lock inside every attempt, before reading replay results.
    // Admin review locks the same member FOR UPDATE, so a committed revocation wins.
    private void requireLocked(UUID communityId, UUID memberId) {
        String status = orders.lockMember(communityId, memberId).orElse("revoked");
        if (!"approved".equals(status)) {
            throw statusException(status);
        }
    }

    private MemberRow requireApproved(UUID memberId) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        if (!"approved".equals(member.status())) {
            throw statusException(member.status());
        }
        return member;
    }

    private static void ensureOrderable(OfferLock offer, String slot) {
        if (!offer.enabled() || !"open".equals(offer.postState()) || !offer.slots().contains(slot)) {
            throw ApiException.conflict("TERMS_CHANGED", "请重新核对报价");
        }
    }

    private static boolean sameTerms(DraftRow draft, OfferLock offer) {
        return offer.enabled()
                && "open".equals(offer.postState())
                && "approved".equals(offer.sellerStatus())
                && offer.slots().contains(draft.slot())
                && offer.unitPriceFen() == draft.unitPriceFen()
                && offer.termsVersion() == draft.termsVersion()
                && offer.serviceDate().equals(draft.serviceDate())
                && offer.pickupNote().equals(draft.pickupNote())
                && offer.cutoffAt().toInstant().equals(draft.cutoffAt().toInstant());
    }

    private static ApiException statusException(String status) {
        return switch (status) {
            case "pending" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        };
    }

    private OffsetDateTime now() {
        return OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS);
    }

    private <T> T retry(java.util.function.Supplier<T> work) {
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

    private static void requireKey(String requestKey) {
        if (requestKey == null || requestKey.isBlank() || requestKey.length() > 128) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static UUID parseUuid(String value) {
        if (value == null) {
            return null;
        }
        try {
            UUID parsed = UUID.fromString(value);
            if (!parsed.toString().equalsIgnoreCase(value)) {
                throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
            }
            return parsed;
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String parseStatus(String status) {
        if (status == null || status.isBlank()) {
            return null;
        }
        if (!status.equals("SUBMITTED") && !status.equals("CANCELLED") && !status.equals("COMPLETED")) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return status;
    }

    private static int parseLimit(Integer limit) {
        if (limit == null) {
            return 20;
        }
        if (limit < 1 || limit > 100) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return limit;
    }

    private static byte[] sha256(String canonical) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(canonical.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static String trace() {
        String traceId = MDC.get("traceId");
        return traceId == null || traceId.isBlank() ? "missing-trace" : traceId;
    }

    private static DraftResponse toDraft(DraftRow draft) {
        return new DraftResponse(
                draft.id(), draft.offerId(), draft.title(), draft.unitPriceFen(), draft.serviceDate(), draft.slot(),
                draft.qty(), draft.totalFen(), draft.cutoffAt(), draft.termsVersion(), draft.source(),
                draft.pickupNote(), draft.expiresAt());
    }

    private static OrderResponse toOrder(OrderRow order) {
        return new OrderResponse(
                order.draftId(), order.offerId(), order.title(), order.unitPriceFen(), order.serviceDate(),
                order.slot(), order.qty(), order.totalFen(), order.cutoffAt(), order.termsVersion(), order.source(),
                order.pickupNote(), order.id(), order.status(), order.createdAt(), order.version());
    }
}
