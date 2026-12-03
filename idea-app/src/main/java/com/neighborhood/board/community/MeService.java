package com.neighborhood.board.community;

import com.neighborhood.board.api.MeResponse;
import com.neighborhood.board.security.ApiException;
import org.springframework.stereotype.Service;

import java.util.UUID;

@Service
public class MeService {

    private final MemberRepository members;

    public MeService(MemberRepository members) {
        this.members = members;
    }

    public MeResponse current(UUID memberId) {
        MemberRow member = members.findById(memberId).orElseThrow(ApiException::notFound);
        return new MeResponse(
                member.memberId(),
                member.communityId(),
                member.status(),
                member.nickname(),
                Memberships.allowedActions(member.status()));
    }
}
