package com.neighborhood.board.community;

import java.util.UUID;

public record MemberRow(UUID memberId, UUID communityId, UUID identityId, String nickname, String status) {
}
