package com.neighborhood.board.post;

import java.util.Set;

public final class PostSubtypes {
    private static final Set<String> IDLE = Set.of("furniture", "digital", "kids", "books", "daily", "other");
    private static final Set<String> SAMS = Set.of("food", "daily", "other");

    private PostSubtypes() {}

    /** Whether this category permits an explicit, stored subtype. */
    public static boolean accepts(String category, String subtype) {
        if (subtype == null) return false;
        return ("idle".equals(category) && IDLE.contains(subtype)) || ("sams".equals(category) && SAMS.contains(subtype));
    }
}
