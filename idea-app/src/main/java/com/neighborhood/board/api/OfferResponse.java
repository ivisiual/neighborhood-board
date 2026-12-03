package com.neighborhood.board.api;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

public record OfferResponse(
        UUID offerId,
        String title,
        int unitPriceFen,
        int remainingQty,
        LocalDate serviceDate,
        List<String> slots,
        OffsetDateTime cutoffAt,
        long termsVersion,
        String pickupNote) {
}
