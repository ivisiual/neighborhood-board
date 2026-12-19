package com.neighborhood.board.api.internal;

import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.api.CreateDraftRequest;
import com.neighborhood.board.api.DraftResponse;
import com.neighborhood.board.api.OfferPageResponse;
import com.neighborhood.board.api.OrderPageResponse;
import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.offer.MenuHistory;
import com.neighborhood.board.offer.OfferService;
import com.neighborhood.board.order.OrderService;
import com.neighborhood.board.security.ApiException;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class InternalToolController {

    private final OfferService offers;
    private final OrderService orders;
    private final MenuHistory history;

    public InternalToolController(OfferService offers, OrderService orders, MenuHistory history) {
        this.offers = offers;
        this.orders = orders;
        this.history = history;
    }

    @Operation(operationId = "agentListOffers")
    @GetMapping(value = "/internal/tools/offers", produces = MediaType.APPLICATION_JSON_VALUE)
    public OfferPageResponse offers(@RequestParam(required = false) String serviceDate,
                                    @RequestParam(required = false) String slot,
                                    @RequestParam(name = "q", required = false) String query,
                                    @RequestParam(required = false) String cursor,
                                    @RequestParam(required = false) Integer limit,
                                    @AuthenticationPrincipal DelegationActor actor) {
        return offers.list(member(actor), serviceDate, slot, query, cursor, limit);
    }

    @Operation(operationId = "agentListMenuHistory")
    @GetMapping(value = "/internal/tools/menu-history", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<MenuHistory.Meal> menuHistory(@RequestParam(required = false) String serviceDate,
                                                  @RequestParam(required = false) String cursor,
                                                  @RequestParam(defaultValue = "100") int limit,
                                                  @AuthenticationPrincipal DelegationActor actor) {
        return history.list(require(actor), serviceDate, cursor, limit);
    }

    @Operation(operationId = "agentMealPopularity")
    @GetMapping(value = "/internal/tools/meal-popularity", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<MenuHistory.RankedMeal> mealPopularity(@RequestParam(required = false) String fromDate,
                                                           @RequestParam(required = false) String toDate,
                                                           @RequestParam(required = false) String slot,
                                                           @AuthenticationPrincipal DelegationActor actor) {
        return history.popularity(require(actor), fromDate, toDate, slot);
    }

    @Operation(operationId = "agentListMyOrders")
    @GetMapping(value = "/internal/tools/my-orders", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderPageResponse orders(@RequestParam(required = false) String draftId,
                                    @RequestParam(required = false) String status,
                                    @RequestParam(required = false) String cursor,
                                    @RequestParam(required = false) Integer limit,
                                    @AuthenticationPrincipal DelegationActor actor) {
        DelegationActor current = require(actor);
        return orders.listForAgent(current.memberId(), current.conversationId(), draftId, status, cursor, limit);
    }

    @Operation(operationId = "agentCreateDraft")
    @PostMapping(value = "/internal/tools/order-drafts", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.APPLICATION_JSON_VALUE)
    public DraftResponse draft(@RequestHeader("Idempotency-Key") String requestKey,
                               @RequestBody CreateDraftRequest body,
                               @AuthenticationPrincipal DelegationActor actor) {
        DelegationActor current = require(actor);
        return orders.createForAgent(current.memberId(), current.conversationId(), requestKey, body);
    }

    private static DelegationActor require(DelegationActor actor) {
        if (actor == null) {
            throw ApiException.unauthorized();
        }
        return actor;
    }

    private static java.util.UUID member(DelegationActor actor) {
        return require(actor).memberId();
    }
}
