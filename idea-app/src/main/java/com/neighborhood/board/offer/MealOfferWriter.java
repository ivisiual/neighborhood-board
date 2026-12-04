package com.neighborhood.board.offer;

import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.order.OrderRepository;
import com.neighborhood.board.post.PostWrite.OfferTerms;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

import java.security.MessageDigest;
import java.time.Clock;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class MealOfferWriter {
    private static final String OPEN = "open-post-offer";
    private final NamedParameterJdbcTemplate jdbc;
    private final OfferRepository offers;
    private final OrderRepository records;
    private final TokenHasher hasher;
    private final JsonMapper json;
    private final Clock clock;

    public MealOfferWriter(NamedParameterJdbcTemplate jdbc, OfferRepository offers, OrderRepository records,
                           TokenHasher hasher, JsonMapper json, Clock clock) {
        this.jdbc = jdbc;
        this.offers = offers;
        this.records = records;
        this.hasher = hasher;
        this.json = json;
        this.clock = clock;
    }

    @Transactional
    public OfferResponse open(MemberPrincipal actor, UUID postId, OfferTerms terms, String key) {
        if (actor == null) throw ApiException.unauthorized();
        if (key == null || key.isBlank() || key.length() > 128) throw ApiException.badRequest("幂等键无效。");
        UUID community = actor.communityId(), member = actor.memberId();
        OfferService.requireApproved(records.lockMember(community, member).orElseThrow(ApiException::notFound));
        var params = new MapSqlParameterSource().addValue("community", community)
                .addValue("post", postId).addValue("member", member);
        var post = jdbc.query("""
                SELECT state, category, service_date, slots, cutoff_at FROM board.post
                 WHERE community_id=:community AND id=:post AND owner_id=:member AND state <> 'hidden'
                 FOR UPDATE
                """, params, (rs, n) -> new Schedule(rs.getString("state"), rs.getString("category"),
                rs.getObject("service_date", LocalDate.class), Arrays.asList((String[]) rs.getArray("slots").getArray()),
                rs.getObject("cutoff_at", OffsetDateTime.class))).stream().findFirst().orElseThrow(ApiException::notFound);
        byte[] hash = hasher.sha256(json.writeValueAsString(List.of(postId, terms)));
        // The unique post_id identifies the same offer throughout its lifetime.
        if (records.insertIdempotency(community, member, OPEN, key, hash, postId).isEmpty()) {
            var previous = records.lockIdempotency(community, member, OPEN, key).orElseThrow();
            if (!MessageDigest.isEqual(hash, previous.requestHash())) {
                throw ApiException.conflict("IDEMPOTENCY_CONFLICT", "幂等键已用于其他报价请求。");
            }
            UUID existing = jdbc.queryForObject("SELECT id FROM board.meal_offer WHERE community_id=:community AND post_id=:post",
                    params, UUID.class);
            return offers.find(community, existing).orElseThrow(ApiException::notFound);
        }
        if (!"meal".equals(post.category()) || !"open".equals(post.state())
                || !post.cutoff().isAfter(OffsetDateTime.now(clock)) || !post.serviceDate().equals(terms.serviceDate())
                || !post.cutoff().isEqual(terms.cutoffAt()) || !Set.copyOf(post.slots()).equals(Set.copyOf(terms.slots()))) {
            throw ApiException.validation();
        }
        UUID offerId = insert(community, postId, member, terms);
        return offers.find(community, offerId).orElseThrow(ApiException::notFound);
    }

    /** Called inside the same transaction as the post or idempotency record. */
    public UUID insert(UUID communityId, UUID postId, UUID memberId, OfferTerms terms) {
        if (terms == null || terms.enabled() == null || terms.serviceDate() == null || terms.cutoffAt() == null
                || terms.cutoffAt().atZoneSameInstant(OfferRepository.SHANGHAI).toLocalDate().isAfter(terms.serviceDate())
                || terms.unitPriceFen() == null || terms.unitPriceFen() < 0 || terms.remainingQty() == null
                || terms.remainingQty() < 0) throw ApiException.validation();
        // Use the same validated lunch/dinner SQL array as PATCH /offers/{id}.
        String slots = OfferService.slotsSql(terms.slots());
        var params = new MapSqlParameterSource().addValue("community", communityId).addValue("post", postId)
                .addValue("seller", memberId).addValue("date", terms.serviceDate()).addValue("cutoff", terms.cutoffAt())
                .addValue("price", terms.unitPriceFen()).addValue("qty", terms.remainingQty())
                .addValue("pickup", pickupNote(communityId, terms)).addValue("enabled", terms.enabled());
        UUID offerId = jdbc.queryForList("""
                INSERT INTO board.meal_offer(community_id, post_id, seller_id, service_date, slots, cutoff_at,
                                             unit_price_fen, remaining_qty, pickup_note, enabled)
                VALUES (:community, :post, :seller, :date, %s, :cutoff, :price, :qty, :pickup, :enabled)
                ON CONFLICT (post_id) DO NOTHING RETURNING id
                """.formatted(slots), params, UUID.class).stream().findFirst()
                .orElseThrow(() -> ApiException.conflict("OFFER_ALREADY_EXISTS", "此帖已有报价，请修改原报价。"));
        if (terms.enabled()) offers.syncPostPrice(communityId, offerId);
        return offerId;
    }

    private String pickupNote(UUID communityId, OfferTerms terms) {
        if (terms.pickupCode() != null) {
            return jdbc.queryForList("""
                    SELECT label FROM board.dict_item
                     WHERE community_id=:community AND type='pickup' AND code=:code AND enabled
                     FOR SHARE
                    """, Map.of("community", communityId, "code", terms.pickupCode()), String.class)
                    .stream().findFirst().orElseThrow(() -> ApiException.status(422, "PICKUP_UNAVAILABLE",
                            "该取餐点已停用或不可用，请重新选择。"));
        }
        if (terms.pickupNote() == null || terms.pickupNote().isBlank() || terms.pickupNote().length() > 240) {
            throw ApiException.validation();
        }
        return terms.pickupNote().trim();
    }

    private record Schedule(String state, String category, LocalDate serviceDate, List<String> slots,
                            OffsetDateTime cutoff) {}
}
