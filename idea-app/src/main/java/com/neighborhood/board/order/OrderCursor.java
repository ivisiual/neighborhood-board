package com.neighborhood.board.order;

import com.neighborhood.board.security.ApiException;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.Base64;
import java.util.UUID;

public record OrderCursor(OffsetDateTime submittedAt, UUID orderId) {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    public static String encode(OffsetDateTime submittedAt, UUID orderId, UUID communityId,
                                String audience, String status, String filter) {
        String raw = String.join("\n",
                "v1",
                submittedAt.toInstant().toString(),
                orderId.toString(),
                communityId.toString(),
                audience,
                status == null ? "" : status,
                filter == null ? "" : filter);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    public static OrderCursor decode(String cursor, UUID communityId, String audience, String status, String filter) {
        if (cursor == null || cursor.isBlank() || cursor.length() > 1024) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        final String raw;
        try {
            raw = new String(Base64.getUrlDecoder().decode(cursor), StandardCharsets.UTF_8);
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        String[] parts = raw.split("\n", -1);
        if (parts.length != 7
                || !"v1".equals(parts[0])
                || !communityId.toString().equals(parts[3])
                || !audience.equals(parts[4])
                || !blank(status).equals(parts[5])
                || !blank(filter).equals(parts[6])) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        try {
            return new OrderCursor(
                    OffsetDateTime.ofInstant(Instant.parse(parts[1]), SHANGHAI),
                    UUID.fromString(parts[2]));
        } catch (RuntimeException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String blank(String value) {
        return value == null ? "" : value;
    }
}
