package com.neighborhood.board.api.member;

import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.community.PhoneAuthService;
import com.neighborhood.board.community.PhoneDemo;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

import java.util.Set;

@RestController
public class PhoneAuthController {
    private final PhoneAuthService auth;
    private final PhoneDemo demo;

    public PhoneAuthController(PhoneAuthService auth, PhoneDemo demo) {
        this.auth = auth;
        this.demo = demo;
    }

    @Operation(operationId = "loginByPhone")
    @PostMapping(value = "/api/v1/auth/phone", consumes = MediaType.APPLICATION_JSON_VALUE)
    public SessionResponse login(@RequestBody JsonNode body, HttpServletRequest request) {
        fields(body, Set.of("phone", "password", "communityCode"));
        return auth.login(body.get("phone").asText(), body.get("password").asText(),
                body.get("communityCode").asText(), request.getRemoteAddr(), demo.allowed(request));
    }

    @Operation(operationId = "logoutMember")
    @PostMapping("/api/v1/auth/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logout(@AuthenticationPrincipal MemberPrincipal user) {
        if (user == null) throw ApiException.unauthorized();
        auth.logout(user);
    }

    @Operation(operationId = "changePhonePassword")
    @PostMapping(value = "/api/v1/auth/password", consumes = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void change(@AuthenticationPrincipal MemberPrincipal user, @RequestBody JsonNode body) {
        if (user == null) throw ApiException.unauthorized();
        fields(body, Set.of("currentPassword","newPassword"));
        auth.change(user, body.get("currentPassword").asText(), body.get("newPassword").asText());
    }

    private static void fields(JsonNode body, Set<String> names) {
        if (!body.isObject() || !body.propertyNames().equals(names)
                || names.stream().anyMatch(name -> !body.get(name).isString())) throw ApiException.validation();
    }
}
