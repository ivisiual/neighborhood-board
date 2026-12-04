package com.neighborhood.board.community;

import com.neighborhood.board.api.MeResponse;
import com.neighborhood.board.feature.FeatureGate;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.stereotype.Service;

import java.util.Set;
import java.util.UUID;

@Service
public class MeService {

    private final MemberRepository members;

    private final FeatureGate features;

    public MeService(MemberRepository members, FeatureGate features) {
        this.features = features;
        this.members = members;
    }

    public MeResponse current(MemberPrincipal principal) {
        if (principal.memberId() == null) {
            return new MeResponse(null, principal.communityId(), "new", null, Memberships.allowedActions("new", Set.of()));
        }
        return current(principal.memberId());
    }

    public MeResponse current(UUID memberId) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        return new MeResponse(
                member.memberId(),
                member.communityId(),
                member.status(),
                member.nickname(),
                Memberships.allowedActions(member.status(),
                        "approved".equals(member.status()) ? features.enabledCodes(member.communityId()) : Set.of()));
    }
}
