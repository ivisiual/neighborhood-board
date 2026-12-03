package com.neighborhood.board.api;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;

public record EditTermsRequest(
        Long termsVersion,
        Boolean enabled,
        LocalDate serviceDate,
        List<String> slots,
        OffsetDateTime cutoffAt,
        Integer unitPriceFen,
        String pickupNote) {
}
