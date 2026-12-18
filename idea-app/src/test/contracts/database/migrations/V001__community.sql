-- PostgreSQL 16+. Flyway normally wraps this file in a transaction.
CREATE SCHEMA IF NOT EXISTS board;

CREATE TABLE board.community (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code varchar(48) NOT NULL UNIQUE,
    name varchar(100) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Identity-level credentials are separate from the community-scoped membership.
CREATE TABLE board.wx_identity (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id varchar(64) NOT NULL,
    openid_hmac char(64) NOT NULL CHECK (openid_hmac ~ '^[a-f0-9]{64}$'),
    openid_encrypted bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (app_id, openid_hmac)
);

CREATE TABLE board.member (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL REFERENCES board.community(id),
    identity_id uuid NOT NULL REFERENCES board.wx_identity(id),
    nickname varchar(64) NOT NULL,
    building varchar(40),
    status varchar(12) NOT NULL CHECK (status IN ('pending','approved','rejected','revoked')),
    source varchar(10) NOT NULL CHECK (source IN ('direct','invite')),
    review_reason varchar(240),
    created_at timestamptz NOT NULL DEFAULT now(),
    reviewed_at timestamptz,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    UNIQUE (community_id, identity_id),
    UNIQUE (community_id, id, identity_id),
    UNIQUE (community_id, id)
);
CREATE INDEX member_review_queue ON board.member (community_id, status, created_at DESC, id);

CREATE TABLE board.member_session (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL REFERENCES board.community(id),
    identity_id uuid NOT NULL REFERENCES board.wx_identity(id),
    member_id uuid,
    token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > issued_at),
    FOREIGN KEY (community_id, member_id, identity_id) REFERENCES board.member(community_id, id, identity_id)
);
CREATE INDEX member_session_expiry ON board.member_session (expires_at);

CREATE TABLE board.post (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    category varchar(10) NOT NULL CHECK (category IN ('idle','meal','sams')),
    title varchar(100) NOT NULL CHECK (length(trim(title)) > 0),
    body text NOT NULL,
    display_price_fen integer CHECK (display_price_fen >= 0),
    service_date date,
    slots text[] NOT NULL DEFAULT '{}',
    cutoff_at timestamptz,
    state varchar(12) NOT NULL DEFAULT 'open' CHECK (state IN ('open','closed','hidden')),
    pinned_at timestamptz,
    hide_reason varchar(240),
    reminder_enabled boolean NOT NULL DEFAULT false,
    request_key varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    FOREIGN KEY (community_id, owner_id) REFERENCES board.member(community_id, id),
    UNIQUE (community_id, id),
    UNIQUE (community_id, id, owner_id),
    UNIQUE (community_id, id, owner_id, category),
    UNIQUE (community_id, id, owner_id, request_key),
    UNIQUE (community_id, owner_id, request_key),
    CHECK (
      (category='meal' AND service_date IS NOT NULL AND cutoff_at IS NOT NULL
       AND slots IN (ARRAY['lunch'],ARRAY['dinner'],ARRAY['lunch','dinner'],ARRAY['dinner','lunch']))
      OR (category='sams' AND cutoff_at IS NOT NULL AND slots='{}' AND service_date IS NULL)
      OR (category='idle' AND slots='{}' AND service_date IS NULL)
    )
);
CREATE INDEX post_board_feed ON board.post
    (community_id, category, pinned_at DESC NULLS LAST, created_at DESC, id) WHERE state='open';

CREATE TABLE board.post_photo (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    post_id uuid,
    sort_index smallint,
    draft_request_key varchar(128) NOT NULL,
    upload_request_key varchar(128) NOT NULL,
    staged_until timestamptz NOT NULL DEFAULT (now() + interval '1 day'),
    object_key text NOT NULL UNIQUE,
    thumbnail_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id, owner_id) REFERENCES board.member(community_id, id),
    FOREIGN KEY (community_id, post_id, owner_id, draft_request_key)
      REFERENCES board.post(community_id, id, owner_id, request_key),
    UNIQUE (community_id,owner_id,draft_request_key,upload_request_key),
    UNIQUE (post_id, sort_index),
    CHECK ((post_id IS NULL AND sort_index IS NULL) OR
           (post_id IS NOT NULL AND sort_index IS NOT NULL AND sort_index BETWEEN 0 AND 8))
);
CREATE INDEX post_photo_pending ON board.post_photo (created_at) WHERE post_id IS NULL;

CREATE TABLE board.comment (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    post_id uuid NOT NULL,
    author_id uuid NOT NULL,
    body text NOT NULL,
    visibility varchar(16) NOT NULL CHECK (visibility IN ('public','anonymous','legacy_private')),
    building varchar(40),
    room varchar(40),
    hidden_at timestamptz,
    hide_reason varchar(240),
    request_key varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    FOREIGN KEY (community_id, post_id) REFERENCES board.post(community_id, id),
    FOREIGN KEY (community_id, author_id) REFERENCES board.member(community_id, id),
    UNIQUE (community_id, post_id, author_id, request_key)
);
CREATE INDEX comment_thread ON board.comment (community_id, post_id, created_at DESC, id) WHERE hidden_at IS NULL;

CREATE TABLE board.meal_offer (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    post_id uuid NOT NULL UNIQUE,
    seller_id uuid NOT NULL,
    -- Composite FK restricts orderable offers to meal posts by this seller.
    post_category varchar(10) NOT NULL DEFAULT 'meal' CHECK (post_category='meal'),
    service_date date NOT NULL,
    slots text[] NOT NULL CHECK (slots IN (ARRAY['lunch'],ARRAY['dinner'],ARRAY['lunch','dinner'],ARRAY['dinner','lunch'])),
    cutoff_at timestamptz NOT NULL,
    unit_price_fen integer NOT NULL CHECK (unit_price_fen >= 0),
    remaining_qty integer NOT NULL CHECK (remaining_qty >= 0),
    terms_version bigint NOT NULL DEFAULT 1 CHECK (terms_version > 0),
    pickup_note varchar(240) NOT NULL CHECK (length(trim(pickup_note))>0),
    enabled boolean NOT NULL DEFAULT false,
    FOREIGN KEY (community_id,post_id,seller_id,post_category)
      REFERENCES board.post(community_id,id,owner_id,category),
    UNIQUE (community_id,id),
    UNIQUE (community_id,id,seller_id),
    CHECK ((cutoff_at AT TIME ZONE 'Asia/Shanghai')::date <= service_date)
);
CREATE INDEX offer_available ON board.meal_offer (community_id, service_date, cutoff_at, id)
    WHERE enabled AND remaining_qty > 0;

-- Reprice/alter terms atomically; stock edits never invalidate a quoted price.
CREATE FUNCTION board.version_offer_terms() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.unit_price_fen,NEW.pickup_note,NEW.service_date,NEW.slots,NEW.cutoff_at)
       IS DISTINCT FROM ROW(OLD.unit_price_fen,OLD.pickup_note,OLD.service_date,OLD.slots,OLD.cutoff_at) THEN
        NEW.terms_version := OLD.terms_version+1;
    ELSE
        NEW.terms_version := OLD.terms_version;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER offer_terms BEFORE UPDATE ON board.meal_offer FOR EACH ROW EXECUTE FUNCTION board.version_offer_terms();
