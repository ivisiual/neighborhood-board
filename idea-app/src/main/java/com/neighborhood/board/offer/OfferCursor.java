package com.neighborhood.board.offer;

import com.neighborhood.board.security.ApiException;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.Base64;
import java.util.UUID;

public record OfferCursor(LocalDate serviceDate, OffsetDateTime cutoffAt, UUID offerId) {

    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    public static String encode(LocalDate serviceDate, OffsetDateTime cutoffAt, UUID offerId,
                                UUID communityId, String serviceDateFilter, String slot, String query) {
        String raw = String.join("\n",
                "v1",
                serviceDate.toString(),
                cutoffAt.toInstant().toString(),
                offerId.toString(),
                communityId.toString(),
                blank(serviceDateFilter),
                blank(slot),
                pack(query));
        return Base64.getUrlEncoder().withoutPadding().encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    public static OfferCursor decode(String cursor, UUID communityId, String serviceDate, String slot, String query) {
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
        if (parts.length != 8
                || !"v1".equals(parts[0])
                || !communityId.toString().equals(parts[4])
                || !blank(serviceDate).equals(parts[5])
                || !blank(slot).equals(parts[6])
                || !blank(query).equals(unpack(parts[7]))) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        try {
            return new OfferCursor(
                    LocalDate.parse(parts[1]),
                    OffsetDateTime.ofInstant(Instant.parse(parts[2]), SHANGHAI),
                    UUID.fromString(parts[3]));
        } catch (RuntimeException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }

    private static String blank(String value) {
        return value == null ? "" : value;
    }

    /** 搜索词可以包含换行，单独编码后才不会被字段分隔符拆开。 */
    private static String pack(String value) {
        String text = blank(value);
        if (text.isEmpty()) {
            return "";
        }
        return Base64.getUrlEncoder().withoutPadding().encodeToString(text.getBytes(StandardCharsets.UTF_8));
    }

    private static String unpack(String value) {
        if (value == null || value.isEmpty()) {
            return "";
        }
        try {
            return new String(Base64.getUrlDecoder().decode(value), StandardCharsets.UTF_8);
        } catch (IllegalArgumentException ex) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
    }
}
