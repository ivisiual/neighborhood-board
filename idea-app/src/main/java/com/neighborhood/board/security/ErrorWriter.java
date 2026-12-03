package com.neighborhood.board.security;

import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.http.HttpHeaders;

import java.io.IOException;
import java.nio.charset.StandardCharsets;

public final class ErrorWriter {

    private ErrorWriter() {
    }

    public static void write(HttpServletResponse response, ApiException ex) throws IOException {
        if (ex.retryAfterSeconds() != null) {
            response.setHeader(HttpHeaders.RETRY_AFTER, Integer.toString(ex.retryAfterSeconds()));
        }
        write(response, ex.status(), ex.code(), ex.getMessage());
    }

    public static void write(HttpServletResponse response, int status, String code, String message) throws IOException {
        String traceId = MDC.get("traceId");
        if (traceId == null || traceId.isBlank()) {
            traceId = "missing-trace";
        }
        response.setStatus(status);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.setContentType("application/json");
        byte[] body = ("{\"code\":\"" + escape(code) + "\",\"message\":\"" + escape(message)
                + "\",\"traceId\":\"" + escape(traceId) + "\"}").getBytes(StandardCharsets.UTF_8);
        response.setContentLength(body.length);
        response.getOutputStream().write(body);
    }

    private static String escape(String value) {
        return value.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
