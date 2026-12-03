package com.neighborhood.board.api.admin;

import com.neighborhood.board.security.AdminPrincipal;
import com.neighborhood.board.security.ApiException;

final class AdminHttp {

    private AdminHttp() {
    }

    static AdminPrincipal actor(AdminPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return principal;
    }
}
