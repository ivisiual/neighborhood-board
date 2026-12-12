package com.neighborhood.board.community;

import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.stereotype.Service;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

@Service
public class MemberSessionIssuer {
    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    private final SessionRepository sessions;
    private final TokenHasher hasher;
    private final Clock clock;

    public MemberSessionIssuer(SessionRepository sessions, TokenHasher hasher, Clock clock) {
        this.sessions = sessions;
        this.hasher = hasher;
        this.clock = clock;
    }

    public SessionResponse issue(UUID communityId, UUID identityId, UUID memberId) {
        return issue(communityId, identityId, memberId, "standard");
    }

    SessionResponse issue(UUID communityId, UUID identityId, UUID memberId, String method) {
        String token = hasher.newToken();
        OffsetDateTime issuedAt = OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS);
        OffsetDateTime expiresAt = issuedAt.plusHours(12);
        sessions.insert(communityId, identityId, memberId, hasher.hash(token), issuedAt, expiresAt, method);
        return new SessionResponse(token, "Bearer", expiresAt.atZoneSameInstant(SHANGHAI).toOffsetDateTime());
    }
}
