package com.neighborhood.board.api;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

public record OrderDetailResponse(
        UUID draftId,
        UUID offerId,
        String title,
        int unitPriceFen,
        LocalDate serviceDate,
        String slot,
        int qty,
        long totalFen,
        OffsetDateTime cutoffAt,
        long termsVersion,
        String source,
        String pickupNote,
        UUID orderId,
        String status,
        OffsetDateTime createdAt,
        long version,
        List<OrderHistoryItem> history) {
}
