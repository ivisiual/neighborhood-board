package com.neighborhood.board.api;

import jakarta.validation.constraints.NotNull;

public record DevSessionInput(@NotNull Persona persona) {

    public enum Persona {
        approved,
        seller,
        pending,
        revoked,
        other
    }
}
