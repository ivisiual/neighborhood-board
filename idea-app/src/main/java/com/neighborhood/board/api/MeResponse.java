package com.neighborhood.board.api;

import java.util.List;
import java.util.UUID;

public record MeResponse(
        UUID memberId,
        UUID communityId,
        String status,
        String nickname,
        List<String> allowedActions) {
}
