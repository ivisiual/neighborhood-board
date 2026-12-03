package com.neighborhood.board.api;

import java.util.UUID;

public record CreateDraftRequest(UUID offerId, String slot, Integer qty) {
}
