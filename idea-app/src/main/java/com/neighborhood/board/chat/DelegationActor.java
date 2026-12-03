package com.neighborhood.board.chat;

import java.util.UUID;

/** Actor bound by a verified tool delegation. Controllers read this as the authentication principal. */
public record DelegationActor(UUID memberId, UUID communityId, UUID conversationId) {
}
