package com.neighborhood.board.api.member;

import com.neighborhood.board.api.EditTermsRequest;
import com.neighborhood.board.api.OfferPageResponse;
import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.offer.OfferService;
import com.neighborhood.board.offer.MenuHistory;
import com.neighborhood.board.offer.MealOfferWriter;
import com.neighborhood.board.post.PostWrite.OfferTerms;
import jakarta.validation.Valid;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class OfferController {

    private final OfferService offers;

    private final MealOfferWriter writer;

    private final MenuHistory history;

    public OfferController(OfferService offers, MealOfferWriter writer, MenuHistory history) {
        this.offers = offers;
        this.writer = writer;
        this.history = history;
    }

    @Operation(operationId = "dailyMealRankings", summary = "本小区按上海下单日和餐次统计的前三道餐食")
    @GetMapping(value = "/api/v1/meal-rankings", produces = MediaType.APPLICATION_JSON_VALUE)
    public MenuHistory.DailyRanking daily(@RequestParam(required = false) String date,
                                         @RequestParam(required = false) String slot,
                                         @AuthenticationPrincipal MemberPrincipal principal) {
        return history.daily(principal, date, slot);
    }

    @Operation(operationId = "enableExistingMealOffer")
    @PostMapping(value = "/api/v1/posts/{id}/offer", produces = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public OfferResponse open(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String key,
                              @Valid @RequestBody OfferTerms terms, @AuthenticationPrincipal MemberPrincipal principal) {
        return writer.open(principal, id, terms, key);
    }

    @GetMapping(value = "/api/v1/offers", produces = MediaType.APPLICATION_JSON_VALUE)
    public OfferPageResponse list(
            @RequestParam(required = false) String serviceDate,
            @RequestParam(required = false) String slot,
            @RequestParam(name = "q", required = false) String query,
            @RequestParam(required = false) String cursor,
            @RequestParam(required = false) Integer limit,
            @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return offers.list(principal.memberId(), serviceDate, slot, query, cursor, limit);
    }

    @Operation(operationId = "getOffer")
    @GetMapping(value = "/api/v1/offers/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public OfferResponse get(@PathVariable UUID id, @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return offers.get(principal.memberId(), id);
    }

    @Operation(operationId = "editOfferTerms")
    @PatchMapping(value = "/api/v1/offers/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public OfferResponse edit(@PathVariable UUID id, @RequestBody EditTermsRequest body,
                              @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return offers.edit(principal.memberId(), id, body);
    }
}
