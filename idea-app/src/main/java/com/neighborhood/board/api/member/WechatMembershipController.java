package com.neighborhood.board.api.member;

import com.neighborhood.board.api.MeResponse;
import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.community.WechatMembershipService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

import java.util.Set;

@RestController
public class WechatMembershipController {
    private static final Set<String> LOGIN_FIELDS = Set.of("code", "communityCode");
    private static final Set<String> APPLICATION_FIELDS = Set.of("nickname", "building", "source");
    private final WechatMembershipService memberships;

    public WechatMembershipController(WechatMembershipService memberships) {
        this.memberships = memberships;
    }

    @Operation(operationId = "exchangeWechatCode")
    @PostMapping(value = "/api/v1/auth/wechat", consumes = MediaType.APPLICATION_JSON_VALUE, produces = MediaType.APPLICATION_JSON_VALUE)
    public SessionResponse login(@RequestBody JsonNode body) {
        fields(body, LOGIN_FIELDS);
        return memberships.login(text(body, "code", 256), text(body, "communityCode", 48));
    }

    @Operation(operationId = "applyForMembership")
    @PostMapping(value = "/api/v1/membership/applications", consumes = MediaType.APPLICATION_JSON_VALUE, produces = MediaType.APPLICATION_JSON_VALUE)
    public MeResponse apply(@RequestBody JsonNode body, @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) throw ApiException.unauthorized();
        fields(body, APPLICATION_FIELDS);
        String source = text(body, "source", 6);
        if (!source.equals("direct") && !source.equals("invite")) throw ApiException.validation();
        String building = body.has("building") ? text(body, "building", 40).strip() : null;
        return memberships.apply(principal, text(body, "nickname", 64).strip(), building, source);
    }

    private static void fields(JsonNode body, Set<String> allowed) {
        if (!body.isObject() || !allowed.containsAll(body.propertyNames())) throw ApiException.validation();
    }

    private static String text(JsonNode body, String field, int limit) {
        JsonNode value = body.path(field);
        if (!value.isString()) throw ApiException.validation();
        String text = value.asString();
        if (text.isBlank() || text.indexOf(0) >= 0 || text.codePointCount(0, text.length()) > limit) throw ApiException.validation();
        return text;
    }
}
