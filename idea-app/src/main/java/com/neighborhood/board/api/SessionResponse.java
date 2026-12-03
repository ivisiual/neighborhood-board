package com.neighborhood.board.api;

import java.time.OffsetDateTime;

public record SessionResponse(String accessToken, String tokenType, OffsetDateTime expiresAt) {
}
