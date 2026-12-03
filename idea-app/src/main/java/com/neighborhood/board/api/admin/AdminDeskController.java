package com.neighborhood.board.api.admin;

import com.neighborhood.board.admin.AdminModels.AccountPatch;
import com.neighborhood.board.admin.AdminModels.AdminAccount;
import com.neighborhood.board.admin.AdminModels.CommentDetail;
import com.neighborhood.board.admin.AdminModels.CommentView;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminModels.MemberReview;
import com.neighborhood.board.admin.AdminModels.MemberView;
import com.neighborhood.board.admin.AdminModels.ModerateRequest;
import com.neighborhood.board.admin.AdminModels.PinRequest;
import com.neighborhood.board.admin.AdminModels.PostDetail;
import com.neighborhood.board.admin.AdminModels.PostView;
import com.neighborhood.board.admin.AdminModels.PresetRole;
import com.neighborhood.board.admin.AdminModels.VersionRequest;
import com.neighborhood.board.admin.AdminService;
import com.neighborhood.board.api.OrderDetailResponse;
import com.neighborhood.board.api.OrderPageResponse;
import com.neighborhood.board.api.OrderResponse;
import com.neighborhood.board.security.AdminPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.validation.Valid;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class AdminDeskController {

    private final AdminService admins;

    public AdminDeskController(AdminService admins) {
        this.admins = admins;
    }

    @Operation(operationId = "listAdminAccounts")
    @GetMapping(value = "/api/v1/admin/accounts", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<AdminAccount> accounts(@RequestParam(name = "q", required = false) String query,
                                           @RequestParam(required = false) String role,
                                           @RequestParam(required = false) Boolean enabled,
                                           @RequestParam(required = false) String cursor,
                                           @RequestParam(required = false) Integer limit,
                                           @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.accounts(AdminHttp.actor(principal), role, enabled, query, cursor, limit);
    }

    @Operation(operationId = "changeAdminAccount")
    @PatchMapping(value = "/api/v1/admin/accounts/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public AdminAccount changeAccount(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                      @Valid @RequestBody AccountPatch body,
                                      @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.changeAccount(AdminHttp.actor(principal), id, body, requestKey);
    }

    @Operation(operationId = "listPresetRoles")
    @GetMapping(value = "/api/v1/admin/roles", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<PresetRole> roles(@RequestParam(required = false) String cursor,
                                      @RequestParam(required = false) Integer limit,
                                      @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.roles(AdminHttp.actor(principal), cursor, limit);
    }

    @Operation(operationId = "listAdminOrders")
    @GetMapping(value = "/api/v1/admin/orders", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderPageResponse orders(@RequestParam(required = false) String orderId,
                                    @RequestParam(name = "q", required = false) String query,
                                    @RequestParam(required = false) String status,
                                    @RequestParam(required = false) String source,
                                    @RequestParam(required = false) String from,
                                    @RequestParam(required = false) String to,
                                    @RequestParam(required = false) String cursor,
                                    @RequestParam(required = false) Integer limit,
                                    @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.orders(AdminHttp.actor(principal), orderId, query, status, source, from, to, cursor, limit);
    }

    @Operation(operationId = "getAdminOrder")
    @GetMapping(value = "/api/v1/admin/orders/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderDetailResponse order(@PathVariable UUID id, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.order(AdminHttp.actor(principal), id);
    }

    @Operation(operationId = "completeAdminOrder")
    @PostMapping(value = "/api/v1/admin/orders/{id}/complete", produces = MediaType.APPLICATION_JSON_VALUE)
    public OrderResponse complete(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                  @Valid @RequestBody VersionRequest body,
                                  @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.completeOrder(AdminHttp.actor(principal), id, body.version(), requestKey);
    }

    @Operation(operationId = "listAdminMembers")
    @GetMapping(value = "/api/v1/admin/members", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<MemberView> members(@RequestParam(name = "q", required = false) String query,
                                        @RequestParam(required = false) String status,
                                        @RequestParam(required = false) String cursor,
                                        @RequestParam(required = false) Integer limit,
                                        @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.members(AdminHttp.actor(principal), query, status, cursor, limit);
    }

    @Operation(operationId = "getAdminMember")
    @GetMapping(value = "/api/v1/admin/members/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public MemberView member(@PathVariable UUID id, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.member(AdminHttp.actor(principal), id);
    }

    @Operation(operationId = "reviewMember")
    @PostMapping(value = "/api/v1/admin/members/{id}/review", produces = MediaType.APPLICATION_JSON_VALUE)
    public MemberView review(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                             @Valid @RequestBody MemberReview body,
                             @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.review(AdminHttp.actor(principal), id, body, requestKey);
    }

    @Operation(operationId = "listAdminPosts")
    @GetMapping(value = "/api/v1/admin/posts", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<PostView> posts(@RequestParam(required = false) String category,
                                    @RequestParam(required = false) String state,
                                    @RequestParam(name = "q", required = false) String query,
                                    @RequestParam(required = false) String cursor,
                                    @RequestParam(required = false) Integer limit,
                                    @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.posts(AdminHttp.actor(principal), category, state, query, cursor, limit);
    }

    @Operation(operationId = "getAdminPost")
    @GetMapping(value = "/api/v1/admin/posts/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public PostDetail post(@PathVariable UUID id, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.post(AdminHttp.actor(principal), id);
    }

    @Operation(operationId = "setPostPinned")
    @PostMapping(value = "/api/v1/admin/posts/{id}/pin", produces = MediaType.APPLICATION_JSON_VALUE)
    public PostView pin(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                        @Valid @RequestBody PinRequest body, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.pin(AdminHttp.actor(principal), id, body, requestKey);
    }

    @Operation(operationId = "hidePost")
    @PostMapping(value = "/api/v1/admin/posts/{id}/hide", produces = MediaType.APPLICATION_JSON_VALUE)
    public PostView hidePost(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                             @Valid @RequestBody ModerateRequest body,
                             @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.hidePost(AdminHttp.actor(principal), id, body, requestKey);
    }

    @Operation(operationId = "listAdminComments")
    @GetMapping(value = "/api/v1/admin/comments", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<CommentView> comments(@RequestParam(required = false) String postId,
                                          @RequestParam(required = false) Boolean hidden,
                                          @RequestParam(name = "q", required = false) String query,
                                          @RequestParam(required = false) String cursor,
                                          @RequestParam(required = false) Integer limit,
                                          @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.comments(AdminHttp.actor(principal), postId, hidden, query, cursor, limit);
    }

    @Operation(operationId = "getAdminComment")
    @GetMapping(value = "/api/v1/admin/comments/{id}", produces = MediaType.APPLICATION_JSON_VALUE)
    public CommentDetail comment(@PathVariable UUID id, @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.comment(AdminHttp.actor(principal), id);
    }

    @Operation(operationId = "hideComment")
    @PostMapping(value = "/api/v1/admin/comments/{id}/hide", produces = MediaType.APPLICATION_JSON_VALUE)
    public CommentView hideComment(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String requestKey,
                                   @Valid @RequestBody ModerateRequest body,
                                   @AuthenticationPrincipal AdminPrincipal principal) {
        return admins.hideComment(AdminHttp.actor(principal), id, body, requestKey);
    }
}
