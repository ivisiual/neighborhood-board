package com.neighborhood.board.config;

import com.neighborhood.board.admin.AdminAuthFilter;
import com.neighborhood.board.admin.AdminRepository;
import com.neighborhood.board.chat.AgentSettings;
import com.neighborhood.board.chat.DelegationTokens;
import com.neighborhood.board.community.MemberRepository;
import com.neighborhood.board.community.PhoneDemo;
import com.neighborhood.board.community.SessionRepository;
import com.neighborhood.board.security.MemberAuthFilter;
import com.neighborhood.board.security.ServiceAuthFilter;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

import java.time.Clock;

@Configuration
public class SecurityConfig {

    @Bean
    SecurityFilterChain security(HttpSecurity http, SessionRepository sessions, AdminRepository admins,
                                 TokenHasher hasher, Clock clock, AgentSettings agent, DelegationTokens tokens,
                                 MemberRepository membersRepo, PhoneDemo demo) throws Exception {
        MemberAuthFilter members = new MemberAuthFilter(sessions, hasher, clock, demo);
        AdminAuthFilter admin = new AdminAuthFilter(admins, hasher, clock);
        ServiceAuthFilter internal = new ServiceAuthFilter(agent, tokens, membersRepo);
        return http
                .csrf(AbstractHttpConfigurer::disable)
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .httpBasic(AbstractHttpConfigurer::disable)
                .formLogin(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                .authorizeHttpRequests(auth -> auth
                        .requestMatchers(HttpMethod.GET, "/actuator/health/readiness", "/actuator/health/liveness").permitAll()
                        .requestMatchers(HttpMethod.POST, "/api/v1/dev/sessions", "/api/v1/auth/wechat", "/api/v1/auth/phone").permitAll()
                        .requestMatchers(HttpMethod.GET, "/api/v1/admin/csrf").permitAll()
                        .requestMatchers(HttpMethod.POST, "/api/v1/admin/session").permitAll()
                        .requestMatchers("/swagger-ui.html", "/swagger-ui/**", "/v3/api-docs", "/v3/api-docs/**", "/webjars/**").permitAll()
                        .requestMatchers("/api/**").authenticated()
                        .anyRequest().permitAll())
                .exceptionHandling(errors -> errors.authenticationEntryPoint(members))
                .addFilterBefore(members, UsernamePasswordAuthenticationFilter.class)
                .addFilterBefore(internal, MemberAuthFilter.class)
                .addFilterAfter(admin, MemberAuthFilter.class)
                .build();
    }
}
