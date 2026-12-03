package com.neighborhood.board.api;

import java.time.OffsetDateTime;

public record OrderHistoryItem(String status, OffsetDateTime at, String actorKind) {
}
