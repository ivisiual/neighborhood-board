package com.neighborhood.board.api.internal;

import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.chat.DelegationActor;
import com.neighborhood.board.post.AgentPostFeed;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDate;

@RestController
public class InternalPostController {
    private final AgentPostFeed posts;

    public InternalPostController(AgentPostFeed posts) {
        this.posts = posts;
    }

    @Operation(operationId = "agentListVisiblePosts")
    @GetMapping(value = "/internal/tools/posts", produces = MediaType.APPLICATION_JSON_VALUE)
    public ItemPage<AgentPostFeed.Evidence> posts(@AuthenticationPrincipal DelegationActor actor,
            @RequestParam(required = false) String mode,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate sinceDate,
            @RequestParam(required = false) String cursor, @RequestParam(defaultValue = "20") int limit) {
        return posts.list(actor, mode, sinceDate, cursor, limit);
    }
}
