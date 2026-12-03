package com.neighborhood.board.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.ZoneId;

@Configuration
public class AppConfig {

    static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    @Bean
    Clock clock(@Value("${app.clock:}") String fixed) {
        if (fixed == null || fixed.isBlank()) {
            return Clock.system(SHANGHAI);
        }
        return Clock.fixed(OffsetDateTime.parse(fixed).toInstant(), SHANGHAI);
    }

    @Bean
    PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }
}
