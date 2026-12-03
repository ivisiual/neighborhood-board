package com.neighborhood.board.api;

import java.util.List;

public record OfferPageResponse(List<OfferResponse> items, String nextCursor) {
}
