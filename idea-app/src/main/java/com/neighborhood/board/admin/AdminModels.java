package com.neighborhood.board.admin;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.neighborhood.board.api.OfferResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.UUID;

public final class AdminModels {

    private AdminModels() {
    }

    public record ItemPage<T>(List<T> items, String nextCursor) {
    }

    public record CsrfToken(String token) {
    }

    public record AdminLogin(@NotBlank @Size(max = 80) String username, @NotBlank @Size(max = 256) String password) {
    }

    public record AdminMe(UUID accountId, UUID communityId, String role, List<String> permissions) {
    }

    public record AdminAccount(UUID accountId, String username, String role, boolean enabled, long version) {
    }

    public record AccountPatch(String role, Boolean enabled, @NotBlank @Size(max = 240) String reason,
                               @NotNull @Min(1) Long version) {
    }

    public record PresetRole(String role, String label, List<String> permissions) {
    }

    public record VersionRequest(@NotNull @Min(1) Long version) {
    }

    public record MemberView(UUID memberId, String nickname, String building, String status, String source,
                             OffsetDateTime createdAt, long version) {
    }

    public record MemberReview(@NotBlank String decision, @Size(max = 240) String reason, @NotNull @Min(1) Long version) {
    }

    public record Photo(UUID photoId) {
    }

    public record PostView(UUID postId, String title, String body, String category, String state,
                           Integer displayPriceFen, LocalDate serviceDate, List<String> slots, OffsetDateTime cutoffAt,
                           List<Photo> photos, boolean pinned, OffsetDateTime createdAt, long version, String subtype) {
        public PostView(UUID postId, String title, String body, String category, String state,
                        Integer displayPriceFen, LocalDate serviceDate, List<String> slots, OffsetDateTime cutoffAt,
                        List<Photo> photos, boolean pinned, OffsetDateTime createdAt, long version) {
            this(postId, title, body, category, state, displayPriceFen, serviceDate, slots, cutoffAt,
                    photos, pinned, createdAt, version, null);
        }
    }

    public record PostDetail(UUID postId, String title, String body, String category, String state,
                             Integer displayPriceFen, LocalDate serviceDate, List<String> slots, OffsetDateTime cutoffAt,
                             List<Photo> photos, boolean pinned, OffsetDateTime createdAt, long version,
                             @JsonInclude(JsonInclude.Include.NON_NULL) OfferResponse offer, String authorLabel, boolean mine,
                             String subtype) {
        public PostDetail(UUID postId, String title, String body, String category, String state,
                          Integer displayPriceFen, LocalDate serviceDate, List<String> slots, OffsetDateTime cutoffAt,
                          List<Photo> photos, boolean pinned, OffsetDateTime createdAt, long version,
                          OfferResponse offer, String authorLabel, boolean mine) {
            this(postId, title, body, category, state, displayPriceFen, serviceDate, slots, cutoffAt,
                    photos, pinned, createdAt, version, offer, authorLabel, mine, null);
        }
    }

    public record PinRequest(@NotNull Boolean pinned, @NotNull @Min(1) Long version) {
    }

    public record ModerateRequest(@NotBlank @Size(max = 64) String reasonCode, @Size(max = 240) String reasonNote,
                                  @NotNull @Min(1) Long version) {
    }

    public record CommentView(UUID commentId, UUID postId, String body, String authorLabel, String visibility,
                              boolean hidden, OffsetDateTime createdAt, long version) {
    }

    public record PrivateAuthor(String nickname, String building, String room) {
    }

    public record CommentDetail(UUID commentId, UUID postId, String body, String authorLabel, String visibility,
                                boolean hidden, OffsetDateTime createdAt, long version,
                                @JsonInclude(JsonInclude.Include.NON_NULL) PrivateAuthor privateAuthor) {
    }

    public record FeatureFlag(String code, boolean enabled, String impact, long version) {
    }

    public record FlagEdit(@NotNull Boolean enabled, @NotBlank @Size(max = 240) String reason,
                           @NotNull @Min(1) Long version) {
    }

    public record DictionaryItem(UUID id, String code, String label, int sortOrder, boolean enabled, long version) {
    }

    public record DictCreate(@NotBlank @Size(max = 64) @Pattern(regexp = "^[A-Z][A-Z0-9_]{0,63}$") String code,
                             @NotBlank @Size(max = 80) String label, @NotNull @Min(0) Integer sortOrder,
                             @NotNull Boolean enabled,
                             @Size(max = 240) @Pattern(regexp = "(?Us).*\\S.*") String reason) {
    }

    public record DictEdit(@NotBlank @Size(max = 80) String label, @NotNull @Min(0) Integer sortOrder,
                           @NotNull Boolean enabled, @NotNull @Min(1) Long version,
                           @Size(max = 240) @Pattern(regexp = "(?Us).*\\S.*") String reason) {
    }

    public record KnowledgeSection(@NotBlank @Size(max = 160) String section, @NotBlank @Size(max = 6000) String text) {
    }

    public record ParsedDocument(String title, List<KnowledgeSection> sections, List<KnowledgeSection> chunks,
                                 boolean vectorEnabled) {
    }

    public record KnowledgePreview(String title, List<KnowledgeSection> sections, List<KnowledgeSection> chunks,
                                   String duplicateTitle, boolean vectorEnabled) {
    }

    public record DraftQuery(@NotBlank @Size(max = 160) String title,
                             @NotNull @Size(min = 1, max = 100) List<@NotNull @Valid KnowledgeSection> sections,
                             @NotBlank @Size(max = 300) String query) {
    }

    public record DraftHit(String section, String quote, double score, double lexical, Double vector) {
    }

    public record DraftRetrieval(boolean vectorEnabled, List<DraftHit> hits) {
    }

    public record KnowledgeWrite(@NotBlank @Size(max = 160) String title,
                                 @NotNull @Size(min = 1, max = 100) List<@NotNull @Valid KnowledgeSection> sections) {
    }

    public record KnowledgeEdit(@NotBlank @Size(max = 160) String title,
                                @NotNull @Size(min = 1, max = 100) List<@NotNull @Valid KnowledgeSection> sections,
                                @NotNull @Min(1) Long version) {
    }

    public record Knowledge(UUID docId, long version, String title, List<KnowledgeSection> sections, String status,
                            Long publishedVersion, String indexStatus, OffsetDateTime updatedAt) {
    }

    /** All amounts are order snapshots in fen, not payment or bank records. */
    public record OrderTotals(long orders, long qty, long fen) {
        static final OrderTotals ZERO = new OrderTotals(0, 0, 0);

        OrderTotals plus(OrderTotals other) {
            return new OrderTotals(Math.addExact(orders, other.orders), Math.addExact(qty, other.qty),
                    Math.addExact(fen, other.fen));
        }
    }

    public record LedgerDay(LocalDate day, OrderTotals submitted, OrderTotals cancelled, OrderTotals completed,
                            OrderTotals pending) {
        static LedgerDay from(LocalDate day, Map<String, OrderTotals> byStatus) {
            var cancelled = byStatus.getOrDefault("CANCELLED", OrderTotals.ZERO);
            var completed = byStatus.getOrDefault("COMPLETED", OrderTotals.ZERO);
            var pending = byStatus.getOrDefault("SUBMITTED", OrderTotals.ZERO);
            return new LedgerDay(day, cancelled.plus(completed).plus(pending), cancelled, completed, pending);
        }
    }

    public record OrderLedger(LocalDate from, LocalDate to, String timezone, OffsetDateTime asOf, List<LedgerDay> daily) {}

    public record MetricDay(LocalDate day, int submittedOrders, int submittedQty) {
    }

    public record MetricSource(String source, int submittedOrders, BigDecimal share) {
    }

    public record Metrics(LocalDate from, LocalDate to, String timezone, OffsetDateTime asOf, int submittedOrders,
                          int submittedQty, int createdDrafts, int convertedDrafts, BigDecimal draftConversion,
                          int pendingMembers, List<MetricDay> daily, List<MetricSource> sources) {
    }

    public record EventDay(LocalDate day, int activeMembers, int ruleAnswers, int citedRuleAnswers,
                           BigDecimal citationRate) {
    }

    public record EventCount(String name, int count) {
    }

    public record EventMetrics(LocalDate from, LocalDate to, String timezone, OffsetDateTime asOf, List<EventDay> daily,
                               List<EventCount> counts) {
    }

    public record Audit(UUID auditId, UUID actorId, String action, String objectType, String objectId,
                        Map<String, Object> beforeSummary, Map<String, Object> afterSummary, String reason,
                        String traceId, OffsetDateTime occurredAt) {
    }

    public record ClientEvent(@NotNull UUID eventId, @NotBlank String name, @NotNull Integer schemaVersion,
                              @NotNull OffsetDateTime occurredAt, UUID postId) {
    }

    public record ClientEvents(@NotNull @Size(min = 1, max = 50) List<@Valid ClientEvent> events) {
    }

    public record Receipt(int accepted, int duplicates) {
    }
}
