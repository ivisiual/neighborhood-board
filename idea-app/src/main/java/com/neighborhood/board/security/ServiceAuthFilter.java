package com.neighborhood.board.security;

import com.neighborhood.board.chat.AgentSettings;
import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.chat.DelegationTokens;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.MemberRow;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;

/** Service bearer plus delegation for Java tools. Unknown internal paths stay untouched so MVC can return 404 or 405. */
public class ServiceAuthFilter extends OncePerRequestFilter {

    private final AgentSettings settings;
    private final DelegationTokens tokens;
    private final MemberRepository members;

    public ServiceAuthFilter(AgentSettings settings, DelegationTokens tokens, MemberRepository members) {
        this.settings = settings;
        this.tokens = tokens;
        this.members = members;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String scope = requiredScope(request);
        if (scope == null) {
            chain.doFilter(request, response);
            return;
        }
        try {
            if (!settings.javaToolsReady()) {
                throw ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
            }
            String bearer = bearer(request.getHeader(HttpHeaders.AUTHORIZATION));
            if (!MessageDigest.isEqual(settings.javaServiceToken().getBytes(StandardCharsets.UTF_8),
                    bearer.getBytes(StandardCharsets.UTF_8))) {
                throw ApiException.unauthorized();
            }
            DelegationActor actor = tokens.verify(request.getHeader("X-Delegation-Token"), scope);
            MemberRow member = members.findById(actor.memberId())
                    .orElseThrow(() -> ApiException.forbidden("FORBIDDEN", "缺少所需权限"));
            if (!member.communityId().equals(actor.communityId())) {
                throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
            }
            if (!"approved".equals(member.status())) {
                throw switch (member.status()) {
                    case "pending" -> ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
                    case "revoked" -> ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
                    default -> ApiException.forbidden("FORBIDDEN", "缺少所需权限");
                };
            }
            var authentication = new UsernamePasswordAuthenticationToken(actor, null, List.of());
            SecurityContextHolder.getContext().setAuthentication(authentication);
            chain.doFilter(request, response);
        } catch (ApiException ex) {
            ErrorWriter.write(response, ex);
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    private static String requiredScope(HttpServletRequest request) {
        String path = request.getRequestURI();
        String method = request.getMethod();
        if (("/internal/tools/offers".equals(path) || "/internal/tools/menu-history".equals(path)
                || "/internal/tools/meal-popularity".equals(path))
                && "GET".equals(method)) {
            return "offers.read";
        }
        if ("/internal/tools/posts".equals(path) && "GET".equals(method)) {
            return "posts.read";
        }
        if ("/internal/tools/my-orders".equals(path) && "GET".equals(method)) {
            return "orders.self.read";
        }
        if ("/internal/tools/order-drafts".equals(path) && "POST".equals(method)) {
            return "drafts.create";
        }
        return null;
    }

    private static String bearer(String header) {
        if (header == null || !header.regionMatches(true, 0, "Bearer ", 0, 7)) {
            throw ApiException.unauthorized();
        }
        String token = header.substring(7).trim();
        if (token.isEmpty()) {
            throw ApiException.unauthorized();
        }
        return token;
    }
}
