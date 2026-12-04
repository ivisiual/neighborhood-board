package com.neighborhood.board.api.member;

import com.neighborhood.board.admin.AdminModels.CommentView;
import com.neighborhood.board.admin.AdminModels.CommentDetail;
import com.neighborhood.board.admin.AdminModels.ItemPage;
import com.neighborhood.board.comment.ResidentComments;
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
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
@RequestMapping(value = "/api/v1", produces = MediaType.APPLICATION_JSON_VALUE)
public class ResidentCommentController {
    private final ResidentComments comments;

    public ResidentCommentController(ResidentComments comments) {
        this.comments = comments;
    }

    @Operation(operationId = "listPostComments")
    @GetMapping("/posts/{id}/comments")
    public ItemPage<CommentView> list(@PathVariable UUID id, @RequestParam(required = false) String cursor,
                                       @RequestParam(defaultValue = "20") int limit,
                                       @AuthenticationPrincipal MemberPrincipal principal) {
        return comments.list(principal, id, cursor, limit);
    }

    @Operation(operationId = "getComment")
    @GetMapping("/comments/{id}")
    public CommentDetail detail(@PathVariable UUID id, @AuthenticationPrincipal MemberPrincipal principal) {
        return comments.detail(principal, id);
    }

    @Operation(operationId = "createComment")
    @PostMapping("/posts/{id}/comments")
    @ResponseStatus(HttpStatus.CREATED)
    public CommentView create(@PathVariable UUID id, @RequestHeader("Idempotency-Key") String key,
                              @Valid @RequestBody ResidentComments.Input input, @AuthenticationPrincipal MemberPrincipal principal) {
        return comments.create(principal, id, input, key);
    }
}
