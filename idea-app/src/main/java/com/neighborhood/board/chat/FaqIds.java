package com.neighborhood.board.chat;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.UUID;

/** UUIDv5 for one FAQ outcome. Java's {@code UUID.nameUUIDFromBytes} is version 3 and must not be used. */
public final class FaqIds {

    public static final UUID NAMESPACE = UUID.fromString("bfb72e31-692b-5a21-9d02-d6de7f248943");

    private FaqIds() {
    }

    public static UUID businessKey(UUID communityId, UUID memberId, UUID conversationId, UUID messageId) {
        String name = (communityId + "/" + memberId + "/" + conversationId + "/" + messageId).toLowerCase();
        return version5(NAMESPACE, name);
    }

    static UUID version5(UUID namespace, String name) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-1");
            digest.update(bytes(namespace));
            digest.update(name.getBytes(StandardCharsets.UTF_8));
            byte[] hash = digest.digest();
            hash[6] = (byte) ((hash[6] & 0x0f) | 0x50);
            hash[8] = (byte) ((hash[8] & 0x3f) | 0x80);
            ByteBuffer buffer = ByteBuffer.wrap(hash);
            return new UUID(buffer.getLong(), buffer.getLong());
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static byte[] bytes(UUID uuid) {
        byte[] out = new byte[16];
        ByteBuffer.wrap(out).putLong(uuid.getMostSignificantBits()).putLong(uuid.getLeastSignificantBits());
        return out;
    }
}
