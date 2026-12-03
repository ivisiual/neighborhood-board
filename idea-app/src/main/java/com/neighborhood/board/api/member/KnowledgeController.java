package com.neighborhood.board.api.member;

import com.neighborhood.board.chat.PublishedKnowledgeService;
import com.neighborhood.board.chat.PublishedKnowledgeService.PublishedKnowledge;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
public class KnowledgeController {

    private final PublishedKnowledgeService knowledge;

    public KnowledgeController(PublishedKnowledgeService knowledge) {
        this.knowledge = knowledge;
    }

    @Operation(operationId = "getPublishedRule")
    @GetMapping(value = "/api/v1/knowledge/{id}/versions/{revision}", produces = MediaType.APPLICATION_JSON_VALUE)
    public PublishedKnowledge read(@PathVariable UUID id, @PathVariable long revision,
                                   @AuthenticationPrincipal MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return knowledge.read(principal.memberId(), id, revision);
    }
}
