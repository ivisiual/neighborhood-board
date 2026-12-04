package com.neighborhood.board.post;

import com.neighborhood.board.admin.AdminModels.PostDetail;
import com.neighborhood.board.admin.AdminModels.PostView;
import com.neighborhood.board.admin.AdminRepository;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.offer.MealOfferWriter;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import org.slf4j.MDC;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.security.MessageDigest;
import java.sql.Types;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.HashSet;
import java.util.List;
import java.util.UUID;

@Service
@Transactional
public class ResidentPostWrites {
    private static final String CREATE = "resident-post-create";
    private final NamedParameterJdbcTemplate jdbc;
    private final OrderRepository records;
    private final AdminRepository moderation;
    private final ResidentPosts posts;
    private final MealOfferWriter mealOffers;
    private final TokenHasher hasher;
    private final JsonMapper json;
    private final Clock clock;

    public ResidentPostWrites(NamedParameterJdbcTemplate jdbc, OrderRepository records, AdminRepository moderation,
                              ResidentPosts posts, MealOfferWriter mealOffers, TokenHasher hasher, JsonMapper json, Clock clock) {
        this.jdbc = jdbc;
        this.records = records;
        this.moderation = moderation;
        this.posts = posts;
        this.mealOffers = mealOffers;
        this.hasher = hasher;
        this.json = json;
        this.clock = clock;
    }

    public PostDetail create(MemberPrincipal actor, PostWrite body, String key) {
        var params = scope(actor);
        if (key == null || key.isBlank() || key.length() > 128) throw ApiException.badRequest("无效的发帖请求键。");
        byte[] hash = hasher.sha256(json.writeValueAsString(body));
        UUID id = UUID.randomUUID();
        var claim = records.insertIdempotency(actor.communityId(), actor.memberId(), CREATE, key, hash, id);
        if (claim.isEmpty()) {
            var previous = records.lockIdempotency(actor.communityId(), actor.memberId(), CREATE, key).orElseThrow();
            if (!MessageDigest.isEqual(previous.requestHash(), hash)) throw duplicateKey();
            return posts.detail(actor, previous.resultId());
        }

        OffsetDateTime now = OffsetDateTime.now(clock);
        validate(body, now);
        Integer displayPrice = body.offer() != null && Boolean.TRUE.equals(body.offer().enabled())
                ? body.offer().unitPriceFen() : body.displayPriceFen();
        params.addValue("post", id).addValue("key", key).addValue("category", body.category())
                .addValue("subtype", body.subtype(), Types.VARCHAR)
                .addValue("title", body.title().trim()).addValue("body", body.body().trim())
                .addValue("displayPrice", displayPrice, Types.INTEGER)
                .addValue("day", body.serviceDate(), Types.DATE)
                .addValue("slots", body.slots() == null ? "" : String.join(",", body.slots()))
                .addValue("cutoff", body.cutoffAt(), Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("reminder", Boolean.TRUE.equals(body.reminderEnabled())).addValue("now", now);
        int created = jdbc.update("""
                INSERT INTO board.post
                    (id,community_id,owner_id,category,subtype,title,body,display_price_fen,service_date,slots,
                     cutoff_at,reminder_enabled,request_key,created_at)
                VALUES (:post,:community,:member,:category,:subtype,:title,:body,:displayPrice,:day,string_to_array(:slots,','),
                        :cutoff,:reminder,:key,:now)
                ON CONFLICT (community_id,owner_id,request_key) DO NOTHING
                """, params);
        if (created == 0) throw duplicateKey(); // An imported row may already own the key without a stored payload hash.
        if (body.photoIds() != null && !body.photoIds().isEmpty()) bindPhotos(params, body.photoIds());
        if (body.offer() != null) {
            mealOffers.insert(actor.communityId(), id, actor.memberId(), body.offer());
        }
        records.insertEvent(actor.communityId(), "post_published", now, hasher.actorKey(actor.communityId(), actor.memberId()),
                MDC.get("traceId"), id, "miniapp");
        return posts.detail(actor, id);
    }

    private void bindPhotos(MapSqlParameterSource params, List<UUID> photos) {
        // Acquire every row in the same order before assigning the user-selected display order.
        var staged = jdbc.queryForList("""
                SELECT id FROM board.post_photo
                 WHERE community_id=:community AND owner_id=:member AND id IN (:photos)
                   AND post_id IS NULL AND staged_until > :now
                 ORDER BY id FOR UPDATE
                """, params.addValue("photos", photos), UUID.class);
        if (staged.size() != photos.size()) throw ApiException.notFound();
        for (int i = 0; i < photos.size(); i++) {
            jdbc.update("""
                    UPDATE board.post_photo SET post_id=:post,sort_index=:slot,draft_request_key=:key
                     WHERE id=:photo AND community_id=:community AND owner_id=:member AND post_id IS NULL
                    """, params.addValue("photo", photos.get(i)).addValue("slot", i));
        }
    }

    public PostView close(MemberPrincipal actor, UUID postId, long expectedVersion) {
        var params = scope(actor).addValue("post", postId);
        // Governance and order confirmation lock the offer before changing any post terms.
        moderation.lockOfferByPost(actor.communityId(), postId);
        var post = moderation.lockPost(actor.communityId(), postId)
                .filter(p -> p.ownerId().equals(actor.memberId()) && !p.state().equals("hidden"))
                .orElseThrow(ApiException::notFound);
        if (post.state().equals("closed") && (expectedVersion == post.version() || expectedVersion == post.version() - 1))
            return posts.summary(actor, postId);
        if (post.version() != expectedVersion) throw ApiException.conflict("VERSION_CONFLICT", "帖子版本已经变化。");
        jdbc.update("""
                UPDATE board.post SET state='closed', pinned_at=NULL, version=version+1
                 WHERE community_id=:community AND owner_id=:member AND id=:post
                """, params);
        moderation.disableOffer(actor.communityId(), postId);
        return posts.summary(actor, postId);
    }

    private static void validate(PostWrite body, OffsetDateTime now) {
        if (body.subtype() != null && !PostSubtypes.accepts(body.category(), body.subtype())) throw ApiException.validation();
        if (body.cutoffAt() != null && !body.cutoffAt().isAfter(now)) throw ApiException.validation();
        if (body.photoIds() != null && new HashSet<>(body.photoIds()).size() != body.photoIds().size())
            throw ApiException.validation();
        if ("meal".equals(body.category())) {
            if (body.slots() == null || body.serviceDate() == null || body.cutoffAt() == null
                    || new HashSet<>(body.slots()).size() != body.slots().size()
                    || body.cutoffAt().atZoneSameInstant(ZoneId.of("Asia/Shanghai")).toLocalDate().isAfter(body.serviceDate()))
                throw ApiException.validation();
            var offer = body.offer();
            if (offer != null && (!offer.serviceDate().equals(body.serviceDate()) || !offer.cutoffAt().isEqual(body.cutoffAt())
                    || offer.slots().size() != body.slots().size() || !offer.slots().containsAll(body.slots())))
                throw ApiException.validation();
        } else if (body.offer() != null || body.slots() != null || body.serviceDate() != null
                || ("sams".equals(body.category()) && body.cutoffAt() == null)) {
            throw ApiException.validation();
        }
    }

    private MapSqlParameterSource scope(MemberPrincipal actor) {
        if (actor == null) throw ApiException.unauthorized();
        String status = records.lockMember(actor.communityId(), actor.memberId()).orElseThrow(ApiException::notFound);
        switch (status) {
            case "approved" -> { return new MapSqlParameterSource("community", actor.communityId()).addValue("member", actor.memberId()); }
            case "pending" -> throw ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> throw ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
    }

    private static ApiException duplicateKey() {
        return ApiException.conflict("IDEMPOTENCY_CONFLICT", "同一键已用于其他发帖请求。");
    }
}
