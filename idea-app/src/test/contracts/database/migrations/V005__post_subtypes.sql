-- Keep historical and unspecified subtypes NULL. Meal classification uses post.slots.
ALTER TABLE board.post
    ADD COLUMN subtype varchar(24),
    ADD CONSTRAINT post_subtype_category CHECK (
        subtype IS NULL
        OR (category = 'idle' AND subtype IN ('furniture','digital','kids','books','daily','other'))
        OR (category = 'sams' AND subtype IN ('food','daily','other'))
    );

CREATE INDEX post_subtype_feed ON board.post
    (community_id, category, subtype, pinned_at DESC NULLS LAST, created_at DESC, id DESC)
    WHERE state = 'open';
