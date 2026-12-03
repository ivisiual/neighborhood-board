package com.neighborhood.board.admin;

import com.neighborhood.board.security.AdminPrincipal;
import com.neighborhood.board.security.ErrorWriter;
import com.neighborhood.board.security.TokenHasher;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.List;

/** 管理接口使用 HttpOnly Cookie。写请求另外核对由该 Cookie 派生的 CSRF。 */
public class AdminAuthFilter extends OncePerRequestFilter {

    private final AdminRepository admins;
    private final TokenHasher hasher;
    private final Clock clock;

    public AdminAuthFilter(AdminRepository admins, TokenHasher hasher, Clock clock) {
        this.admins = admins;
        this.hasher = hasher;
        this.clock = clock;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String path = request.getRequestURI();
        if (!path.startsWith("/api/v1/admin/")) {
            chain.doFilter(request, response);
            return;
        }
        boolean login = "POST".equals(request.getMethod()) && "/api/v1/admin/session".equals(path);
        boolean csrf = "GET".equals(request.getMethod()) && "/api/v1/admin/csrf".equals(path);
        if (login) {
            if (!csrfMatches(request, true)) {
                ErrorWriter.write(response, 403, "CSRF_INVALID", "请重新获取 CSRF token");
                return;
            }
            SecurityContextHolder.clearContext();
            chain.doFilter(request, response);
            return;
        }
        if (csrf) {
            chain.doFilter(request, response);
            return;
        }
        SecurityContextHolder.clearContext();
        String cookie = AdminCookies.read(request);
        if (cookie != null && !cookie.startsWith(AdminCookies.PRE_PREFIX)) {
            admins.authenticate(hasher.hash(cookie), OffsetDateTime.now(clock)).ifPresent(account -> {
                var principal = new AdminPrincipal(
                        account.accountId(), account.communityId(), account.memberId(), account.role(), account.authVersion());
                SecurityContextHolder.getContext().setAuthentication(
                        new UsernamePasswordAuthenticationToken(principal, null, List.of()));
            });
        }
        boolean unsafe = !"GET".equals(request.getMethod()) && !"HEAD".equals(request.getMethod());
        if (unsafe && SecurityContextHolder.getContext().getAuthentication() != null && !csrfMatches(request, false)) {
            ErrorWriter.write(response, 403, "CSRF_INVALID", "请重新获取 CSRF token");
            SecurityContextHolder.clearContext();
            return;
        }
        try {
            chain.doFilter(request, response);
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    private boolean csrfMatches(HttpServletRequest request, boolean preAuth) {
        String cookie = AdminCookies.read(request);
        if (cookie == null || preAuth != cookie.startsWith(AdminCookies.PRE_PREFIX)) {
            return false;
        }
        String header = request.getHeader("X-CSRF-Token");
        if (header == null || header.isBlank()) {
            return false;
        }
        byte[] expected = hasher.csrfToken(cookie).getBytes(StandardCharsets.UTF_8);
        byte[] actual = header.getBytes(StandardCharsets.UTF_8);
        return MessageDigest.isEqual(expected, actual);
    }
}
