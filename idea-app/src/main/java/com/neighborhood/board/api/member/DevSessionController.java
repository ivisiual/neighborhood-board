package com.neighborhood.board.api.member;

import com.neighborhood.board.api.DevSessionInput;
import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.community.DevSessionService;
import com.neighborhood.board.community.PhoneDemo;
import com.neighborhood.board.security.ApiException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
@Profile({"dev", "test"})
@ConditionalOnProperty(prefix = "app.dev-session", name = "enabled", havingValue = "true")
public class DevSessionController {

    private final DevSessionService sessions;

    public DevSessionController(DevSessionService sessions) {
        this.sessions = sessions;
    }

    @PostMapping(value = "/api/v1/dev/sessions", consumes = MediaType.APPLICATION_JSON_VALUE, produces = MediaType.APPLICATION_JSON_VALUE)
    public SessionResponse create(@Valid @RequestBody DevSessionInput input, HttpServletRequest request) {
        if (!PhoneDemo.direct(request)) throw ApiException.forbidden("FORBIDDEN", "仅允许本机直连。");
        return sessions.issue(input.persona());
    }
}
