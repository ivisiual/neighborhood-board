package com.neighborhood.board.api;

import java.util.List;

public record OrderPageResponse(List<OrderResponse> items, String nextCursor) {
}
