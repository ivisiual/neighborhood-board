package com.neighborhood.board.admin;

import com.neighborhood.board.security.ApiException;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.UUID;

/** 游标绑定小区、列表和筛选。sort 与 id 都不含换行。 */
public record AdminCursor(String sort, String id) {

    public static String encode(String sort, String id, UUID communityId, String list, String filter) {
        String raw = String.join("\n", "v1", sort, id, communityId.toString(), list, filter == null ? "" : filter);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    public static AdminCursor decode(String cursor, UUID communityId, String list, String filter) {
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
        if (parts.length != 6
                || !"v1".equals(parts[0])
                || parts[1].isBlank()
                || parts[2].isBlank()
                || !communityId.toString().equals(parts[3])
                || !list.equals(parts[4])
                || !blank(filter).equals(parts[5])) {
            throw ApiException.badRequest("请求格式、筛选区间或游标无效。");
        }
        return new AdminCursor(parts[1], parts[2]);
    }

    private static String blank(String value) {
        return value == null ? "" : value;
    }
}
