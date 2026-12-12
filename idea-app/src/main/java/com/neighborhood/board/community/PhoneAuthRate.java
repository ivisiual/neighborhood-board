package com.neighborhood.board.community;

import com.neighborhood.board.security.ApiException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
class PhoneAuthRate {
    private final JdbcTemplate db;

    PhoneAuthRate(JdbcTemplate db) {
        this.db = db;
    }

    // Called before the business transaction. A rejected login must still consume quota.
    void count(byte[] bucket, int limit) {
        var accepted = db.queryForList("""
                INSERT INTO board.phone_auth_rate AS r (bucket,until_at,used)
                VALUES (?,now()+interval '60 seconds',1)
                ON CONFLICT (bucket) DO UPDATE SET
                  used=CASE WHEN r.until_at<=now() THEN 1 ELSE r.used+1 END,
                  until_at=CASE WHEN r.until_at<=now() THEN excluded.until_at ELSE r.until_at END
                WHERE r.until_at<=now() OR r.used<?
                RETURNING used
                """, Integer.class, bucket, limit);
        if (accepted.isEmpty()) throw ApiException.rateLimited(60);
        if (accepted.get(0) == 1) {
            db.update("""
                    DELETE FROM board.phone_auth_rate WHERE bucket IN (
                        SELECT bucket FROM board.phone_auth_rate WHERE until_at<=now()
                        ORDER BY until_at LIMIT 32 FOR UPDATE SKIP LOCKED
                    )
                    """);
        }
    }
}
