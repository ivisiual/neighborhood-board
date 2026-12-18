-- Match the resident as well as the community. Keep old keys for compatibility.
-- A mismatch aborts the migration without reassigning or deleting any history.
ALTER TABLE board.chat_conversation
    ADD CONSTRAINT conversation_owner_key UNIQUE (community_id, id, member_id);

ALTER TABLE board.chat_turn
    ADD CONSTRAINT turn_conversation_owner_fk
    FOREIGN KEY (community_id, conversation_id, member_id)
    REFERENCES board.chat_conversation (community_id, id, member_id);

-- MATCH SIMPLE skips manual drafts. V002 requires an agent draft to have a conversation.
ALTER TABLE board.order_draft
    ADD CONSTRAINT draft_conversation_owner_fk
    FOREIGN KEY (community_id, conversation_id, buyer_id)
    REFERENCES board.chat_conversation (community_id, id, member_id);

-- Seller order history uses (submitted_at, id) as a descending cursor.
CREATE INDEX order_seller_recent ON board.meal_order (community_id, seller_id, submitted_at DESC, id DESC);
