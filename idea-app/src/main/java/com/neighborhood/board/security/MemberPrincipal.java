package com.neighborhood.board.security;

import java.util.UUID;

public record MemberPrincipal(UUID memberId, UUID communityId, UUID identityId, String nickname, String status,
                              UUID sessionId, String authMethod) {
}
