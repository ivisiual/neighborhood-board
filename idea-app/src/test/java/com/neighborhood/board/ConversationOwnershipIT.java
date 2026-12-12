package com.neighborhood.board;

import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.flywaydb.core.Flyway;
import org.flywaydb.core.api.FlywayException;
import org.flywaydb.core.api.configuration.FluentConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class ConversationOwnershipIT {
    private static final UUID OWNER = UUID.fromString("00000000-0000-4000-8000-000000000101");
    private static final UUID NEIGHBOR = UUID.fromString("00000000-0000-4000-8000-000000000106");
    private static final UUID OUTSIDER = UUID.fromString("00000000-0000-4000-8000-000000000105");

    @Test
    void populatedUpgradeKeepsOrdersAndEnforcesConversationOwner() throws Exception {
        try (var pg = EmbeddedPostgres.builder().setPort(0).start()) {
            var jdbc = seedV005(pg);
            UUID own = conversation(jdbc, OWNER);
            UUID other = conversation(jdbc, NEIGHBOR);
            UUID outside = conversation(jdbc, OUTSIDER);
            jdbc.update("""
                    INSERT INTO board.chat_turn (community_id,member_id,conversation_id,message_id,payload_hash,opened,created_at)
                    SELECT community_id,member_id,id,gen_random_uuid(),?,true,now()
                    FROM board.chat_conversation WHERE id=?
                    """, new byte[32], own);
            jdbc.update("""
                    INSERT INTO board.order_draft (community_id,buyer_id,offer_id,seller_id,title,service_date,cutoff_at,
                        pickup_note,slot,qty,unit_price_fen,terms_version,source,conversation_id,expires_at,request_key,request_hash)
                    SELECT o.community_id,?,o.id,o.seller_id,p.title,o.service_date,o.cutoff_at,o.pickup_note,
                        'dinner',2,o.unit_price_fen,o.terms_version,'agent',?,now()+interval '5 minutes','upgrade',?
                    FROM board.meal_offer o JOIN board.post p ON p.id=o.post_id
                    WHERE o.id='00000000-0000-4000-8000-000000000301'
                    """, OWNER, own, new byte[32]);
            jdbc.update("""
                    INSERT INTO board.meal_order (community_id,draft_id,buyer_id,seller_id,offer_id,title,service_date,
                        cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source)
                    SELECT community_id,id,buyer_id,seller_id,offer_id,title,service_date,cutoff_at,pickup_note,
                        slot,qty,unit_price_fen,terms_version,source FROM board.order_draft
                    """);
            jdbc.update("UPDATE board.meal_offer SET remaining_qty=remaining_qty-2 WHERE id IN (SELECT offer_id FROM board.meal_order)");
            var before = snapshot(jdbc);
            assertEquals(3600L, before.get("total_fen"));
            assertEquals(5, before.get("remaining_qty"));

            var latest = flyway(pg).load();
            latest.migrate();
            latest.validate();
            assertEquals(0, latest.migrate().migrationsExecuted);
            assertEquals(before, snapshot(jdbc));
            assertAll(() -> reject(jdbc, "board.chat_turn", other),
                    () -> reject(jdbc, "board.order_draft", other),
                    () -> reject(jdbc, "board.chat_turn", outside),
                    () -> reject(jdbc, "board.order_draft", outside));
            assertEquals(before, snapshot(jdbc));
        }
    }

    @Test
    void dirtyUpgradeRollsBackWithoutReassigningTheTurn() throws Exception {
        try (var pg = EmbeddedPostgres.builder().setPort(0).start()) {
            var jdbc = seedV005(pg);
            UUID own = conversation(jdbc, OWNER);
            jdbc.update("""
                    INSERT INTO board.chat_turn (community_id,member_id,conversation_id,message_id,payload_hash,opened,created_at)
                    SELECT community_id,?,id,gen_random_uuid(),?,true,now()
                    FROM board.chat_conversation WHERE id=?
                    """, NEIGHBOR, new byte[32], own);
            var latest = flyway(pg).load();
            var failed = assertThrows(FlywayException.class, latest::migrate);
            assertTrue(failed.getMessage().contains("23503"), failed.getMessage());
            assertEquals(NEIGHBOR, jdbc.queryForObject("SELECT member_id FROM board.chat_turn WHERE conversation_id=?", UUID.class, own));
            assertEquals(0, jdbc.queryForObject("SELECT count(*) FROM board.flyway_schema_history WHERE version='006'", Integer.class));
            assertNull(jdbc.queryForObject("SELECT to_regclass('board.conversation_owner_key')", String.class));
        }
    }

    private static FluentConfiguration flyway(EmbeddedPostgres pg) {
        return Flyway.configure().dataSource(pg.getPostgresDatabase()).schemas("board").defaultSchema("board");
    }

    private static JdbcTemplate seedV005(EmbeddedPostgres pg) throws Exception {
        flyway(pg).target("005").load().migrate();
        var ds = pg.getPostgresDatabase();
        try (var connection = ds.getConnection(); var statement = connection.createStatement()) {
            statement.execute("SET board.seed_mode='development'");
            statement.execute(Files.readString(Path.of("src/main/resources/db/dev/seed.sql")));
        }
        return new JdbcTemplate(ds);
    }

    private static UUID conversation(JdbcTemplate jdbc, UUID member) {
        return jdbc.queryForObject("""
                INSERT INTO board.chat_conversation (id,community_id,member_id,created_at)
                SELECT gen_random_uuid(),community_id,id,now() FROM board.member WHERE id=? RETURNING id
                """, UUID.class, member);
    }

    private static Map<String, Object> snapshot(JdbcTemplate jdbc) {
        return jdbc.queryForMap("""
                SELECT m.id,m.status,m.total_fen,m.draft_id,m.buyer_id,o.remaining_qty,t.message_id,t.conversation_id
                FROM board.meal_order m JOIN board.order_draft d ON d.id=m.draft_id
                JOIN board.meal_offer o ON o.id=m.offer_id JOIN board.chat_turn t ON t.conversation_id=d.conversation_id
                """);
    }

    private static void reject(JdbcTemplate jdbc, String table, UUID conversation) {
        var failure = assertThrows(DataIntegrityViolationException.class,
                () -> jdbc.update("UPDATE " + table + " SET conversation_id=?", conversation), table);
        assertEquals("23503", assertInstanceOf(SQLException.class, failure.getMostSpecificCause()).getSQLState());
    }
}
