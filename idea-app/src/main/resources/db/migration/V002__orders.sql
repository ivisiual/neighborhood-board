-- Booking reads and locks the same switch row from the first transaction milestone.
CREATE TABLE board.feature_flag (
    community_id uuid NOT NULL REFERENCES board.community(id),
    code varchar(12) NOT NULL CHECK (code IN ('booking','assistant','comments')),
    enabled boolean NOT NULL,
    version bigint NOT NULL DEFAULT 1 CHECK (version>0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    PRIMARY KEY (community_id,code)
);
-- Backfill existing communities. The trigger supplies the same defaults for new ones.
INSERT INTO board.feature_flag(community_id,code,enabled)
SELECT c.id,f.code,true FROM board.community c CROSS JOIN (VALUES ('booking'),('assistant'),('comments')) f(code);
CREATE FUNCTION board.initialize_feature_flags() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO board.feature_flag(community_id,code,enabled) VALUES
       (NEW.id,'booking',true),(NEW.id,'assistant',true),(NEW.id,'comments',true);
    RETURN NEW;
END $$;
CREATE TRIGGER community_flags AFTER INSERT ON board.community
    FOR EACH ROW EXECUTE FUNCTION board.initialize_feature_flags();

-- A draft quotes one offer. Inventory is shared across that offer's slots.
CREATE TABLE board.order_draft (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    buyer_id uuid NOT NULL,
    offer_id uuid NOT NULL,
    seller_id uuid NOT NULL CHECK (seller_id <> buyer_id),
    title varchar(100) NOT NULL,
    service_date date NOT NULL,
    cutoff_at timestamptz NOT NULL,
    pickup_note varchar(240) NOT NULL,
    slot varchar(8) NOT NULL CHECK (slot IN ('lunch','dinner')),
    qty integer NOT NULL CHECK (qty BETWEEN 1 AND 5),
    unit_price_fen integer NOT NULL CHECK (unit_price_fen >= 0),
    total_fen bigint GENERATED ALWAYS AS (qty::bigint * unit_price_fen) STORED,
    terms_version bigint NOT NULL CHECK (terms_version > 0),
    source varchar(8) NOT NULL CHECK (source IN ('manual','agent')),
    conversation_id uuid,
    CHECK ((source='agent') = (conversation_id IS NOT NULL)),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    request_key varchar(128) NOT NULL CHECK (length(trim(request_key))>0),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash)=32),
    CHECK (created_at < expires_at AND expires_at <= created_at + interval '10 minutes' AND expires_at <= cutoff_at),
    FOREIGN KEY (community_id,buyer_id) REFERENCES board.member(community_id,id),
    FOREIGN KEY (community_id,offer_id,seller_id) REFERENCES board.meal_offer(community_id,id,seller_id),
    UNIQUE (community_id,buyer_id,request_key),
    UNIQUE (community_id,id,buyer_id,offer_id,seller_id)
);
CREATE INDEX draft_agent_conversation ON board.order_draft (community_id,buyer_id,conversation_id,id) WHERE source='agent';
CREATE INDEX draft_cohort ON board.order_draft (community_id,created_at,id);
CREATE INDEX draft_expiry ON board.order_draft (expires_at);

CREATE TABLE board.meal_order (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    draft_id uuid NOT NULL UNIQUE,
    buyer_id uuid NOT NULL,
    seller_id uuid NOT NULL,
    offer_id uuid NOT NULL,
    title varchar(100) NOT NULL,
    service_date date NOT NULL,
    cutoff_at timestamptz NOT NULL,
    pickup_note varchar(240) NOT NULL,
    slot varchar(8) NOT NULL CHECK (slot IN ('lunch','dinner')),
    qty integer NOT NULL CHECK (qty BETWEEN 1 AND 5),
    unit_price_fen integer NOT NULL CHECK (unit_price_fen>=0),
    total_fen bigint GENERATED ALWAYS AS (qty::bigint * unit_price_fen) STORED,
    terms_version bigint NOT NULL CHECK (terms_version>0),
    source varchar(8) NOT NULL CHECK (source IN ('manual','agent')),
    status varchar(12) NOT NULL DEFAULT 'SUBMITTED',
    version bigint NOT NULL DEFAULT 1 CHECK (version>0),
    submitted_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    cancelled_at timestamptz,
    FOREIGN KEY (community_id,draft_id,buyer_id,offer_id,seller_id)
      REFERENCES board.order_draft(community_id,id,buyer_id,offer_id,seller_id),
    UNIQUE (community_id,id),
    CHECK (
        (status='SUBMITTED' AND completed_at IS NULL AND cancelled_at IS NULL) OR
        (status='COMPLETED' AND completed_at IS NOT NULL AND completed_at>=submitted_at AND cancelled_at IS NULL) OR
        (status='CANCELLED' AND cancelled_at IS NOT NULL AND cancelled_at>=submitted_at AND completed_at IS NULL)
    )
);
CREATE INDEX order_buyer_recent ON board.meal_order (community_id,buyer_id,submitted_at DESC,id DESC);
CREATE INDEX order_admin_recent ON board.meal_order (community_id,status,submitted_at DESC,id DESC);
CREATE INDEX order_submitted_cohort ON board.meal_order (community_id,submitted_at,id);

-- Preserve the quoted deal even when the underlying offer changes.
CREATE FUNCTION board.guard_order_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    quote board.order_draft%ROWTYPE;
BEGIN
    IF TG_OP='INSERT' THEN
        SELECT * INTO STRICT quote FROM board.order_draft WHERE id=NEW.draft_id;
        IF NEW.status <> 'SUBMITTED' OR NEW.version<>1 OR
          ROW(NEW.qty,NEW.unit_price_fen,NEW.title,NEW.service_date,NEW.slot,NEW.cutoff_at,NEW.pickup_note,NEW.terms_version,NEW.source)
          IS DISTINCT FROM
          ROW(quote.qty,quote.unit_price_fen,quote.title,quote.service_date,quote.slot,quote.cutoff_at,quote.pickup_note,quote.terms_version,quote.source)
        THEN RAISE EXCEPTION 'order must match quoted draft' USING ERRCODE='23514'; END IF;
    ELSIF OLD.status <> 'SUBMITTED' OR NEW.status NOT IN ('CANCELLED','COMPLETED') OR
          (to_jsonb(OLD) - ARRAY['status','completed_at','cancelled_at','total_fen','version'])
          IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['status','completed_at','cancelled_at','total_fen','version']) THEN
        RAISE EXCEPTION 'invalid order transition or snapshot change' USING ERRCODE='23514';
    END IF;
    IF TG_OP='UPDATE' THEN NEW.version := OLD.version+1; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER order_snapshot BEFORE INSERT OR UPDATE ON board.meal_order
    FOR EACH ROW EXECUTE FUNCTION board.guard_order_snapshot();

CREATE TABLE board.order_action (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    order_id uuid NOT NULL,
    from_status varchar(12),
    to_status varchar(12) NOT NULL,
    member_actor_id uuid,
    admin_actor_id uuid,
    request_key varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(member_actor_id,admin_actor_id)=1),
    CHECK ((from_status IS NULL AND to_status='SUBMITTED') OR
        (from_status IS NOT NULL AND from_status='SUBMITTED' AND to_status IN ('COMPLETED','CANCELLED'))),
    FOREIGN KEY (community_id,order_id) REFERENCES board.meal_order(community_id,id),
    FOREIGN KEY (community_id,member_actor_id) REFERENCES board.member(community_id,id),
    UNIQUE (order_id,to_status)
);
CREATE TABLE board.idempotency_record (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    buyer_id uuid NOT NULL,
    operation varchar(32) NOT NULL,
    request_key varchar(128) NOT NULL CHECK (length(trim(request_key))>0),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash)=32),
    result_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id,buyer_id) REFERENCES board.member(community_id,id),
    UNIQUE (community_id,buyer_id,operation,request_key)
);

CREATE TABLE board.business_event (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL REFERENCES board.community(id),
    name varchar(32) NOT NULL CHECK (name IN
       ('board_view','post_view','agent_open','direct_application','invite_application','post_published',
        'comment_created','faq_answered','faq_unanswered','order_draft_created','order_submitted','order_cancelled','order_completed')),
    schema_version smallint NOT NULL DEFAULT 1 CHECK (schema_version>0),
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    actor_key char(64) NOT NULL CHECK (actor_key ~ '^[a-f0-9]{64}$'),
    source varchar(16) NOT NULL CHECK (source IN ('manual','agent','miniapp','admin','server')),
    trace_id varchar(96) NOT NULL,
    business_key uuid,
    -- Dimension columns are explicit. No raw text or arbitrary payload is stored.
    category varchar(10) CHECK (category IN ('meal','idle','sams')),
    CHECK ((name IN ('board_view','post_view','agent_open')) = (business_key IS NULL)),
    UNIQUE (community_id,name,business_key)
);
CREATE UNIQUE INDEX faq_one_outcome_per_message ON board.business_event (community_id,business_key)
    WHERE name IN ('faq_answered','faq_unanswered');
CREATE INDEX event_day_actor ON board.business_event (community_id,occurred_at,actor_key,name);
