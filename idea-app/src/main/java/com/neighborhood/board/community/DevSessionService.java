package com.neighborhood.board.community;

import com.neighborhood.board.api.DevSessionInput.Persona;
import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.security.ApiException;
import org.springframework.stereotype.Service;

import java.util.EnumMap;
import java.util.Map;
import java.util.UUID;

@Service
public class DevSessionService {

    static final UUID APPROVED = UUID.fromString("00000000-0000-4000-8000-000000000101");
    static final UUID SELLER = UUID.fromString("00000000-0000-4000-8000-000000000102");
    static final UUID PENDING = UUID.fromString("00000000-0000-4000-8000-000000000103");
    static final UUID REVOKED = UUID.fromString("00000000-0000-4000-8000-000000000104");
    static final UUID OTHER = UUID.fromString("00000000-0000-4000-8000-000000000105");

    private static final Map<Persona, UUID> PERSONAS = new EnumMap<>(Persona.class);

    static {
        PERSONAS.put(Persona.approved, APPROVED);
        PERSONAS.put(Persona.seller, SELLER);
        PERSONAS.put(Persona.pending, PENDING);
        PERSONAS.put(Persona.revoked, REVOKED);
        PERSONAS.put(Persona.other, OTHER);
    }

    private final MemberRepository members;
    private final MemberSessionIssuer sessions;

    public DevSessionService(MemberRepository members, MemberSessionIssuer sessions) {
        this.members = members;
        this.sessions = sessions;
    }

    public SessionResponse issue(Persona persona) {
        UUID memberId = PERSONAS.get(persona);
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        return sessions.issue(member.communityId(), member.identityId(), member.memberId());
    }
}
