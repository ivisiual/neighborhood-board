package com.neighborhood.board.admin;

import com.neighborhood.board.admin.AdminModels.AccountPatch;
import com.neighborhood.board.admin.AdminModels.AdminAccount;
import com.neighborhood.board.admin.AdminModels.AdminLogin;
import com.neighborhood.board.admin.AdminModels.AdminMe;
import com.neighborhood.board.admin.AdminModels.Audit;
import com.neighborhood.board.admin.AdminModels.ClientEvents;
import com.neighborhood.board.admin.AdminModels.CommentDetail;
import com.neighborhood.board.admin.AdminModels.CommentView;
import com.neighborhood.board.admin.AdminModels.CsrfToken;
import com.neighborhood.board.admin.AdminModels.DictCreate;
import com.neighborhood.board.admin.AdminModels.DictEdit;
import com.neighborhood.board.admin.AdminModels.DictionaryItem;
import com.neighborhood.board.admin.AdminModels.DraftQuery;
import com.neighborhood.board.admin.AdminModels.DraftRetrieval;
import com.neighborhood.board.admin.AdminModels.EventCount;
import com.neighborhood.board.admin.AdminModels.EventDay;
import com.neighborhood.board.admin.AdminModels.EventMetrics;
import com.neighborhood.board.admin.AdminModels.FeatureFlag;
import com.neighborhood.board.admin.AdminModels.FlagEdit;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminModels.Knowledge;
import com.neighborhood.board.admin.AdminModels.KnowledgePreview;
import org.springframework.web.multipart.MultipartFile;
import com.neighborhood.board.admin.AdminModels.KnowledgeEdit;
import com.neighborhood.board.admin.AdminModels.KnowledgeSection;
import com.neighborhood.board.admin.AdminModels.KnowledgeWrite;
import com.neighborhood.board.admin.AdminModels.MemberReview;
import com.neighborhood.board.admin.AdminModels.MemberView;
import com.neighborhood.board.admin.AdminModels.MetricDay;
import com.neighborhood.board.admin.AdminModels.LedgerDay;
import com.neighborhood.board.admin.AdminModels.OrderLedger;
import com.neighborhood.board.admin.AdminModels.OrderTotals;
import com.neighborhood.board.admin.AdminModels.MetricSource;
import com.neighborhood.board.admin.AdminModels.Metrics;
import com.neighborhood.board.admin.AdminModels.ModerateRequest;
import com.neighborhood.board.admin.AdminModels.Photo;
import com.neighborhood.board.admin.AdminModels.PinRequest;
import com.neighborhood.board.admin.AdminModels.PostDetail;
import com.neighborhood.board.admin.AdminModels.PostView;
import com.neighborhood.board.admin.AdminModels.PresetRole;
import com.neighborhood.board.admin.AdminModels.PrivateAuthor;
import com.neighborhood.board.admin.AdminModels.Receipt;
import com.neighborhood.board.admin.AdminRepository.AccountRow;
import com.neighborhood.board.admin.AdminRepository.AuditRow;
import com.neighborhood.board.admin.AdminRepository.DayEvents;
import com.neighborhood.board.admin.AdminRepository.DayOrders;
import com.neighborhood.board.admin.AdminRepository.DictRow;
import com.neighborhood.board.admin.AdminRepository.DocRow;
import com.neighborhood.board.admin.AdminRepository.FlagRow;
import com.neighborhood.board.admin.AdminRepository.IdemRow;
import com.neighborhood.board.admin.AdminRepository.LoginRow;
import com.neighborhood.board.admin.AdminRepository.OfferView;
import com.neighborhood.board.admin.AdminRepository.SectionRow;
import com.neighborhood.board.admin.AdminRepository.Summary;
import com.neighborhood.board.admin.AdminRepository.VersionRow;
import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.api.OrderDetailResponse;
import com.neighborhood.board.api.OrderHistoryItem;
import com.neighborhood.board.api.OrderPageResponse;
import com.neighborhood.board.api.OrderResponse;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.order.OrderRepository.OrderRow;
import com.neighborhood.board.order.OrderService;
import com.neighborhood.board.security.AdminPrincipal;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.TokenHasher;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.CannotAcquireLockException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.http.HttpHeaders;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.function.Supplier;

@Service
public class AdminService {

    private static final Set<String> ROLES = Set.of("super", "ops", "viewer");
    private static final Set<String> MEMBER_STATUS = Set.of("pending", "approved", "rejected", "revoked");
    private static final Set<String> ORDER_STATUS = Set.of("SUBMITTED", "CANCELLED", "COMPLETED");
    private static final Set<String> CATEGORIES = Set.of("idle", "meal", "sams");
    private static final Set<String> POST_STATES = Set.of("open", "closed", "hidden");
    private static final Set<String> DICT_TYPES = Set.of("reason", "pickup");
    private static final Set<String> FLAGS = Set.of("booking", "assistant", "comments");
    private static final Set<String> CLIENT_NAMES = Set.of("board_view", "post_view", "agent_open");

    private final AdminRepository admins;
    private final OrderRepository orders;
    private final OrderService orderService;
    private final MemberRepository members;
    private final TokenHasher hasher;
    private final PasswordEncoder encoder;
    private final KnowledgeIndexer indexer;
    private final JsonMapper json;
    private final java.time.Clock clock;
    private final boolean secureCookie;
    private final TransactionTemplate transactions;

    public AdminService(AdminRepository admins, OrderRepository orders, OrderService orderService,
                        MemberRepository members, TokenHasher hasher, PasswordEncoder encoder,
                        KnowledgeIndexer indexer, JsonMapper json, java.time.Clock clock,
                        @Value("${app.admin.cookie-secure:false}") boolean secureCookie,
                        PlatformTransactionManager transactions) {
        this.admins = admins;
        this.orders = orders;
        this.orderService = orderService;
        this.members = members;
        this.hasher = hasher;
        this.encoder = encoder;
        this.indexer = indexer;
        this.json = json;
        this.clock = clock;
        this.secureCookie = secureCookie;
        this.transactions = new TransactionTemplate(transactions);
    }

    public CsrfToken csrf(HttpServletRequest request, HttpServletResponse response) {
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        String cookie = AdminCookies.read(request);
        if (cookie == null || (!cookie.startsWith(AdminCookies.PRE_PREFIX)
                && admins.authenticate(hasher.hash(cookie), now()).isEmpty())) {
            cookie = AdminCookies.PRE_PREFIX + hasher.newToken();
            AdminCookies.write(response, cookie, secureCookie, Duration.ofMinutes(30));
        }
        return new CsrfToken(hasher.csrfToken(cookie));
    }

    public AdminMe login(AdminLogin body, HttpServletRequest request, HttpServletResponse response) {
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        String name = body.username().toLowerCase(Locale.ROOT);
        List<LoginRow> found = admins.findLogins(name);
        LoginRow row = found.size() == 1 ? found.get(0) : null;
        if (row == null || !row.enabled() || !"approved".equals(row.memberStatus())
                || !encoder.matches(body.password(), row.passwordHash())) {
            throw ApiException.unauthorized();
        }
        String token = hasher.newToken();
        OffsetDateTime issued = now();
        admins.insertSession(row.communityId(), row.accountId(), hasher.hash(token),
                hasher.sha256(hasher.csrfToken(token)), row.authVersion(), issued, issued.plusHours(12));
        AdminCookies.write(response, token, secureCookie, Duration.ofHours(12));
        return new AdminMe(row.accountId(), row.communityId(), row.role(), AdminAccess.permissions(row.role()));
    }

    public AdminMe me(AdminPrincipal principal) {
        AdminPrincipal actor = AdminAccess.require(principal, "metrics.read");
        return new AdminMe(actor.accountId(), actor.communityId(), actor.role(), AdminAccess.permissions(actor.role()));
    }

    public void logout(AdminPrincipal principal, HttpServletRequest request, HttpServletResponse response) {
        AdminAccess.require(principal, "metrics.read");
        String cookie = AdminCookies.read(request);
        if (cookie != null && !cookie.startsWith(AdminCookies.PRE_PREFIX)) {
            admins.revokeToken(hasher.hash(cookie), now());
        }
        AdminCookies.write(response, "", secureCookie, Duration.ZERO);
    }

    public ItemPage<AdminAccount> accounts(AdminPrincipal principal, String role, Boolean enabled, String query,
                                           String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "accounts.read");
        String useRole = oneOf(role, ROLES);
        String q = search(query);
        int size = limit(limit);
        String filter = filter(useRole, String.valueOf(enabled), q);
        TimeCursor position = timeCursor(cursor, actor.communityId(), "accounts", filter, false);
        List<AccountRow> rows = admins.listAccounts(actor.communityId(), useRole, enabled, q,
                position == null ? null : position.sort(), position == null ? null : position.id(), size + 1);
        String next = null;
        if (rows.size() > size) {
            AccountRow last = rows.get(size - 1);
            next = AdminCursor.encode(last.username(), last.accountId().toString(), actor.communityId(), "accounts", filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(AdminService::account).toList(), next);
    }

    public AdminAccount changeAccount(AdminPrincipal principal, UUID accountId, AccountPatch body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "accounts.write");
        if (body.role() == null && body.enabled() == null) {
            throw ApiException.validation();
        }
        if (body.role() != null && !ROLES.contains(body.role())) {
            throw ApiException.validation();
        }
        byte[] hash = hasher.sha256(accountId + "\n" + body.role() + "\n" + body.enabled() + "\n" + body.reason() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "account-change", requestKey, hash, accountId).isPresent()) {
                return account(admins.lockAccount(actor.communityId(), accountId).orElseThrow(ApiException::notFound));
            }
            admins.lockCommunity(actor.communityId());
            AccountRow target = admins.lockAccount(actor.communityId(), accountId).orElseThrow(ApiException::notFound);
            if (target.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            if (actor.accountId().equals(target.accountId())) {
                throw ApiException.validation();
            }
            String role = body.role() == null ? target.role() : body.role();
            boolean enabled = body.enabled() == null ? target.enabled() : body.enabled();
            boolean removesLastSuper = "super".equals(target.role()) && target.enabled()
                    && (!"super".equals(role) || !enabled)
                    && admins.countOtherEnabledSupers(actor.communityId(), target.accountId()) == 0;
            if (removesLastSuper) {
                throw ApiException.validation();
            }
            OffsetDateTime at = now();
            if (admins.updateAccount(actor.communityId(), accountId, role, enabled, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            admins.revokeAccountSessions(accountId, at);
            AccountRow updated = admins.lockAccount(actor.communityId(), accountId).orElseThrow();
            audit(actor, "account.change", "account", accountId.toString(), requestKey, body.reason(), at,
                    map("role", target.role(), "enabled", target.enabled(), "version", target.version()),
                    map("role", updated.role(), "enabled", updated.enabled(), "version", updated.version()));
            return account(updated);
        });
    }

    public ItemPage<PresetRole> roles(AdminPrincipal principal, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "roles.read");
        int size = limit(limit);
        List<PresetRole> all = List.of(
                new PresetRole("super", AdminAccess.label("super"), AdminAccess.SUPER),
                new PresetRole("ops", AdminAccess.label("ops"), AdminAccess.OPS),
                new PresetRole("viewer", AdminAccess.label("viewer"), AdminAccess.VIEWER));
        int start = 0;
        if (cursor != null) {
            if (cursor.isBlank()) {
                throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
            }
            AdminCursor decoded = AdminCursor.decode(cursor, actor.communityId(), "roles", "");
            start = switch (decoded.id()) {
                case "super" -> 1;
                case "ops" -> 2;
                case "viewer" -> 3;
                default -> throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
            };
        }
        List<PresetRole> page = all.subList(Math.min(start, all.size()), Math.min(start + size, all.size()));
        String next = start + size < all.size()
                ? AdminCursor.encode(page.get(page.size() - 1).role(), page.get(page.size() - 1).role(),
                actor.communityId(), "roles", "")
                : null;
        return new ItemPage<>(page, next);
    }

    public OrderPageResponse orders(AdminPrincipal principal, String orderId, String query, String status, String source,
                                    String from, String to, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "orders.read");
        UUID id = uuid(orderId);
        String useStatus = oneOf(status, ORDER_STATUS);
        String useSource = oneOf(source, Set.of("manual", "agent"));
        String q = search(query);
        Range range = range(from, to, true);
        int size = limit(limit);
        String filter = filter(String.valueOf(id), q, useStatus, useSource, String.valueOf(range.from()), String.valueOf(range.to()));
        TimeCursor position = timeCursor(cursor, actor.communityId(), "orders", filter, true);
        List<OrderRow> rows = orders.listAdmin(actor.communityId(), id, useStatus, useSource, q,
                range.start(), range.end(), position == null ? null : position.at(), position == null ? null : position.id(),
                size + 1);
        String next = null;
        if (rows.size() > size) {
            OrderRow last = rows.get(size - 1);
            next = AdminCursor.encode(last.createdAt().toInstant().toString(), last.id().toString(),
                    actor.communityId(), "orders", filter);
            rows = rows.subList(0, size);
        }
        return new OrderPageResponse(rows.stream().map(AdminService::order).toList(), next);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public OrderDetailResponse order(AdminPrincipal principal, UUID orderId) {
        AdminPrincipal actor = AdminAccess.require(principal, "orders.read");
        OrderRow order = orders.findInCommunity(actor.communityId(), orderId).orElseThrow(ApiException::notFound);
        List<OrderHistoryItem> history = orders.history(actor.communityId(), orderId, order.buyerId(), order.sellerId())
                .stream()
                .map(item -> new OrderHistoryItem(item.status(), item.at(), item.actorKind()))
                .toList();
        return detail(order, history);
    }

    public OrderResponse completeOrder(AdminPrincipal principal, UUID orderId, long version, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "orders.complete");
        return orderService.completeByAdmin(actor.communityId(), actor.accountId(), actor.memberId(), orderId, version, requestKey);
    }

    public ItemPage<MemberView> members(AdminPrincipal principal, String query, String status, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "members.read");
        String useStatus = oneOf(status, MEMBER_STATUS);
        return memberPage(actor, useStatus, search(query), cursor, limit, true);
    }

    public MemberView member(AdminPrincipal principal, UUID memberId) {
        AdminPrincipal actor = AdminAccess.require(principal, "members.read");
        return member(admins.lockMember(actor.communityId(), memberId).orElseThrow(ApiException::notFound), false);
    }

    public MemberView review(AdminPrincipal principal, UUID memberId, MemberReview body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "members.review");
        if (!Set.of("approve", "reject", "revoke").contains(body.decision())) {
            throw ApiException.validation();
        }
        if (("reject".equals(body.decision()) || "revoke".equals(body.decision()))
                && (body.reason() == null || body.reason().isBlank())) {
            throw ApiException.validation();
        }
        byte[] hash = hasher.sha256(memberId + "\n" + body.decision() + "\n" + body.reason() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "member-review", requestKey, hash, memberId).isPresent()) {
                return member(admins.lockMember(actor.communityId(), memberId).orElseThrow(ApiException::notFound), false);
            }
            var current = admins.lockMember(actor.communityId(), memberId).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            String next = switch (body.decision()) {
                case "approve" -> "approved";
                case "reject" -> "rejected";
                default -> "revoked";
            };
            boolean allowed = ("approve".equals(body.decision()) || "reject".equals(body.decision()))
                    && "pending".equals(current.status())
                    || "revoke".equals(body.decision()) && "approved".equals(current.status());
            if (!allowed) {
                throw ApiException.validation();
            }
            OffsetDateTime at = now();
            String reason = body.reason() == null || body.reason().isBlank() ? null : body.reason();
            if (admins.updateMember(actor.communityId(), memberId, next, reason, at, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            if ("revoke".equals(body.decision())) {
                admins.revokeMemberSessions(actor.communityId(), memberId, at);
            }
            var updated = admins.lockMember(actor.communityId(), memberId).orElseThrow();
            audit(actor, "member.review", "member", memberId.toString(), requestKey,
                    reason == null ? "通过申请" : reason, at,
                    map("state", current.status(), "version", current.version()),
                    map("state", updated.status(), "version", updated.version(), "reasonLabel", reason));
            return member(updated, false);
        });
    }

    public ItemPage<PostView> posts(AdminPrincipal principal, String category, String state, String query,
                                    String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "posts.read");
        String useCategory = oneOf(category, CATEGORIES);
        String useState = oneOf(state, POST_STATES);
        String q = search(query);
        int size = limit(limit);
        String filter = filter(useCategory, useState, q);
        TimeCursor position = timeCursor(cursor, actor.communityId(), "posts", filter, true);
        List<AdminRepository.PostView> rows = admins.listPosts(actor.communityId(), useCategory, useState, q,
                position == null ? null : position.at(), position == null ? null : position.id(), size + 1);
        String next = null;
        if (rows.size() > size) {
            AdminRepository.PostView last = rows.get(size - 1);
            next = AdminCursor.encode(last.createdAt().toInstant().toString(), last.postId().toString(),
                    actor.communityId(), "posts", filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(row -> post(actor.communityId(), row)).toList(), next);
    }

    public PostDetail post(AdminPrincipal principal, UUID postId) {
        AdminPrincipal actor = AdminAccess.require(principal, "posts.read");
        AdminRepository.PostView row = admins.lockPost(actor.communityId(), postId).orElseThrow(ApiException::notFound);
        return postDetail(actor, row);
    }

    public PostView pin(AdminPrincipal principal, UUID postId, PinRequest body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "posts.moderate");
        byte[] hash = hasher.sha256(postId + "\n" + body.pinned() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "post-pin", requestKey, hash, postId).isPresent()) {
                return post(actor.communityId(), admins.lockPost(actor.communityId(), postId).orElseThrow(ApiException::notFound));
            }
            AdminRepository.PostView current = admins.lockPost(actor.communityId(), postId).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            OffsetDateTime pinnedAt = body.pinned() ? at : null;
            if (admins.pinPost(actor.communityId(), postId, pinnedAt, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            AdminRepository.PostView updated = admins.lockPost(actor.communityId(), postId).orElseThrow();
            audit(actor, "post.pin", "post", postId.toString(), requestKey, body.pinned() ? "置顶" : "取消置顶", at,
                    map("pinned", current.pinned(), "version", current.version(), "state", current.state()),
                    map("pinned", updated.pinned(), "version", updated.version(), "state", updated.state()));
            return post(actor.communityId(), updated);
        });
    }

    public PostView hidePost(AdminPrincipal principal, UUID postId, ModerateRequest body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "posts.moderate");
        return moderatePost(actor, postId, body, requestKey);
    }

    public ItemPage<CommentView> comments(AdminPrincipal principal, String postId, Boolean hidden, String query,
                                          String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "comments.read");
        UUID id = uuid(postId);
        String q = search(query);
        int size = limit(limit);
        String filter = filter(String.valueOf(id), String.valueOf(hidden), q);
        TimeCursor position = timeCursor(cursor, actor.communityId(), "comments", filter, true);
        List<AdminRepository.CommentView> rows = admins.listComments(actor.communityId(), id, hidden, q,
                position == null ? null : position.at(), position == null ? null : position.id(), size + 1);
        String next = null;
        if (rows.size() > size) {
            AdminRepository.CommentView last = rows.get(size - 1);
            next = AdminCursor.encode(last.createdAt().toInstant().toString(), last.commentId().toString(),
                    actor.communityId(), "comments", filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(AdminService::comment).toList(), next);
    }

    public CommentDetail comment(AdminPrincipal principal, UUID commentId) {
        AdminPrincipal actor = AdminAccess.require(principal, "comments.read");
        return commentDetail(admins.lockComment(actor.communityId(), commentId).orElseThrow(ApiException::notFound));
    }

    public CommentView hideComment(AdminPrincipal principal, UUID commentId, ModerateRequest body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "comments.moderate");
        byte[] hash = hasher.sha256(commentId + "\n" + body.reasonCode() + "\n" + body.reasonNote() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "comment-hide", requestKey, hash, commentId).isPresent()) {
                return comment(admins.lockComment(actor.communityId(), commentId).orElseThrow(ApiException::notFound));
            }
            String label = reasonLabel(actor, body.reasonCode());
            var current = admins.lockComment(actor.communityId(), commentId).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            String stored = storedReason(label, body.reasonNote());
            if (admins.hideComment(actor.communityId(), commentId, stored, at, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            var updated = admins.lockComment(actor.communityId(), commentId).orElseThrow();
            audit(actor, "comment.hide", "comment", commentId.toString(), requestKey, moderationAuditReason(label, body.reasonNote()), at,
                    map("state", current.hidden() ? "hidden" : "visible", "version", current.version()),
                    map("state", "hidden", "version", updated.version(), "reasonLabel", label));
            return comment(updated);
        });
    }

    public ItemPage<FeatureFlag> flags(AdminPrincipal principal, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "flags.read");
        int size = limit(limit);
        String code = null;
        if (cursor != null) {
            if (cursor.isBlank()) {
                throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
            }
            code = AdminCursor.decode(cursor, actor.communityId(), "flags", "").id();
        }
        List<FlagRow> rows = admins.listFlags(actor.communityId(), code, size + 1);
        String next = null;
        if (rows.size() > size) {
            FlagRow last = rows.get(size - 1);
            next = AdminCursor.encode(last.code(), last.code(), actor.communityId(), "flags", "");
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(AdminService::flag).toList(), next);
    }

    public FeatureFlag updateFlag(AdminPrincipal principal, String code, FlagEdit body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "flags.write");
        if (!FLAGS.contains(code)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        byte[] hash = hasher.sha256(code + "\n" + body.enabled() + "\n" + body.reason() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "flag-update", requestKey, hash, actor.accountId()).isPresent()) {
                return flag(admins.lockFlag(actor.communityId(), code).orElseThrow(ApiException::notFound));
            }
            FlagRow current = admins.lockFlag(actor.communityId(), code).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            if (admins.updateFlag(actor.communityId(), code, body.enabled(), actor.accountId(), at, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            FlagRow updated = admins.lockFlag(actor.communityId(), code).orElseThrow();
            audit(actor, "flag.update", "feature_flag", code, requestKey, body.reason(), at,
                    map("enabled", current.enabled(), "version", current.version(), "state", code),
                    map("enabled", updated.enabled(), "version", updated.version(), "state", code));
            return flag(updated);
        });
    }

    public ItemPage<DictionaryItem> dictionary(AdminPrincipal principal, String type, Boolean enabled, String query,
                                               String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "dictionaries.read");
        return dictPage(actor, type, enabled, query, cursor, limit, "dict");
    }

    public DictionaryItem createDict(AdminPrincipal principal, String type, DictCreate body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "dictionaries.write");
        requireDict(type);
        UUID id = UUID.randomUUID();
        String payload = type + "\n" + body.code() + "\n" + body.label() + "\n" + body.sortOrder() + "\n" + body.enabled();
        byte[] hash = dictHash(type, payload, body.reason());
        return retry(() -> {
            Optional<UUID> replay = claim(actor, "dict-create", requestKey, hash, id);
            if (replay.isPresent()) {
                return dict(admins.lockDict(actor.communityId(), type, replay.get()).orElseThrow(ApiException::notFound));
            }
            OffsetDateTime at = now();
            try {
                admins.insertDict(id, actor.communityId(), type, body.code(), body.label(), body.sortOrder(),
                        body.enabled(), actor.accountId(), at);
            } catch (DataIntegrityViolationException ex) {
                throw ApiException.validation();
            }
            DictRow created = admins.lockDict(actor.communityId(), type, id).orElseThrow();
            audit(actor, "dict.create", "dictionary", id.toString(), requestKey,
                    body.reason() == null ? "新增字典项" : body.reason(), at, map(), dictSummary(type, created));
            return dict(created);
        });
    }

    public DictionaryItem updateDict(AdminPrincipal principal, String type, UUID id, DictEdit body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "dictionaries.write");
        requireDict(type);
        String payload = id + "\n" + body.label() + "\n" + body.sortOrder() + "\n" + body.enabled() + "\n" + body.version();
        byte[] hash = dictHash(type, payload, body.reason());
        return retry(() -> {
            if (claim(actor, "dict-update", requestKey, hash, id).isPresent()) {
                // Old clients omit the reason; their stored hash predates the type binding.
                return dict(admins.lockDict(actor.communityId(), type, id).orElseThrow(() ->
                        ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求")));
            }
            DictRow current = admins.lockDict(actor.communityId(), type, id).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            if (admins.updateDict(actor.communityId(), id, body.label(), body.sortOrder(), body.enabled(),
                    actor.accountId(), at, body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            DictRow updated = admins.lockDict(actor.communityId(), type, id).orElseThrow();
            audit(actor, "dict.update", "dictionary", id.toString(), requestKey,
                    body.reason() == null ? "编辑字典项" : body.reason(), at, dictSummary(type, current), dictSummary(type, updated));
            return dict(updated);
        });
    }

    public ItemPage<DictionaryItem> formOptions(AdminPrincipal principal, String type, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "forms.read");
        return dictPage(actor, type, true, null, cursor, limit, "forms");
    }

    public ItemPage<DictionaryItem> residentPickup(UUID memberId, String cursor, Integer limit) {
        MemberRow member = requireApproved(memberId);
        int size = limit(limit);
        String filter = "pickup";
        NameCursor position = nameCursor(cursor, member.communityId(), "resident-pickup", filter);
        List<DictRow> rows = admins.listDict(member.communityId(), "pickup", true, null,
                position == null ? null : position.sort(), position == null ? null : position.id(), size + 1);
        return dictItems(member.communityId(), "resident-pickup", filter, rows, size);
    }

    public ItemPage<Knowledge> knowledgeList(AdminPrincipal principal, String status, String query,
                                             String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.read");
        String useStatus = oneOf(status, Set.of("draft", "published", "withdrawn"));
        String q = search(query);
        int size = limit(limit);
        String filter = filter(useStatus, q);
        TimeCursor position = timeCursor(cursor, actor.communityId(), "knowledge", filter, true);
        List<UUID> ids = admins.listDocs(actor.communityId(), useStatus, q, position == null ? null : position.at(),
                position == null ? null : position.id(), size + 1);
        String next = null;
        if (ids.size() > size) {
            UUID last = ids.get(size - 1);
            OffsetDateTime created = admins.docCreatedAt(actor.communityId(), last).orElseThrow();
            next = AdminCursor.encode(created.toInstant().toString(), last.toString(), actor.communityId(), "knowledge", filter);
            ids = ids.subList(0, size);
        }
        return new ItemPage<>(ids.stream().map(id -> knowledge(actor.communityId(), id)).toList(), next);
    }

    public Knowledge knowledge(AdminPrincipal principal, UUID docId) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.read");
        return knowledge(actor.communityId(), docId);
    }

    public KnowledgePreview previewKnowledge(AdminPrincipal principal, MultipartFile file) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.write");
        String name = file.getOriginalFilename();
        if (file.isEmpty() || file.getSize() > 4 * 1024 * 1024 || name == null
                || !name.matches("(?i)[^/\\\\\\p{Cntrl}]{1,160}\\.(txt|md|markdown|docx|pdf)")) {
            throw ApiException.status(422, "INVALID_DOCUMENT", "请选择 4 MB 以内的 TXT、Markdown、DOCX 或文字版 PDF。");
        }
        try {
            var parsed = indexer.preview(name, file.getBytes());
            String body = knowledgeBody(parsed.sections());
            String duplicate = admins.matchingKnowledgeTitle(actor.communityId(), body).orElse(null);
            return new KnowledgePreview(parsed.title(), parsed.sections(), parsed.chunks(), duplicate,
                    parsed.vectorEnabled());
        } catch (java.io.IOException ex) {
            throw ApiException.status(422, "INVALID_DOCUMENT", "无法读取文件，请重新选择。");
        }
    }

    public DraftRetrieval testKnowledgeDraft(AdminPrincipal principal, DraftQuery body) {
        AdminAccess.require(principal, "knowledge.write");
        int length = body.sections().stream().mapToInt(s -> s.text().codePointCount(0, s.text().length())).sum();
        if (length > 100_000) {
            throw ApiException.status(422, "INVALID_DOCUMENT", "试问草稿的正文合计不能超过 10 万字。");
        }
        return indexer.testDraft(body);
    }

    public Knowledge createKnowledge(AdminPrincipal principal, KnowledgeWrite body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.write");
        UUID id = UUID.randomUUID();
        byte[] hash = hasher.sha256("create\n" + body.title() + "\n" + sectionHash(body.sections()));
        return retry(() -> {
            Optional<UUID> replay = claim(actor, "knowledge-create", requestKey, hash, id);
            if (replay.isPresent()) {
                return knowledge(actor.communityId(), replay.get());
            }
            OffsetDateTime at = now();
            admins.insertDoc(id, actor.communityId(), at);
            writeContent(actor.communityId(), id, 1, body.title(), body.sections(), "draft", at, false);
            audit(actor, "knowledge.create", "knowledge", id.toString(), requestKey, body.title(), at,
                    map(), map("state", "draft", "label", body.title(), "version", 1L, "publishedVersion", null));
            return knowledge(actor.communityId(), id);
        });
    }

    public Knowledge editKnowledge(AdminPrincipal principal, UUID docId, KnowledgeEdit body, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.write");
        byte[] hash = hasher.sha256(docId + "\n" + body.version() + "\n" + body.title() + "\n" + sectionHash(body.sections()));
        return retry(() -> {
            if (claim(actor, "knowledge-edit", requestKey, hash, docId).isPresent()) {
                return knowledge(actor.communityId(), docId);
            }
            DocRow doc = admins.lockDoc(actor.communityId(), docId).orElseThrow(ApiException::notFound);
            if (doc.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            VersionRow latest = admins.latestVersion(actor.communityId(), docId).orElseThrow(ApiException::notFound);
            OffsetDateTime at = now();
            int contentVersion = latest.version();
            // A failed acknowledgement can follow a successful remote write.
            // Retry keeps its version, but a content edit needs a new Agent digest key.
            boolean replace = "draft".equals(latest.indexState());
            if (!replace) {
                contentVersion = latest.version() + 1;
            }
            writeContent(actor.communityId(), docId, contentVersion, body.title(), body.sections(), "draft", at, replace);
            if (admins.bumpDoc(actor.communityId(), docId, doc.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            audit(actor, "knowledge.edit", "knowledge", docId.toString(), requestKey, body.title(), at,
                    map("label", latest.title(), "version", doc.version(), "state", latest.indexState()),
                    map("label", body.title(), "version", doc.version() + 1, "state", "draft"));
            return knowledge(actor.communityId(), docId);
        });
    }

    public Knowledge publish(AdminPrincipal principal, UUID docId, long version, String requestKey) {
        return index(principal, docId, version, requestKey, "knowledge-publish", false);
    }

    public Knowledge retry(AdminPrincipal principal, UUID docId, long version, String requestKey) {
        return index(principal, docId, version, requestKey, "knowledge-retry", true);
    }

    public Knowledge withdraw(AdminPrincipal principal, UUID docId, long version, String requestKey) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.write");
        byte[] hash = hasher.sha256("withdraw\n" + docId + "\n" + version);
        return retry(() -> {
            if (claim(actor, "knowledge-withdraw", requestKey, hash, docId).isPresent()) {
                return knowledge(actor.communityId(), docId);
            }
            DocRow doc = admins.lockDoc(actor.communityId(), docId).orElseThrow(ApiException::notFound);
            if (doc.version() != version) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            if (doc.publishedVersion() != null) {
                indexer.withdrawIndexed(actor.communityId(), docId, doc.publishedVersion());
            }
            if (admins.withdraw(actor.communityId(), docId, at, version) != 1) {
                throw ApiException.validation();
            }
            audit(actor, "knowledge.withdraw", "knowledge", docId.toString(), requestKey, "撤回知识", at,
                    map("publishedVersion", doc.publishedVersion(), "version", doc.version(), "state", "published"),
                    map("publishedVersion", null, "version", version + 1, "state", "withdrawn"));
            return knowledge(actor.communityId(), docId);
        });
    }

    public Metrics metrics(AdminPrincipal principal, String from, String to, String source) {
        AdminPrincipal actor = AdminAccess.require(principal, "metrics.read");
        String useSource = oneOf(source, Set.of("manual", "agent"));
        Range range = range(from, to, false);
        Summary summary = admins.metrics(actor.communityId(), range.start(), range.end(), range.asOf(), useSource);
        Map<LocalDate, DayOrders> ordersByDay = new LinkedHashMap<>();
        for (DayOrders day : admins.dailyOrders(actor.communityId(), range.start(), range.end(), range.asOf(), useSource)) {
            ordersByDay.put(day.day(), day);
        }
        List<MetricDay> daily = new ArrayList<>();
        for (LocalDate day = range.from(); day.isBefore(range.to()); day = day.plusDays(1)) {
            DayOrders row = ordersByDay.get(day);
            daily.add(new MetricDay(day, row == null ? 0 : (int) row.submitted(), row == null ? 0 : (int) row.portions()));
        }
        long total = summary.manualOrders() + summary.agentOrders();
        return new Metrics(range.from(), range.to(), "Asia/Shanghai", range.asOf(),
                (int) summary.submittedOrders(), (int) summary.portions(), (int) summary.draftsCreated(),
                (int) summary.draftsConverted(), rate(summary.draftsConverted(), summary.draftsCreated()),
                admins.pendingMembers(actor.communityId()), daily, List.of(
                new MetricSource("manual", (int) summary.manualOrders(), rate(summary.manualOrders(), total)),
                new MetricSource("agent", (int) summary.agentOrders(), rate(summary.agentOrders(), total))));
    }

    public OrderLedger orderLedger(AdminPrincipal principal, String from, String to, String source) {
        var actor = AdminAccess.require(principal, "orders.read");
        var useSource = oneOf(source, Set.of("manual", "agent"));
        var range = range(from, to, false);
        Map<LocalDate, Map<String, OrderTotals>> groups = new LinkedHashMap<>();
        for (var row : admins.ledger(actor.communityId(), range.start(), range.end(), range.asOf(), useSource)) {
            groups.computeIfAbsent(row.day(), unused -> new LinkedHashMap<>()).put(row.status(), row.totals());
        }
        var days = range.from().datesUntil(range.to())
                .map(day -> LedgerDay.from(day, groups.getOrDefault(day, Map.of()))).toList();
        return new OrderLedger(range.from(), range.to(), "Asia/Shanghai", range.asOf(), days);
    }

    public EventMetrics events(AdminPrincipal principal, String from, String to) {
        AdminPrincipal actor = AdminAccess.require(principal, "events.read");
        Range range = range(from, to, false);
        Map<LocalDate, DayEvents> byDay = new LinkedHashMap<>();
        for (DayEvents day : admins.dailyEvents(actor.communityId(), range.start(), range.end(), range.asOf())) {
            byDay.put(day.day(), day);
        }
        List<EventDay> daily = new ArrayList<>();
        for (LocalDate day = range.from(); day.isBefore(range.to()); day = day.plusDays(1)) {
            DayEvents row = byDay.get(day);
            long turns = row == null ? 0 : row.faqTurns();
            long answered = row == null ? 0 : row.answered();
            daily.add(new EventDay(day, row == null ? 0 : (int) row.dau(), (int) turns, (int) answered, rate(answered, turns)));
        }
        List<EventCount> counts = admins.eventCounts(actor.communityId(), range.start(), range.end(), range.asOf()).stream()
                .map(row -> new EventCount(row.name(), row.count()))
                .toList();
        return new EventMetrics(range.from(), range.to(), "Asia/Shanghai", range.asOf(), daily, counts);
    }

    public ItemPage<Audit> audits(AdminPrincipal principal, String actorId, String objectType, String objectId,
                                  String action, String from, String to, String cursor, Integer limit) {
        AdminPrincipal actor = AdminAccess.require(principal, "audit.read");
        UUID actorFilter = uuid(actorId);
        if (objectType != null && (objectType.isBlank() || objectType.length() > 64)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        if (objectId != null && (objectId.isBlank() || objectId.length() > 128)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        if (action != null && (action.isBlank() || action.length() > 96)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        Range range = range(from, to, true);
        int size = limit(limit);
        String filter = filter(String.valueOf(actorFilter), objectType, objectId, action,
                String.valueOf(range.from()), String.valueOf(range.to()));
        TimeCursor position = timeCursor(cursor, actor.communityId(), "audit", filter, true);
        List<AuditRow> rows = admins.listAudit(actor.communityId(), actorFilter, objectType, objectId, action,
                range.start(), range.end(), position == null ? null : position.at(), position == null ? null : position.id(),
                size + 1);
        String next = null;
        if (rows.size() > size) {
            AuditRow last = rows.get(size - 1);
            next = AdminCursor.encode(last.occurredAt().toInstant().toString(), last.auditId().toString(),
                    actor.communityId(), "audit", filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(this::auditItem).toList(), next);
    }

    public Receipt collect(UUID memberId, ClientEvents body) {
        MemberRow member = requireApproved(memberId);
        for (var event : body.events()) {
            if (event.schemaVersion() == null || event.schemaVersion() != 1 || !CLIENT_NAMES.contains(event.name())) {
                throw ApiException.validation();
            }
            boolean postView = "post_view".equals(event.name());
            if (postView == (event.postId() == null)) {
                throw ApiException.validation();
            }
            if (postView && !admins.postInCommunity(member.communityId(), event.postId())) {
                throw ApiException.validation();
            }
        }
        return retry(() -> {
            int accepted = 0;
            int duplicates = 0;
            Set<UUID> seen = new java.util.HashSet<>();
            OffsetDateTime received = now();
            for (var event : body.events()) {
                if (!seen.add(event.eventId())) {
                    duplicates++;
                    continue;
                }
                boolean inserted = admins.insertClientEvent(event.eventId(), member.communityId(), event.name(),
                        event.occurredAt(), received, hasher.actorKey(member.communityId(), member.memberId()), trace());
                if (inserted) {
                    accepted++;
                } else {
                    duplicates++;
                }
            }
            return new Receipt(accepted, duplicates);
        });
    }

    private Knowledge index(AdminPrincipal principal, UUID docId, long version, String requestKey, String operation,
                            boolean retryOnly) {
        AdminPrincipal actor = AdminAccess.require(principal, "knowledge.write");
        byte[] hash = hasher.sha256(operation + "\n" + docId + "\n" + version);
        return retry(() -> {
            if (claim(actor, operation, requestKey, hash, docId).isPresent()) {
                return knowledge(actor.communityId(), docId);
            }
            DocRow doc = admins.lockDoc(actor.communityId(), docId).orElseThrow(ApiException::notFound);
            if (doc.version() != version) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            VersionRow latest = admins.latestVersion(actor.communityId(), docId).orElseThrow(ApiException::notFound);
            // An Agent withdrawal is final for this content version, including in local mode.
            if (doc.withdrawnAt() != null && "ready".equals(latest.indexState())) {
                throw ApiException.validation();
            }
            boolean currentReady = "ready".equals(latest.indexState()) && doc.publishedVersion() != null
                    && latest.version() == doc.publishedVersion() && doc.withdrawnAt() == null;
            if (currentReady && !retryOnly) {
                return knowledge(actor.communityId(), docId);
            }
            if (retryOnly && !currentReady && (doc.withdrawnAt() != null || !"failed".equals(latest.indexState()))) {
                throw ApiException.validation();
            }
            if (currentReady && !indexer.remoteConfigured()) {
                throw ApiException.status(503, "SERVICE_UNAVAILABLE", "未配置智能体知识索引，无法重新同步。");
            }
            OffsetDateTime at = now();
            String auditAction = "knowledge-retry".equals(operation) ? "knowledge.retry" : "knowledge.publish";
            boolean failed = indexer.failThisRequest();
            if (!failed) {
                List<KnowledgeSection> sections = admins.chunks(actor.communityId(), docId, latest.version()).stream()
                        .map(row -> new KnowledgeSection(row.section(), row.text()))
                        .toList();
                failed = !indexer.ensureIndexed(actor.communityId(), docId, latest.version(), latest.title(), sections);
            }
            if (currentReady) {
                if (failed) {
                    throw ApiException.status(503, "SERVICE_UNAVAILABLE", "知识索引同步失败，已发布版本保持不变，请稍后重试。");
                }
                Map<String, Object> unchanged = map("state", latest.indexState(), "version", doc.version(),
                        "publishedVersion", doc.publishedVersion());
                audit(actor, auditAction, "knowledge", docId.toString(), requestKey, "重新同步已发布知识索引", at,
                        unchanged, unchanged);
                return knowledge(actor.communityId(), docId);
            }
            if (failed) {
                admins.markIndex(actor.communityId(), docId, latest.version(), "failed", at);
                audit(actor, auditAction, "knowledge", docId.toString(), requestKey, "索引失败", at,
                        map("state", latest.indexState(), "version", doc.version(), "publishedVersion", doc.publishedVersion()),
                        map("state", "failed", "version", doc.version(), "publishedVersion", doc.publishedVersion()));
                return knowledge(actor.communityId(), docId);
            }
            admins.markIndex(actor.communityId(), docId, latest.version(), "ready", at);
            if (admins.publish(actor.communityId(), docId, latest.version(), doc.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            audit(actor, auditAction, "knowledge", docId.toString(), requestKey, "发布知识", at,
                    map("state", latest.indexState(), "version", doc.version(), "publishedVersion", doc.publishedVersion()),
                    map("state", "ready", "version", doc.version() + 1, "publishedVersion", latest.version()));
            return knowledge(actor.communityId(), docId);
        });
    }

    private PostView moderatePost(AdminPrincipal actor, UUID postId, ModerateRequest body, String requestKey) {
        byte[] hash = hasher.sha256(postId + "\n" + body.reasonCode() + "\n" + body.reasonNote() + "\n" + body.version());
        return retry(() -> {
            if (claim(actor, "post-hide", requestKey, hash, postId).isPresent()) {
                return post(actor.communityId(), admins.lockPost(actor.communityId(), postId).orElseThrow(ApiException::notFound));
            }
            String label = reasonLabel(actor, body.reasonCode());
            admins.lockOfferByPost(actor.communityId(), postId);
            AdminRepository.PostView current = admins.lockPost(actor.communityId(), postId).orElseThrow(ApiException::notFound);
            if (current.version() != body.version()) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            OffsetDateTime at = now();
            if (admins.hidePost(actor.communityId(), postId, storedReason(label, body.reasonNote()), body.version()) != 1) {
                throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
            }
            admins.disableOffer(actor.communityId(), postId);
            AdminRepository.PostView updated = admins.lockPost(actor.communityId(), postId).orElseThrow();
            audit(actor, "post.hide", "post", postId.toString(), requestKey, moderationAuditReason(label, body.reasonNote()), at,
                    map("state", current.state(), "version", current.version(), "pinned", current.pinned()),
                    map("state", "hidden", "version", updated.version(), "reasonLabel", label, "pinned", false));
            return post(actor.communityId(), updated);
        });
    }

    private ItemPage<MemberView> memberPage(AdminPrincipal actor, String status, String query, String cursor,
                                            Integer limit, boolean hideBuilding) {
        int size = limit(limit);
        String filter = filter(status, query);
        TimeCursor position = timeCursor(cursor, actor.communityId(), "members", filter, true);
        List<AdminRepository.MemberView> rows = admins.listMembers(actor.communityId(), status, query,
                position == null ? null : position.at(), position == null ? null : position.id(), size + 1);
        String next = null;
        if (rows.size() > size) {
            AdminRepository.MemberView last = rows.get(size - 1);
            next = AdminCursor.encode(last.createdAt().toInstant().toString(), last.memberId().toString(),
                    actor.communityId(), "members", filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(row -> member(row, hideBuilding)).toList(), next);
    }

    private ItemPage<DictionaryItem> dictPage(AdminPrincipal actor, String type, Boolean enabled, String query,
                                              String cursor, Integer limit, String list) {
        requireDict(type);
        String q = search(query);
        int size = limit(limit);
        String filter = filter(type, String.valueOf(enabled), q);
        NameCursor position = nameCursor(cursor, actor.communityId(), list, filter);
        List<DictRow> rows = admins.listDict(actor.communityId(), type, enabled, q,
                position == null ? null : position.sort(), position == null ? null : position.id(), size + 1);
        return dictItems(actor.communityId(), list, filter, rows, size);
    }

    private ItemPage<DictionaryItem> dictItems(UUID communityId, String list, String filter, List<DictRow> rows, int size) {
        String next = null;
        if (rows.size() > size) {
            DictRow last = rows.get(size - 1);
            next = AdminCursor.encode(dictSort(last), last.id().toString(), communityId, list, filter);
            rows = rows.subList(0, size);
        }
        return new ItemPage<>(rows.stream().map(AdminService::dict).toList(), next);
    }

    private Knowledge knowledge(UUID communityId, UUID docId) {
        DocRow doc = admins.lockDoc(communityId, docId).orElseThrow(ApiException::notFound);
        VersionRow latest = admins.latestVersion(communityId, docId).orElseThrow(ApiException::notFound);
        List<KnowledgeSection> sections = admins.chunks(communityId, docId, latest.version()).stream()
                .map(row -> new KnowledgeSection(row.section(), row.text()))
                .toList();
        String status = doc.withdrawnAt() != null ? "withdrawn" : doc.publishedVersion() != null ? "published" : "draft";
        return new Knowledge(doc.id(), doc.version(), latest.title(), sections, status,
                doc.publishedVersion() == null ? null : doc.publishedVersion().longValue(),
                latest.indexState(), latest.updatedAt());
    }

    private static String knowledgeBody(List<KnowledgeSection> sections) {
        return sections.stream().map(section -> section.section() + "\n" + section.text())
                .collect(java.util.stream.Collectors.joining("\n\n"));
    }

    private void writeContent(UUID communityId, UUID docId, int version, String title,
                              List<KnowledgeSection> sections, String indexState, OffsetDateTime at, boolean replace) {
        String body = knowledgeBody(sections);
        List<SectionRow> chunks = sections.stream()
                .map(section -> new SectionRow(section.section(), section.section(), section.text()))
                .toList();
        if (replace) {
            admins.updateVersion(communityId, docId, version, title, body, indexState, at);
        } else {
            admins.insertVersion(communityId, docId, version, title, body, indexState, at);
        }
        admins.replaceChunks(communityId, docId, version, chunks);
    }

    private String reasonLabel(AdminPrincipal actor, String code) {
        if (code == null || !code.matches("^[A-Z][A-Z0-9_]{0,63}$")) {
            throw ApiException.validation();
        }
        return admins.lockEnabledReason(actor.communityId(), code).orElseThrow(ApiException::validation);
    }

    private Optional<UUID> claim(AdminPrincipal actor, String operation, String requestKey, byte[] hash, UUID resultId) {
        requireKey(requestKey);
        Optional<IdemRow> inserted = admins.insertIdempotency(actor.communityId(), actor.memberId(), operation, requestKey, hash, resultId);
        if (inserted.isPresent()) {
            return Optional.empty();
        }
        IdemRow existing = admins.lockIdempotency(actor.communityId(), actor.memberId(), operation, requestKey)
                .orElseThrow(() -> new CannotAcquireLockException("幂等结果尚未可见"));
        if (!Arrays.equals(existing.requestHash(), hash)) {
            throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
        }
        return Optional.of(existing.resultId());
    }

    private void audit(AdminPrincipal actor, String action, String objectType, String objectId, String requestKey,
                       String reason, OffsetDateTime at, Map<String, Object> before, Map<String, Object> after) {
        admins.insertAudit(actor.communityId(), actor.accountId(), action, objectType, objectId, requestKey, trace(),
                json.writeValueAsString(before), json.writeValueAsString(after), reason, at);
    }

    private Audit auditItem(AuditRow row) {
        return new Audit(row.auditId(), row.actorId(), row.action(), row.objectType(), row.objectId(),
                flat(row.beforeSummary()), flat(row.afterSummary()), row.reason(), row.traceId(), row.occurredAt());
    }

    private Map<String, Object> flat(String text) {
        JsonNode node = json.readTree(text);
        Map<String, Object> values = new LinkedHashMap<>();
        for (Map.Entry<String, JsonNode> field : node.properties()) {
            JsonNode value = field.getValue();
            if (value.isNull()) {
                continue;
            }
            if (value.isBoolean()) {
                values.put(field.getKey(), value.asBoolean());
            } else if (value.isIntegralNumber()) {
                values.put(field.getKey(), value.asLong());
            } else if (value.isNumber()) {
                values.put(field.getKey(), value.decimalValue());
            } else {
                values.put(field.getKey(), value.asText());
            }
        }
        return values;
    }

    private MemberRow requireApproved(UUID memberId) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        if (!"approved".equals(member.status())) {
            throw switch (member.status()) {
                case "pending" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
                case "revoked" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
                default -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
            };
        }
        return member;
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

    private OffsetDateTime now() {
        return OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS);
    }

    private Range range(String from, String to, boolean optionalWindow) {
        if (from == null && to == null) {
            if (!optionalWindow) {
                LocalDate today = LocalDate.now(clock);
                return window(today.minusDays(6), today.plusDays(1));
            }
            return new Range(null, null, null, null, now());
        }
        if (from == null || to == null) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        try {
            return window(LocalDate.parse(from), LocalDate.parse(to));
        } catch (DateTimeParseException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private Range window(LocalDate from, LocalDate to) {
        if (!from.isBefore(to) || ChronoUnit.DAYS.between(from, to) > 366) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return new Range(from, to,
                from.atStartOfDay(AdminRepository.SHANGHAI).toOffsetDateTime(),
                to.atStartOfDay(AdminRepository.SHANGHAI).toOffsetDateTime(),
                now());
    }

    private TimeCursor timeCursor(String cursor, UUID communityId, String list, String filter, boolean time) {
        if (cursor == null) {
            return null;
        }
        if (cursor.isBlank()) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        AdminCursor decoded = AdminCursor.decode(cursor, communityId, list, filter);
        if (!time) {
            try {
                return new TimeCursor(decoded.sort(), null, UUID.fromString(decoded.id()));
            } catch (IllegalArgumentException ex) {
                throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
            }
        }
        try {
            return new TimeCursor(decoded.sort(), OffsetDateTime.ofInstant(Instant.parse(decoded.sort()), AdminRepository.SHANGHAI),
                    UUID.fromString(decoded.id()));
        } catch (RuntimeException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private NameCursor nameCursor(String cursor, UUID communityId, String list, String filter) {
        if (cursor == null) {
            return null;
        }
        if (cursor.isBlank()) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        AdminCursor decoded = AdminCursor.decode(cursor, communityId, list, filter);
        try {
            return new NameCursor(decoded.sort(), UUID.fromString(decoded.id()));
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static void requireKey(String requestKey) {
        if (requestKey == null || requestKey.isBlank() || requestKey.length() > 128) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static int limit(Integer limit) {
        if (limit == null) {
            return 20;
        }
        if (limit < 1 || limit > 100) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return limit;
    }

    private static String search(String query) {
        if (query == null) {
            return null;
        }
        if (query.isBlank() || query.length() > 120 || query.indexOf('\n') >= 0 || query.indexOf('\r') >= 0) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return query;
    }

    private static UUID uuid(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return UUID.fromString(value);
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String oneOf(String value, Set<String> allowed) {
        if (value == null || value.isBlank()) {
            return null;
        }
        if (!allowed.contains(value)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return value;
    }

    private static void requireDict(String type) {
        if (!DICT_TYPES.contains(type)) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String filter(String... parts) {
        String joined = String.join("|", java.util.Arrays.stream(parts).map(part -> part == null ? "" : part).toList());
        if (joined.indexOf('\n') >= 0 || joined.indexOf('\r') >= 0) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return joined;
    }

    private static String sectionHash(List<KnowledgeSection> sections) {
        StringBuilder builder = new StringBuilder();
        for (KnowledgeSection section : sections) {
            builder.append(section.section()).append('\n').append(section.text()).append('\n');
        }
        return builder.toString();
    }

    private static String moderationAuditReason(String label, String note) {
        return note == null || note.isBlank() ? label : note;
    }

    private static String storedReason(String label, String note) {
        if (note == null || note.isBlank()) {
            return label;
        }
        String combined = label + "：" + note;
        return combined.length() <= 240 ? combined : combined.substring(0, 240);
    }

    private byte[] dictHash(String type, String payload, String reason) {
        // Keep the exact digest used by clients that predate audit reasons.
        if (reason == null) return hasher.sha256(payload);
        return hasher.sha256(json.writeValueAsString(List.of(type, payload, reason)));
    }

    private static Map<String, Object> dictSummary(String type, DictRow row) {
        return map("type", type, "code", row.code(), "label", row.label(), "sortOrder", row.sortOrder(),
                "enabled", row.enabled(), "version", row.version());
    }

    private static String dictSort(DictRow row) {
        return String.format("%010d|%s", row.sortOrder(), row.code());
    }

    private static BigDecimal rate(long numerator, long denominator) {
        if (denominator == 0) {
            return null;
        }
        return BigDecimal.valueOf(numerator).divide(BigDecimal.valueOf(denominator), 4, RoundingMode.HALF_UP);
    }

    private static Map<String, Object> map(Object... pairs) {
        Map<String, Object> values = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            if (pairs[i + 1] != null) {
                values.put((String) pairs[i], pairs[i + 1]);
            }
        }
        return values;
    }

    private static String trace() {
        String traceId = MDC.get("traceId");
        return traceId == null || traceId.isBlank() ? "missing-trace" : traceId;
    }

    private static AdminAccount account(AccountRow row) {
        return new AdminAccount(row.accountId(), row.username(), row.role(), row.enabled(), row.version());
    }

    private static MemberView member(AdminRepository.MemberView row, boolean hideBuilding) {
        return new MemberView(row.memberId(), row.nickname(), hideBuilding ? null : row.building(), row.status(),
                row.source(), row.createdAt(), row.version());
    }

    private PostView post(UUID communityId, AdminRepository.PostView row) {
        return new PostView(row.postId(), row.title(), row.body(), row.category(), row.state(), row.displayPriceFen(),
                row.serviceDate(), row.slots(), row.cutoffAt(), photos(row.postId()), row.pinned(), row.createdAt(), row.version(), row.subtype());
    }

    private PostDetail postDetail(AdminPrincipal actor, AdminRepository.PostView row) {
        OfferView offer = admins.offerOfPost(actor.communityId(), row.postId()).orElse(null);
        return new PostDetail(row.postId(), row.title(), row.body(), row.category(), row.state(), row.displayPriceFen(),
                row.serviceDate(), row.slots(), row.cutoffAt(), photos(row.postId()), row.pinned(), row.createdAt(),
                row.version(), offer == null ? null : new OfferResponse(offer.offerId(), offer.title(), offer.unitPriceFen(),
                offer.remainingQty(), offer.serviceDate(), offer.slots(), offer.cutoffAt(), offer.termsVersion(), offer.pickupNote()),
                row.authorLabel(), actor.memberId().equals(row.ownerId()), row.subtype());
    }

    private List<Photo> photos(UUID postId) {
        return admins.photos(postId).stream().map(Photo::new).toList();
    }

    private static CommentView comment(AdminRepository.CommentView row) {
        return new CommentView(row.commentId(), row.postId(), row.body(), authorLabel(row), row.visibility(),
                row.hidden(), row.createdAt(), row.version());
    }

    private static CommentDetail commentDetail(AdminRepository.CommentView row) {
        PrivateAuthor author = "public".equals(row.visibility())
                ? null
                : new PrivateAuthor(row.nickname(), row.building(), row.room());
        return new CommentDetail(row.commentId(), row.postId(), row.body(), authorLabel(row), row.visibility(),
                row.hidden(), row.createdAt(), row.version(), author);
    }

    private static String authorLabel(AdminRepository.CommentView row) {
        if ("anonymous".equals(row.visibility())) {
            return "匿名住户";
        }
        if ("legacy_private".equals(row.visibility())) {
            return "住户";
        }
        return row.nickname();
    }

    private static FeatureFlag flag(FlagRow row) {
        String impact = switch (row.code()) {
            case "booking" -> "关闭后不能新建草稿或首次确认，已有订单仍可查询和履约。";
            case "assistant" -> "关闭后不能发起新的客服提问。";
            case "comments" -> "关闭后不能新发留言，已有留言仍可查看和处置。";
            default -> "该功能目前关闭";
        };
        return new FeatureFlag(row.code(), row.enabled(), impact, row.version());
    }

    private static DictionaryItem dict(DictRow row) {
        return new DictionaryItem(row.id(), row.code(), row.label(), row.sortOrder(), row.enabled(), row.version());
    }

    private static OrderResponse order(OrderRow order) {
        return new OrderResponse(order.draftId(), order.offerId(), order.title(), order.unitPriceFen(), order.serviceDate(),
                order.slot(), order.qty(), order.totalFen(), order.cutoffAt(), order.termsVersion(), order.source(),
                order.pickupNote(), order.id(), order.status(), order.createdAt(), order.version());
    }

    private static OrderDetailResponse detail(OrderRow order, List<OrderHistoryItem> history) {
        return new OrderDetailResponse(order.draftId(), order.offerId(), order.title(), order.unitPriceFen(),
                order.serviceDate(), order.slot(), order.qty(), order.totalFen(), order.cutoffAt(), order.termsVersion(),
                order.source(), order.pickupNote(), order.id(), order.status(), order.createdAt(), order.version(), history);
    }

    private record Range(LocalDate from, LocalDate to, OffsetDateTime start, OffsetDateTime end, OffsetDateTime asOf) {
    }

    private record TimeCursor(String sort, OffsetDateTime at, UUID id) {
    }

    private record NameCursor(String sort, UUID id) {
    }
}
