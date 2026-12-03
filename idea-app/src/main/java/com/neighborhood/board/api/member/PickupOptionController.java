package com.neighborhood.board.api.member;

import com.neighborhood.board.admin.AdminModels.DictionaryItem;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class PickupOptionController {

    private final AdminService admins;

    public PickupOptionController(AdminService admins) {
        this.admins = admins;
    }

    @Operation(operationId = "listResidentPickupOptions")
    @GetMapping(value = "/api/v1/form-options/pickup", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<DictionaryItem> pickup(@RequestParam(required = false) String cursor,
                                           @RequestParam(required = false) Integer limit,
                                           @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return admins.residentPickup(principal.memberId(), cursor, limit);
    }
}
