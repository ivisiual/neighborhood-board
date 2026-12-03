package com.neighborhood.board.security;

public final class ApiException extends RuntimeException {

    private final int status;
    private final String code;
    private final Integer retryAfterSeconds;

    private ApiException(int status, String code, String message) {
        this(status, code, message, null);
    }

    private ApiException(int status, String code, String message, Integer retryAfterSeconds) {
        super(message);
        this.status = status;
        this.code = code;
        this.retryAfterSeconds = retryAfterSeconds;
    }

    public int status() {
        return status;
    }

    public String code() {
        return code;
    }

    public Integer retryAfterSeconds() {
        return retryAfterSeconds;
    }

    public static ApiException unauthorized() {
        return new ApiException(401, "UNAUTHENTICATED", "凭据缺失、无效、过期或账号会话失效。");
    }

    public static ApiException forbidden(String code, String message) {
        return new ApiException(403, code, message);
    }

    public static ApiException badRequest(String message) {
        return new ApiException(400, "INVALID_REQUEST", message);
    }

    public static ApiException notFound() {
        return new ApiException(404, "NOT_FOUND", "对象不存在、跨小区或调用人不可见。");
    }

    public static ApiException validation() {
        return new ApiException(422, "VALIDATION_ERROR", "字段、枚举、条件依赖或业务选择无效。");
    }

    public static ApiException conflict(String code, String message) {
        return new ApiException(409, code, message);
    }

    public static ApiException gone(String code, String message) {
        return new ApiException(410, code, message);
    }

    public static ApiException status(int status, String code, String message) {
        return new ApiException(status, code, message);
    }

    public static ApiException rateLimited(int retryAfterSeconds) {
        return new ApiException(429, "RATE_LIMITED", "请求过多，按 Retry-After 秒数等待。", retryAfterSeconds);
    }

    public ApiException withRetryAfter(int seconds) {
        return new ApiException(status, code, getMessage(), seconds);
    }
}
