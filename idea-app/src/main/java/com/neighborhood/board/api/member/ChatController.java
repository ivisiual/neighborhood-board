package com.neighborhood.board.api.member;

import com.neighborhood.board.chat.ChatService;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import io.swagger.v3.oas.annotations.Operation;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.regex.Pattern;

@RestController
public class ChatController {
    private static final Logger log = LoggerFactory.getLogger(ChatController.class);
    private static final Pattern GRAPHEME = Pattern.compile("\\X");
    private final ChatService chats;
    private final JsonMapper json;

    public ChatController(ChatService chats, JsonMapper json) {
        this.chats = chats;
        this.json = json;
    }

    @Operation(operationId = "sendChatMessage")
    @PostMapping(value = "/api/v1/chat/messages", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.APPLICATION_JSON_VALUE)
    public JsonNode send(@RequestBody JsonNode body, @AuthenticationPrincipal MemberPrincipal principal) {
        return chats.prepare(principal, body).get();
    }

    @Operation(operationId = "streamChatMessage")
    @PostMapping(value = "/api/v1/chat/messages/stream", consumes = MediaType.APPLICATION_JSON_VALUE)
    public void stream(@RequestBody JsonNode body, @AuthenticationPrincipal MemberPrincipal principal,
                       HttpServletResponse response) throws IOException {
        var turn = chats.prepare(principal, body);
        response.setContentType("application/x-ndjson");
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.setHeader("Cache-Control", "no-store, no-transform");
        response.setHeader("X-Accel-Buffering", "no");
        frame(response, Map.of("type", "start"));
        try {
            JsonNode reply = turn.get();
            // The upstream returns a complete card. Only validated public text can become deltas.
            phrases(response, reply.path("text").asString());
            frame(response, Map.of("type", "done", "reply", reply));
        } catch (ApiException ex) {
            frame(response, Map.of("type", "error", "code", ex.code(), "message", ex.getMessage()));
        } catch (RuntimeException ex) {
            log.warn("chat stream failed type={}", ex.getClass().getSimpleName());
            frame(response, Map.of("type", "error", "code", "SERVICE_UNAVAILABLE", "message", "客服暂时不可用，请稍后重试。"));
        }
    }

    private void phrases(HttpServletResponse response, String text) throws IOException {
        var clusters = GRAPHEME.matcher(text);
        int start = 0;
        int count = 0;
        while (clusters.find()) {
            int end = clusters.end();
            if (++count >= 12 || end == text.length() || "，。！？、；：,.!?;\n".indexOf(text.charAt(end - 1)) >= 0) {
                frame(response, Map.of("type", "delta", "text", text.substring(start, end)));
                start = end;
                count = 0;
            }
        }
    }

    private void frame(HttpServletResponse response, Map<String, ?> frame) throws IOException {
        var output = response.getOutputStream();
        output.write(json.writeValueAsBytes(frame));
        output.write('\n');
        response.flushBuffer();
    }
}
