package com.neighborhood.board.api.member;

import com.neighborhood.board.api.MeResponse;
import com.neighborhood.board.community.MeService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class MeController {

    private final MeService me;

    public MeController(MeService me) {
        this.me = me;
    }

    @GetMapping(value = "/api/v1/me", produces = MediaType.APPLICATION_JSON_VALUE)
    public MeResponse me(@AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return me.current(principal.memberId());
    }
}
