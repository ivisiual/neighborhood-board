package com.neighborhood.board.community;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

public final class Memberships {

    private Memberships() {
    }

    public static List<String> allowedActions(String status, Set<String> enabledFlags) {
        if (!"approved".equals(status)) {
            return "new".equals(status) || "rejected".equals(status) ? List.of("membership.apply") : List.of();
        }
        var actions = new ArrayList<>(List.of("offers.read"));
        if (enabledFlags.contains("booking")) actions.add("drafts.create");
        if (enabledFlags.contains("assistant")) actions.add("chat.send");
        return List.copyOf(actions);
    }
}
