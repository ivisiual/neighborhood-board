package com.neighborhood.board;

import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.offer.MenuHistory;
import com.neighborhood.board.security.TokenHasher;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.time.Clock;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class DemoOrdersIT {
    private static final UUID BUYER = UUID.fromString("00000000-0000-4000-8000-000000000101");
    private static final UUID COMMUNITY = UUID.fromString("00000000-0000-4000-8000-000000000001");

    @Test void generatesThirtyRollingDaysAndPreservesExistingData() throws Exception {
        String script = Files.readString(Path.of("scripts/seed-demo-orders.sql"));
        try (var pg = EmbeddedPostgres.builder().setPort(0).start()) {
            new JdbcTemplate(pg.getPostgresDatabase()).execute("CREATE DATABASE neighborhood_dev");
            var ds = pg.getDatabase("postgres", "neighborhood_dev");
            Flyway.configure().dataSource(ds).schemas("board").defaultSchema("board").load().migrate();
            var db = new JdbcTemplate(ds);
            try (var c = ds.getConnection(); var st = c.createStatement()) {
                assertThrows(SQLException.class, () -> st.execute(script));
                st.execute("SET board.seed_mode='development'");
                assertThrows(SQLException.class, () -> st.execute(script));
                st.execute(Files.readString(Path.of("src/main/resources/db/dev/seed.sql")));
                var baseline = db.queryForList("SELECT id,remaining_qty FROM board.meal_offer ORDER BY id");
                st.execute(script);
                assertEquals(baseline.size() + 180, count(db, "meal_offer"));
                for (var offer : baseline) {
                    assertEquals(offer.get("remaining_qty"), db.queryForObject(
                            "SELECT remaining_qty FROM board.meal_offer WHERE id=?", Integer.class, offer.get("id")));
                }
                assertEquals(60, count(db, "order_draft") - count(db, "meal_order"));
                assertEquals(60, db.queryForObject("""
                        SELECT count(*) FROM board.order_draft d WHERE expires_at<=now()
                          AND NOT EXISTS (SELECT 1 FROM board.meal_order r WHERE r.draft_id=d.id)
                        """, Integer.class));
                assertEquals(5, db.queryForObject("""
                        SELECT count(DISTINCT volume) FROM (
                            SELECT count(*) volume FROM board.meal_order
                             GROUP BY service_date HAVING count(DISTINCT source)=2
                        ) days
                        """, Integer.class));
                assertEquals(30, db.queryForObject("""
                        SELECT count(DISTINCT r.service_date) FROM board.meal_order r
                          JOIN board.order_draft d ON d.id=r.draft_id
                          JOIN board.chat_conversation c ON c.id=d.conversation_id AND c.member_id=r.buyer_id
                         WHERE r.source='agent' AND r.buyer_id<>?
                        """, Integer.class, BUYER));
                assertEquals(0, db.queryForObject("SELECT count(*) FROM board.chat_conversation WHERE member_id=?", Integer.class, BUYER));
                assertEquals(30, db.queryForObject("SELECT count(*) FROM board.meal_order WHERE buyer_id=?", Integer.class, BUYER));
                assertEquals(30, db.queryForObject("SELECT count(*) FROM board.meal_order WHERE status='CANCELLED' AND qty=5", Integer.class));
                assertEquals(0, db.queryForObject("""
                        SELECT count(*) FROM board.meal_order r
                        JOIN board.order_draft d ON d.id=r.draft_id
                        JOIN board.meal_offer o ON o.id=r.offer_id
                        JOIN board.post p ON p.id=o.post_id
                        WHERE r.community_id<>? OR p.created_at > d.created_at OR d.created_at > r.submitted_at
                           OR d.expires_at <= r.submitted_at OR r.cutoff_at <= r.submitted_at
                           OR r.submitted_at > now() OR r.completed_at > now() OR r.cancelled_at > now()
                           OR (r.submitted_at AT TIME ZONE 'Asia/Shanghai')::date <> r.service_date
                           OR o.remaining_qty <> 0 OR p.cutoff_at > now()
                           OR (p.created_at AT TIME ZONE 'Asia/Shanghai') >= r.service_date+time '08:00'
                           OR (SELECT count(*) FROM board.order_action a WHERE a.order_id=r.id)<>r.version
                        """, Integer.class, COMMUNITY));
                assertEquals(count(db, "order_action"), count(db, "idempotency_record"));

                var history = new MenuHistory(new NamedParameterJdbcTemplate(ds), Clock.systemUTC(), new TokenHasher("test"));
                var actor = new DelegationActor(BUYER, COMMUNITY, UUID.randomUUID());
                var dates = db.queryForList("SELECT DISTINCT service_date FROM board.meal_order ORDER BY 1", LocalDate.class);
                assertEquals(30, dates.size());
                assertEquals(dates.getFirst().plusDays(29), dates.getLast());
                String previous = "";
                for (var date : dates) {
                    String day = date.toString();
                    for (var slot : List.of("lunch", "dinner")) {
                        var meals = history.popularity(actor, day, day, slot).items();
                        assertEquals(List.of(1, 2, 3), meals.stream().map(MenuHistory.RankedMeal::rank).toList());
                    }
                    var daily = history.popularity(actor, day, day, null).items();
                    assertEquals(3, daily.size());
                    assertNotEquals(previous, daily.getFirst().title());
                    previous = daily.getFirst().title();
                    assertEquals(db.queryForObject("""
                            SELECT title FROM board.meal_order WHERE service_date=? AND status='CANCELLED'
                            """, String.class, date), daily.get(1).title());
                }

                // Rerunning after moderation must neither recreate orders nor revive hidden posts.
                var hidden = db.queryForObject("SELECT post_id FROM board.meal_offer WHERE id IN (SELECT offer_id FROM board.meal_order) LIMIT 1", UUID.class);
                db.update("UPDATE board.post SET state='hidden' WHERE id=?", hidden);
                var before = db.queryForList("SELECT id,status,version FROM board.meal_order ORDER BY id");
                st.execute(script);
                assertEquals(before, db.queryForList("SELECT id,status,version FROM board.meal_order ORDER BY id"));
                assertEquals("hidden", db.queryForObject("SELECT state FROM board.post WHERE id=?", String.class, hidden));
                db.update("UPDATE board.member SET status='revoked' WHERE id=?", BUYER);
                assertThrows(SQLException.class, () -> st.execute(script));
            }
        }
    }

    private int count(JdbcTemplate db, String table) {
        return db.queryForObject("SELECT count(*) FROM board." + table, Integer.class);
    }
}
