package com.neighborhood.board.api.admin;

import com.neighborhood.board.admin.AdminModels.AdminLogin;
import com.neighborhood.board.admin.AdminModels.AdminMe;
import com.neighborhood.board.admin.AdminModels.CsrfToken;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.security.AdminPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class AdminSessionController {

    private final AdminService admins;

    public AdminSessionController(AdminService admins) {
        this.admins = admins;
    }

    @Operation(operationId = "getAdminCsrf")
    @GetMapping(value = "/api/v1/admin/csrf", produces = MediaType.APPLICATION_JSON_VALUE)
    public CsrfToken csrf(HttpServletRequest request, HttpServletResponse response) {
        return admins.csrf(request, response);
    }

    @Operation(operationId = "loginAdmin")
    @PostMapping(value = "/api/v1/admin/session", produces = MediaType.APPLICATION_JSON_VALUE)
    public AdminMe login(@Valid @RequestBody AdminLogin body, HttpServletRequest request, HttpServletResponse response) {
        return admins.login(body, request, response);
    }

    @Operation(operationId = "getAdminSession")
    @GetMapping(value = "/api/v1/admin/session", produces = MediaType.APPLICATION_JSON_VALUE)
    public AdminMe session(@AuthenticationPrincipal AdminPrincipal principal) {
        return admins.me(AdminHttp.actor(principal));
    }

    @Operation(operationId = "logoutAdmin")
    @DeleteMapping("/api/v1/admin/session")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logout(@AuthenticationPrincipal AdminPrincipal principal, HttpServletRequest request,
                       HttpServletResponse response) {
        admins.logout(AdminHttp.actor(principal), request, response);
    }
}
