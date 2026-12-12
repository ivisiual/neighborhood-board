package com.neighborhood.board.security;

import com.neighborhood.board.community.PhoneDemo;
import com.neighborhood.board.community.SessionRepository;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.AuthenticationEntryPoint;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.List;

public class MemberAuthFilter extends OncePerRequestFilter implements AuthenticationEntryPoint {

    private final SessionRepository sessions;
    private final TokenHasher hasher;
    private final Clock clock;
    private final PhoneDemo demo;

    public MemberAuthFilter(SessionRepository sessions, TokenHasher hasher, Clock clock, PhoneDemo demo) {
        this.demo = demo;
        this.sessions = sessions;
        this.hasher = hasher;
        this.clock = clock;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path != null && (path.equals("/internal") || path.startsWith("/internal/")
                || ((path.equals("/api/v1/auth/wechat") || path.equals("/api/v1/auth/phone")) && request.getMethod().equals("POST")));
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String header = request.getHeader(HttpHeaders.AUTHORIZATION);
        if (header == null || header.isBlank()) {
            chain.doFilter(request, response);
            return;
        }
        if (!header.regionMatches(true, 0, "Bearer ", 0, 7)) {
            ErrorWriter.write(response, 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
            return;
        }
        String token = header.substring(7).trim();
        if (token.isEmpty()) {
            ErrorWriter.write(response, 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
            return;
        }
        var member = sessions.authenticate(hasher.hash(token), OffsetDateTime.now(clock), PhoneDemo.direct(request));
        if (member.isEmpty() || ("phone_demo".equals(member.get().authMethod()) && !demo.allowed(request))) {
            ErrorWriter.write(response, 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
            return;
        }
        if (member.get().memberId() == null) {
            boolean checkingStatus = "GET".equals(request.getMethod()) && "/api/v1/me".equals(request.getRequestURI());
            boolean applying = "POST".equals(request.getMethod()) && "/api/v1/membership/applications".equals(request.getRequestURI());
            boolean leaving = "POST".equals(request.getMethod()) && "/api/v1/auth/logout".equals(request.getRequestURI());
            if (!checkingStatus && !applying && !leaving) {
                ErrorWriter.write(response, 403, "FORBIDDEN", "请先申请入区并等待审核。");
                return;
            }
        }
        var authentication = new UsernamePasswordAuthenticationToken(member.get(), null, List.of());
        SecurityContextHolder.getContext().setAuthentication(authentication);
        try {
            chain.doFilter(request, response);
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    @Override
    public void commence(HttpServletRequest request, HttpServletResponse response,
                         org.springframework.security.core.AuthenticationException authException) throws IOException {
        ErrorWriter.write(response, 401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
    }
}
