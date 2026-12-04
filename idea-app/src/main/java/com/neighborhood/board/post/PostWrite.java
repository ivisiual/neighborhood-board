package com.neighborhood.board.post;

import com.fasterxml.jackson.annotation.JsonInclude;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

public record PostWrite(@NotNull @Pattern(regexp = "idle|meal|sams") String category,
                        @NotBlank @Size(max = 100) String title,
                        @NotBlank @Size(max = 1200) String body,
                        @Min(0) Integer displayPriceFen, LocalDate serviceDate,
                        @Size(min = 1, max = 2) List<@NotNull @Pattern(regexp = "lunch|dinner") String> slots,
                        OffsetDateTime cutoffAt, @Size(max = 9) List<@NotNull UUID> photoIds,
                        @Valid OfferTerms offer, Boolean reminderEnabled,
                        @JsonInclude(JsonInclude.Include.NON_NULL) String subtype) {
    public record OfferTerms(@NotNull Boolean enabled, @NotNull LocalDate serviceDate,
                             @NotNull @Size(min = 1, max = 2) List<@NotNull @Pattern(regexp = "lunch|dinner") String> slots,
                             @NotNull OffsetDateTime cutoffAt, @NotNull @Min(0) Integer unitPriceFen,
                             @NotNull @Min(0) Integer remainingQty, @Size(min = 1, max = 240) String pickupNote,
                             @JsonInclude(JsonInclude.Include.NON_NULL)
                             @Pattern(regexp = "[A-Z][A-Z0-9_]{0,63}") String pickupCode) {}

    public record Version(@NotNull @Min(1) Long version) {}
}
