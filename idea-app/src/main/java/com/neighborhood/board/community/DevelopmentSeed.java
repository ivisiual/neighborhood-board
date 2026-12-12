package com.neighborhood.board.community;

import com.neighborhood.board.admin.AdminDemo;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.core.env.Environment;
import org.springframework.core.annotation.Order;
import org.springframework.core.io.ClassPathResource;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;

@Component
@Order(0)
@Profile({"dev", "test"})
@ConditionalOnProperty(prefix = "app.seed", name = "enabled", havingValue = "true")
public class DevelopmentSeed implements ApplicationRunner {

    private static final String SEED_NOW = "[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})";
    /** OffsetDateTime.toString() 在整秒为 0 时会省掉秒，种子校验要求始终带秒。 */
    private static final DateTimeFormatter SEED_NOW_FORMAT = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ssXXX");

    private final DataSource dataSource;
    private final Environment environment;
    private final Clock clock;
    private final PasswordEncoder encoder;

    public DevelopmentSeed(DataSource dataSource, Environment environment, Clock clock, PasswordEncoder encoder) {
        this.dataSource = dataSource;
        this.environment = environment;
        this.clock = clock;
        this.encoder = encoder;
    }

    @Override
    public void run(ApplicationArguments args) {
        load();
    }

    public void load() {
        String configured = environment.getProperty("app.seed.now", "");
        String seedNow = configured == null || configured.isBlank()
                ? formatSeedNow(OffsetDateTime.now(clock))
                : configured;
        if (!seedNow.matches(SEED_NOW)) {
            throw new IllegalStateException("app.seed.now 不是 RFC 3339 时刻");
        }
        try {
            String script = new String(new ClassPathResource("db/dev/seed.sql").getContentAsByteArray(), StandardCharsets.UTF_8);
            String admin = new String(new ClassPathResource("db/dev/seed-admin.sql").getContentAsByteArray(), StandardCharsets.UTF_8);
            String hash = encoder.encode(AdminDemo.PASSWORD).replace("'", "''");
            try (Connection connection = dataSource.getConnection()) {
                connection.setAutoCommit(false);
                try (Statement statement = connection.createStatement()) {
                    query(statement, "SELECT set_config('board.seed_mode', 'development', true)");
                    query(statement, "SELECT set_config('board.seed_now', '" + seedNow + "', true)");
                    statement.execute(doBlock(script));
                    query(statement, "SELECT set_config('board.demo_password_hash', '" + hash + "', true)");
                    statement.execute(doBlock(admin));
                }
                connection.commit();
            }
        } catch (Exception ex) {
            throw new IllegalStateException("开发种子装载失败", ex);
        }
    }

    private static void query(Statement statement, String sql) throws SQLException {
        try (ResultSet rs = statement.executeQuery(sql)) {
            rs.next();
        }
    }

    public static String formatSeedNow(OffsetDateTime moment) {
        return moment.truncatedTo(ChronoUnit.SECONDS).format(SEED_NOW_FORMAT);
    }

    static String doBlock(String script) {
        int start = script.indexOf("DO $$");
        int end = script.indexOf("END $$;");
        if (start < 0 || end < 0) {
            throw new IllegalStateException("种子脚本缺少 DO 块");
        }
        return script.substring(start, end + "END $$;".length());
    }
}
