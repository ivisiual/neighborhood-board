package com.neighborhood.board.community;

import java.util.List;

public final class Memberships {

    private Memberships() {
    }

    public static List<String> allowedActions(String status) {
        return switch (status) {
            case "approved" -> List.of("offers.read", "drafts.create");
            case "new", "rejected" -> List.of("membership.apply");
            default -> List.of();
        };
    }
}
