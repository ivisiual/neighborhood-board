package com.neighborhood.board.api.member;

import com.neighborhood.board.admin.AdminModels.ClientEvents;
import com.neighborhood.board.admin.AdminModels.Receipt;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.validation.Valid;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class ClientEventController {

    private final AdminService admins;

    public ClientEventController(AdminService admins) {
        this.admins = admins;
    }

    @Operation(operationId = "collectClientEvents")
    @PostMapping(value = "/api/v1/events/batch", produces = MediaType.APPLICATION_JSON_VALUE)
    public Receipt collect(@Valid @RequestBody ClientEvents body, @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return admins.collect(principal.memberId(), body);
    }
}
