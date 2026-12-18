-- Resident chat binding, per-message payload locks, and the shared per-minute quota.
-- Agent drafts point at a conversation Java created. Manual drafts keep conversation_id null.

CREATE TABLE board.chat_conversation (
    id uuid PRIMARY KEY,
    community_id uuid NOT NULL,
    member_id uuid NOT NULL,
    created_at timestamptz NOT NULL,
    FOREIGN KEY (community_id, member_id) REFERENCES board.member (community_id, id),
    UNIQUE (community_id, id)
);

CREATE TABLE board.chat_turn (
    community_id uuid NOT NULL,
    member_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    message_id uuid NOT NULL,
    payload_hash bytea NOT NULL CHECK (octet_length(payload_hash) = 32),
    opened boolean NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (community_id, conversation_id, message_id),
    FOREIGN KEY (community_id, conversation_id) REFERENCES board.chat_conversation (community_id, id),
    FOREIGN KEY (community_id, member_id) REFERENCES board.member (community_id, id)
);

-- The first message that omits conversationId is retried back to the conversation Java assigned.
CREATE UNIQUE INDEX chat_opening_message
    ON board.chat_turn (community_id, member_id, message_id)
    WHERE opened;

CREATE TABLE board.chat_rate (
    community_id uuid NOT NULL,
    member_id uuid NOT NULL,
    minute_epoch bigint NOT NULL,
    used integer NOT NULL CHECK (used >= 0),
    PRIMARY KEY (community_id, member_id),
    FOREIGN KEY (community_id, member_id) REFERENCES board.member (community_id, id)
);

-- Index draft_agent_conversation already occupies that name. Null conversation_id skips this FK.
ALTER TABLE board.order_draft
    ADD CONSTRAINT draft_conversation_fk
    FOREIGN KEY (community_id, conversation_id)
    REFERENCES board.chat_conversation (community_id, id);
