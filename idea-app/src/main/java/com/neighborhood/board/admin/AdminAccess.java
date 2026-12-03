package com.neighborhood.board.admin;

import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.AdminPrincipal;

import java.util.List;
import java.util.Map;

public final class AdminAccess {

    public static final List<String> VIEWER = List.of("metrics.read", "events.read");
    public static final List<String> OPS = List.of(
            "metrics.read", "events.read",
            "orders.read", "orders.complete",
            "members.read", "members.review",
            "posts.read", "posts.moderate",
            "comments.read", "comments.moderate",
            "knowledge.read", "knowledge.write",
            "forms.read");
    public static final List<String> SUPER = List.of(
            "metrics.read", "events.read",
            "orders.read", "orders.complete",
            "members.read", "members.review",
            "posts.read", "posts.moderate",
            "comments.read", "comments.moderate",
            "knowledge.read", "knowledge.write",
            "forms.read",
            "accounts.read", "accounts.write",
            "roles.read",
            "flags.read", "flags.write",
            "dictionaries.read", "dictionaries.write",
            "audit.read");

    private static final Map<String, List<String>> BY_ROLE = Map.of(
            "viewer", VIEWER,
            "ops", OPS,
            "super", SUPER);
    private static final Map<String, String> LABELS = Map.of(
            "super", "超级管理员",
            "ops", "运营员",
            "viewer", "观察员");

    private AdminAccess() {
    }

    public static List<String> permissions(String role) {
        List<String> permissions = BY_ROLE.get(role);
        if (permissions == null) {
            throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
        return permissions;
    }

    public static String label(String role) {
        return LABELS.getOrDefault(role, role);
    }

    public static AdminPrincipal require(AdminPrincipal principal, String permission) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        if (!permissions(principal.role()).contains(permission)) {
            throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
        return principal;
    }
}
