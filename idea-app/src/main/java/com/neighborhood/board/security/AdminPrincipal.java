package com.neighborhood.board.security;

import java.util.UUID;

public record AdminPrincipal(UUID accountId, UUID communityId, UUID memberId, String role, long authVersion) {
}
