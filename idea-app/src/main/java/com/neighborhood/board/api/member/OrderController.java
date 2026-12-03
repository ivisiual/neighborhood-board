package com.neighborhood.board.api.member;

import com.neighborhood.board.api.CreateDraftRequest;
import com.neighborhood.board.api.DraftResponse;
import com.neighborhood.board.api.OrderDetailResponse;
import com.neighborhood.board.api.OrderPageResponse;
import com.neighborhood.board.api.OrderResponse;
import com.neighborhood.board.order.OrderService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class OrderController {

    private final OrderService orders;

    public OrderController(OrderService orders) {
        this.orders = orders;
    }

    @Operation(operationId = "createOrderDraft")
    @PostMapping(value = "/api/v1/order-drafts", produces = MediaType.APPLICATION_JSON_VALUE)
    public DraftResponse create(@RequestHeader("Idempotency-Key") String requestKey,
                                @RequestBody CreateDraftRequest body,
                                @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.create(memberId(principal), requestKey, body);
    }

    @Operation(operationId = "confirmOrderDraft")
    @PostMapping(value = "/api/v1/order-drafts/{id}/confirm", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderResponse confirm(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                 @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.confirm(memberId(principal), id, requestKey);
    }

    @Operation(operationId = "listMyOrders")
    @GetMapping(value = "/api/v1/orders", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderPageResponse listMine(@RequestParam(required = false) String draftId,
                                      @RequestParam(required = false) String status,
                                      @RequestParam(required = false) String cursor,
                                      @RequestParam(required = false) Integer limit,
                                      @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.listMine(memberId(principal), draftId, status, cursor, limit);
    }

    @Operation(operationId = "getMyOrder")
    @GetMapping(value = "/api/v1/orders/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderDetailResponse detail(@PathVariable UUID id, @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.detail(memberId(principal), id);
    }

    @Operation(operationId = "listSellerOrders")
    @GetMapping(value = "/api/v1/seller/orders", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderPageResponse listSeller(@RequestParam(required = false) String offerId,
                                        @RequestParam(required = false) String status,
                                        @RequestParam(required = false) String cursor,
                                        @RequestParam(required = false) Integer limit,
                                        @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.listForSeller(memberId(principal), offerId, status, cursor, limit);
    }

    @Operation(operationId = "cancelOrder")
    @PostMapping(value = "/api/v1/orders/{id}/cancel", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderResponse cancel(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.cancel(memberId(principal), id, requestKey);
    }

    @Operation(operationId = "completeOrder")
    @PostMapping(value = "/api/v1/orders/{id}/complete", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderResponse complete(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                  @AuthenticationPrincipal MemberPrincipal principal) {
        return orders.complete(memberId(principal), id, requestKey);
    }

    private static UUID memberId(MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return principal.memberId();
    }
}
