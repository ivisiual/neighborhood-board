package com.neighborhood.board.api.member;

import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.admin.AdminModels.PostDetail;
import com.neighborhood.board.admin.AdminModels.PostView;
import com.neighborhood.board.post.PostWrite;
import com.neighborhood.board.post.ResidentPosts;
import com.neighborhood.board.post.ResidentPostWrites;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
@RequestMapping(value = "/api/v1/posts", produces = MediaType.APPLICATION_JSON_VALUE)
public class ResidentPostController {
    private final ResidentPosts posts;

    private final ResidentPostWrites writes;

    public ResidentPostController(ResidentPosts posts, ResidentPostWrites writes) {
        this.posts = posts;
        this.writes = writes;
    }

    @PostMapping(consumes = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    @Operation(operationId = "createPost")
    public PostDetail create(@RequestHeader("Idempotency-Key") String key, @Valid @RequestBody PostWrite request,
                             @AuthenticationPrincipal MemberPrincipal principal) {
        return writes.create(principal, request, key);
    }

    @PostMapping(value = "/{id}/close", consumes = MediaType.APPLICATION_JSON_VALUE)
    @Operation(operationId = "closeOwnPost")
    public PostView close(@PathVariable UUID id, @Valid @RequestBody PostWrite.Version request,
                          @AuthenticationPrincipal MemberPrincipal principal) {
        return writes.close(principal, id, request.version());
    }

    @GetMapping
    @Operation(operationId = "listPosts")
    public ItemPage<PostView> list(@RequestParam(required = false) String category,
                                   @RequestParam(defaultValue = "false") boolean mine,
                                   @RequestParam(required = false) Integer minPriceFen,
                                   @RequestParam(required = false) Integer maxPriceFen,
                                   @RequestParam(required = false) String date,
                                   @RequestParam(required = false) String slot,
                                   @RequestParam(required = false) String subtype,
                                   @RequestParam(required = false) String cursor,
                                   @RequestParam(defaultValue = "20") int limit,
                                   @AuthenticationPrincipal MemberPrincipal principal) {
        var filter = new ResidentPosts.Filter(category, minPriceFen, maxPriceFen, date, slot, subtype);
        return posts.list(principal, filter, mine, cursor, limit);
    }

    @GetMapping("/{id}")
    @Operation(operationId = "getPost")
    public PostDetail get(@PathVariable UUID id, @AuthenticationPrincipal MemberPrincipal principal) {
        return posts.detail(principal, id);
    }
}
