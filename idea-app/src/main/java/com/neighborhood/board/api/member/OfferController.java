package com.neighborhood.board.api.member;

import com.neighborhood.board.api.EditTermsRequest;
import com.neighborhood.board.api.OfferPageResponse;
import com.neighborhood.board.api.OfferResponse;
import com.neighborhood.board.offer.OfferService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class OfferController {

    private final OfferService offers;

    public OfferController(OfferService offers) {
        this.offers = offers;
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
