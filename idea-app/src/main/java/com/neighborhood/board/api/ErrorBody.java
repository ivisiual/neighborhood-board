package com.neighborhood.board.api;

public record ErrorBody(String code, String message, String traceId) {
}
