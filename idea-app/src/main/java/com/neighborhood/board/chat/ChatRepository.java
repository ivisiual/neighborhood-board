package com.neighborhood.board.chat;

import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Types;
import java.time.OffsetDateTime;
import java.util.Optional;
import java.util.UUID;

@Repository
public class ChatRepository {

    private final NamedParameterJdbcTemplate jdbc;

    public ChatRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<String> lockMember(UUID communityId, UUID memberId) {
        var rows = jdbc.query("""
                SELECT status FROM board.member
                 WHERE community_id = :communityId AND id = :memberId
                 FOR SHARE
                """, ids(communityId, memberId), (rs, row) -> rs.getString("status"));
        return rows.stream().findFirst();
    }

    public boolean sessionActive(UUID communityId, UUID memberId, UUID sessionId, OffsetDateTime now) {
        return Boolean.TRUE.equals(jdbc.queryForObject("""
                SELECT EXISTS (SELECT 1 FROM board.member_session
                 WHERE community_id=:communityId AND member_id=:memberId AND id=:sessionId
                   AND revoked_at IS NULL AND expires_at > :now)
                """, ids(communityId, memberId).addValue("sessionId", sessionId).addValue("now", now), Boolean.class));
    }

    public Optional<TurnRow> lockOpening(UUID communityId, UUID memberId, UUID messageId) {
        var params = ids(communityId, memberId).addValue("messageId", messageId, Types.OTHER);
        return one(jdbc.query("""
                SELECT conversation_id, payload_hash
                  FROM board.chat_turn
                 WHERE community_id = :communityId AND member_id = :memberId
                   AND message_id = :messageId AND opened
                 FOR UPDATE
                """, params, (rs, row) -> new TurnRow(
                rs.getObject("conversation_id", UUID.class),
                rs.getBytes("payload_hash"))));
    }

    public Optional<TurnRow> lockTurn(UUID communityId, UUID conversationId, UUID messageId) {
        var params = community(communityId)
                .addValue("conversationId", conversationId, Types.OTHER)
                .addValue("messageId", messageId, Types.OTHER);
        return one(jdbc.query("""
                SELECT conversation_id, payload_hash
                  FROM board.chat_turn
                 WHERE community_id = :communityId AND conversation_id = :conversationId
                   AND message_id = :messageId
                 FOR UPDATE
                """, params, (rs, row) -> new TurnRow(
                rs.getObject("conversation_id", UUID.class),
                rs.getBytes("payload_hash"))));
    }

    public boolean ownsConversation(UUID communityId, UUID conversationId, UUID memberId) {
        Integer count = jdbc.queryForObject("""
                SELECT count(*) FROM board.chat_conversation
                 WHERE community_id = :communityId AND id = :conversationId AND member_id = :memberId
                """, community(communityId)
                .addValue("conversationId", conversationId, Types.OTHER)
                .addValue("memberId", memberId, Types.OTHER), Integer.class);
        return count != null && count == 1;
    }

    public void insertConversation(UUID communityId, UUID memberId, UUID conversationId, OffsetDateTime at) {
        jdbc.update("""
                INSERT INTO board.chat_conversation (id, community_id, member_id, created_at)
                VALUES (:conversationId, :communityId, :memberId, :at)
                """, ids(communityId, memberId)
                .addValue("conversationId", conversationId, Types.OTHER)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public void insertTurn(UUID communityId, UUID memberId, UUID conversationId, UUID messageId,
                           byte[] payloadHash, boolean opened, OffsetDateTime at) {
        jdbc.update("""
                INSERT INTO board.chat_turn (
                    community_id, member_id, conversation_id, message_id, payload_hash, opened, created_at)
                VALUES (
                    :communityId, :memberId, :conversationId, :messageId, :payloadHash, :opened, :at)
                """, ids(communityId, memberId)
                .addValue("conversationId", conversationId, Types.OTHER)
                .addValue("messageId", messageId, Types.OTHER)
                .addValue("payloadHash", payloadHash, Types.BINARY)
                .addValue("opened", opened)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE));
    }

    public int incrementRate(UUID communityId, UUID memberId, long minuteEpoch) {
        Integer used = jdbc.queryForObject("""
                INSERT INTO board.chat_rate (community_id, member_id, minute_epoch, used)
                VALUES (:communityId, :memberId, :minute, 1)
                ON CONFLICT (community_id, member_id) DO UPDATE
                    SET minute_epoch = EXCLUDED.minute_epoch,
                        used = CASE
                            WHEN board.chat_rate.minute_epoch = EXCLUDED.minute_epoch THEN board.chat_rate.used + 1
                            ELSE 1
                        END
                RETURNING used
                """, ids(communityId, memberId).addValue("minute", minuteEpoch), Integer.class);
        return used == null ? 0 : used;
    }

    public void insertFaq(UUID communityId, String name, OffsetDateTime at, String actorKey, String traceId,
                          UUID businessKey) {
        jdbc.update("""
                INSERT INTO board.business_event (
                    community_id, name, occurred_at, actor_key, source, trace_id, business_key)
                VALUES (:communityId, :name, :at, :actorKey, 'agent', :traceId, :businessKey)
                ON CONFLICT DO NOTHING
                """, community(communityId)
                .addValue("name", name)
                .addValue("at", at, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("actorKey", actorKey)
                .addValue("traceId", traceId)
                .addValue("businessKey", businessKey, Types.OTHER));
    }

    private static MapSqlParameterSource community(UUID communityId) {
        return new MapSqlParameterSource().addValue("communityId", communityId, Types.OTHER);
    }

    private static MapSqlParameterSource ids(UUID communityId, UUID memberId) {
        return community(communityId).addValue("memberId", memberId, Types.OTHER);
    }

    private static <T> Optional<T> one(java.util.List<T> rows) {
        return rows.stream().findFirst();
    }

    public record TurnRow(UUID conversationId, byte[] payloadHash) {
    }
}
