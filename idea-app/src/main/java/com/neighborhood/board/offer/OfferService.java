package com.neighborhood.board.offer;

import com.neighborhood.board.api.EditTermsRequest;
import com.neighborhood.board.api.OfferPageResponse;
import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import com.neighborhood.board.offer.OfferRepository.OfferHead;
import com.neighborhood.board.security.ApiException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Clock;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.HashSet;
import java.util.List;
import java.util.UUID;

@Service
public class OfferService {

    private final MemberRepository members;
    private final OfferRepository offers;
    private final Clock clock;
    private final TransactionTemplate transactions;

    public OfferService(MemberRepository members, OfferRepository offers, Clock clock,
                        PlatformTransactionManager transactions) {
        this.members = members;
        this.offers = offers;
        this.clock = clock;
        this.transactions = new TransactionTemplate(transactions);
    }

    public OfferResponse get(UUID memberId, UUID offerId) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        requireApproved(member.status());
        return offers.find(member.communityId(), offerId).orElseThrow(ApiException::notFound);
    }

    public OfferResponse edit(UUID memberId, UUID offerId, EditTermsRequest request) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        requireApproved(member.status());
        EditTermsRequest body = validated(request);
        String slots = slotsSql(body.slots());
        if (body.cutoffAt().atZoneSameInstant(OfferRepository.SHANGHAI).toLocalDate().isAfter(body.serviceDate())) {
            throw ApiException.validation();
        }
        try {
            return transactions.execute(status -> applyTerms(member, offerId, body, slots));
        } catch (DataIntegrityViolationException ex) {
            throw ApiException.validation();
        }
    }

    private OfferResponse applyTerms(MemberRow member, UUID offerId, EditTermsRequest body, String slots) {
        OfferHead head = offers.lock(member.communityId(), offerId).orElseThrow(ApiException::notFound);
        if (!head.sellerId().equals(member.memberId())) {
            throw ApiException.notFound();
        }
        if (head.termsVersion() != body.termsVersion()) {
            throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
        }
        boolean updated = offers.updateTerms(
                member.communityId(), offerId, member.memberId(), body.termsVersion(), body.enabled(),
                body.serviceDate(), slots, body.cutoffAt(), body.unitPriceFen(), body.pickupNote());
        if (!updated) {
            throw ApiException.conflict("VERSION_CONFLICT", "版本已经变化");
        }
        return offers.find(member.communityId(), offerId).orElseThrow(ApiException::notFound);
    }

    private static EditTermsRequest validated(EditTermsRequest request) {
        if (request == null || request.termsVersion() == null || request.termsVersion() < 1
                || request.enabled() == null || request.serviceDate() == null || request.cutoffAt() == null
                || request.unitPriceFen() == null || request.unitPriceFen() < 0
                || request.pickupNote() == null || request.pickupNote().isBlank()
                || request.pickupNote().trim().length() > 240) {
            throw ApiException.validation();
        }
        return request;
    }

    private static String slotsSql(List<String> slots) {
        if (slots == null || slots.isEmpty() || slots.size() > 2 || new HashSet<>(slots).size() != slots.size()) {
            throw ApiException.validation();
        }
        for (String slot : slots) {
            if (!"lunch".equals(slot) && !"dinner".equals(slot)) {
                throw ApiException.validation();
            }
        }
        return "ARRAY[" + String.join(",", slots.stream().map(slot -> "'" + slot + "'").toList()) + "]";
    }

    public OfferPageResponse list(UUID memberId, String serviceDate, String slot, String query, String cursor, Integer limit) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        requireApproved(member.status());
        LocalDate day = parseDate(serviceDate);
        String mealSlot = parseSlot(slot);
        String text = parseQuery(query);
        int pageSize = parseLimit(limit);
        if (cursor != null && cursor.isBlank()) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        OfferCursor position = cursor == null
                ? null
                : OfferCursor.decode(cursor, member.communityId(), serviceDate, mealSlot, text);
        List<OfferResponse> rows = offers.listAvailable(
                member.communityId(),
                OffsetDateTime.now(clock),
                day,
                mealSlot,
                text == null ? null : like(text),
                position,
                pageSize + 1);
        String next = null;
        if (rows.size() > pageSize) {
            OfferResponse last = rows.get(pageSize - 1);
            next = OfferCursor.encode(last.serviceDate(), last.cutoffAt(), last.offerId(),
                    member.communityId(), serviceDate, mealSlot, text);
            rows = rows.subList(0, pageSize);
        }
        return new OfferPageResponse(List.copyOf(rows), next);
    }

    private static void requireApproved(String status) {
        switch (status) {
            case "approved" -> {
            }
            case "pending" -> throw ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> throw ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
    }

    private static LocalDate parseDate(String serviceDate) {
        if (serviceDate == null || serviceDate.isBlank()) {
            return null;
        }
        try {
            return LocalDate.parse(serviceDate);
        } catch (DateTimeParseException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String parseSlot(String slot) {
        if (slot == null || slot.isBlank()) {
            return null;
        }
        if (!slot.equals("lunch") && !slot.equals("dinner")) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return slot;
    }

    private static String parseQuery(String query) {
        if (query == null) {
            return null;
        }
        if (query.isBlank() || query.length() > 120) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return query;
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

    private static String like(String query) {
        String escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_");
        return "%" + escaped + "%";
    }
}
