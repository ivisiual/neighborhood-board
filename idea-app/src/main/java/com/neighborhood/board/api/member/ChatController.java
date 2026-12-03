package com.neighborhood.board.api.member;

import com.neighborhood.board.chat.ChatService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

import java.util.UUID;

@RestController
public class ChatController {

    private final ChatService chats;

    public ChatController(ChatService chats) {
        this.chats = chats;
    }

    @Operation(operationId = "sendChatMessage")
    @PostMapping(value = "/api/v1/chat/messages", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.APPLICATION_JSON_VALUE)
    public JsonNode send(@RequestBody JsonNode body, @AuthenticationPrincipal MemberPrincipal principal) {
        return chats.send(memberId(principal), body);
    }

    private static UUID memberId(MemberPrincipal principal) {
        if (principal == null) {
            throw ApiException.unauthorized();
        }
        return principal.memberId();
    }
}
