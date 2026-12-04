package com.neighborhood.board.photo;

import com.neighborhood.board.admin.AdminModels.Photo;
import com.neighborhood.board.community.ResidentAccess;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.UUID;

@Service
@Transactional
public class ResidentPhotos {
    private static final String UPLOAD = "photo-upload";
    private final NamedParameterJdbcTemplate jdbc;
    private final OrderRepository records;
    private final PrivatePhotoFiles storage;
    private final Clock clock;

    public ResidentPhotos(NamedParameterJdbcTemplate jdbc, OrderRepository records, PrivatePhotoFiles storage, Clock clock) {
        this.jdbc = jdbc;
        this.records = records;
        this.storage = storage;
        this.clock = clock;
    }

    public Photo upload(MemberPrincipal actor, MultipartFile file, String key) {
        var params = ResidentAccess.approved(jdbc, actor);
        if (key == null || key.isBlank() || key.length() > 128) throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        if (file.isEmpty()) throw PrivatePhotoFiles.unsupported();
        if (file.getSize() > PrivatePhotoFiles.MAX_BYTES) throw PrivatePhotoFiles.tooLarge();
        byte[] bytes;
        try {
            bytes = file.getBytes();
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
        UUID id = UUID.randomUUID();
        byte[] digest = sha256(bytes);
        var claimed = records.insertIdempotency(actor.communityId(), actor.memberId(), UPLOAD, key, digest, id);
        OffsetDateTime now = OffsetDateTime.now(clock);
        if (claimed.isEmpty()) {
            var old = records.lockIdempotency(actor.communityId(), actor.memberId(), UPLOAD, key).orElseThrow();
            if (!MessageDigest.isEqual(old.requestHash(), digest))
                throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他请求");
            visible(params, old.resultId(), now);
            return new Photo(old.resultId());
        }
        var thumbnail = storage.thumbnail(bytes);
        String prefix = actor.communityId() + "/" + id;
        String originalKey = prefix + "." + thumbnail.originalExtension();
        String thumbKey = prefix + "-thumb.jpg";
        jdbc.update("""
                INSERT INTO board.post_photo
                  (id,community_id,owner_id,draft_request_key,upload_request_key,staged_until,created_at,object_key,thumbnail_key)
                VALUES (:id,:community,:member,:key,:key,:until,:now,:original,:thumb)
                """, params.addValue("id", id).addValue("key", key).addValue("until", now.plusDays(1))
                .addValue("now", now).addValue("original", originalKey).addValue("thumb", thumbKey));
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCompletion(int status) {
                if (status == STATUS_ROLLED_BACK) {
                    storage.delete(originalKey);
                    storage.delete(thumbKey);
                }
            }
        });
        storage.write(originalKey, bytes);
        storage.write(thumbKey, thumbnail.jpeg());
        return new Photo(id);
    }

    public PrivatePhotoFiles.Content read(MemberPrincipal actor, UUID id, String variant) {
        var params = ResidentAccess.approved(jdbc, actor);
        var photo = visible(params, id, OffsetDateTime.now(clock));
        return storage.read(switch (variant) {
            case "original" -> photo.original();
            case "thumbnail" -> photo.thumb();
            default -> throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        });
    }

    private record Keys(String original, String thumb) {}
    private Keys visible(MapSqlParameterSource params, UUID id, OffsetDateTime now) {
        return jdbc.query("""
                SELECT f.object_key, f.thumbnail_key FROM board.post_photo f
                 LEFT JOIN board.post p ON p.community_id=f.community_id AND p.id=f.post_id
                 WHERE f.community_id=:community AND f.id=:id AND
                   ((f.post_id IS NULL AND f.owner_id=:member AND f.staged_until>:now)
                     OR (f.post_id IS NOT NULL AND p.state <> 'hidden'))
                """, params.addValue("id", id).addValue("now", now),
                (rs,n) -> new Keys(rs.getString(1), rs.getString(2))).stream().findFirst().orElseThrow(ApiException::notFound);
    }

    /** Expired unbound rows cannot be attached; locking them also serializes cleanup with publication. */
    @Scheduled(initialDelayString = "PT5M", fixedDelayString = "PT10M")
    public void cleanExpired() {
        var params = new MapSqlParameterSource("now", OffsetDateTime.now(clock));
        var rows = jdbc.query("""
                SELECT id,object_key,thumbnail_key FROM board.post_photo
                 WHERE post_id IS NULL AND staged_until<=:now ORDER BY staged_until,id LIMIT 100 FOR UPDATE SKIP LOCKED
                """, params, (rs,n) -> new Expired(rs.getObject(1, UUID.class), rs.getString(2), rs.getString(3)));
        for (Expired row : rows) {
            storage.delete(row.original());
            storage.delete(row.thumb());
            jdbc.update("DELETE FROM board.post_photo WHERE id=:id AND post_id IS NULL", params.addValue("id", row.id()));
        }
    }

    private record Expired(UUID id, String original, String thumb) {}
    private static byte[] sha256(byte[] bytes) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(bytes);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }
}
