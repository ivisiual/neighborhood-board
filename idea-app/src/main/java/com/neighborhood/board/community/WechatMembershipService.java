package com.neighborhood.board.community;

import com.neighborhood.board.api.MeResponse;
import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import com.neighborhood.board.wechat.WechatCodeExchange;
import org.slf4j.MDC;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.Set;
import java.util.UUID;

@Service
public class WechatMembershipService {
    private final WechatCodeExchange wechat;
    private final WechatMembershipRepository memberships;
    private final MemberSessionIssuer sessions;
    private final OrderRepository events;
    private final TokenHasher hasher;
    private final Clock clock;
    private final TransactionTemplate transactions;

    public WechatMembershipService(WechatCodeExchange wechat, WechatMembershipRepository memberships,
                                   MemberSessionIssuer sessions, OrderRepository events, TokenHasher hasher,
                                   Clock clock, TransactionTemplate transactions) {
        this.wechat = wechat;
        this.memberships = memberships;
        this.sessions = sessions;
        this.events = events;
        this.hasher = hasher;
        this.clock = clock;
        this.transactions = transactions;
    }

    public SessionResponse login(String code, String communityCode) {
        UUID community = memberships.community(communityCode);
        var subject = wechat.exchange(code);
        return transactions.execute(status -> {
            UUID identity = memberships.identityForLogin(subject.appId(), subject.openidHmac());
            UUID member = memberships.membership(community, identity).map(MemberRow::memberId).orElse(null);
            return sessions.issue(community, identity, member);
        });
    }

    @Transactional
    public MeResponse apply(MemberPrincipal principal, String nickname, String building, String source) {
        UUID community = principal.communityId();
        UUID identity = principal.identityId();
        memberships.lockIdentity(identity);
        var existing = memberships.membership(community, identity);
        UUID id;
        OffsetDateTime at = OffsetDateTime.now(clock);
        if (existing.isEmpty()) {
            id = memberships.firstApplication(community, identity, nickname, building, source, at);
        } else {
            var member = existing.get();
            switch (member.status()) {
                case "revoked" -> throw ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
                case "rejected" -> memberships.reapply(member, nickname, building, source);
                default -> throw ApiException.conflict("MEMBERSHIP_CONFLICT", "当前状态不可重复申请，请刷新审核结果。");
            }
            id = member.memberId();
        }
        events.insertEvent(community, source + "_application", at, hasher.actorKey(community, id), MDC.get("traceId"),
                UUID.randomUUID(), "miniapp");
        return new MeResponse(id, community, "pending", nickname, Memberships.allowedActions("pending", Set.of()));
    }
}
