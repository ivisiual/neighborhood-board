CREATE TABLE board.admin_account (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    member_id uuid NOT NULL,
    login_name varchar(80) NOT NULL CHECK (login_name=lower(login_name)),
    display_name varchar(80) NOT NULL,
    password_hash text NOT NULL,
    role varchar(8) NOT NULL CHECK (role IN ('super','ops','viewer')),
    enabled boolean NOT NULL DEFAULT true,
    auth_version bigint NOT NULL DEFAULT 1 CHECK (auth_version>0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id,member_id) REFERENCES board.member(community_id,id),
    UNIQUE (community_id,member_id),
    UNIQUE (community_id,login_name),
    UNIQUE (community_id,id)
);
ALTER TABLE board.order_action ADD FOREIGN KEY (community_id,admin_actor_id)
    REFERENCES board.admin_account(community_id,id);

CREATE TABLE board.admin_session (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    account_id uuid NOT NULL,
    token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash)=32),
    csrf_hash bytea NOT NULL CHECK (octet_length(csrf_hash)=32),
    auth_version bigint NOT NULL CHECK (auth_version>0),
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at>issued_at),
    FOREIGN KEY (community_id,account_id) REFERENCES board.admin_account(community_id,id)
);
CREATE INDEX admin_sessions_by_account ON board.admin_session (account_id) WHERE revoked_at IS NULL;

ALTER TABLE board.feature_flag ADD FOREIGN KEY (community_id,updated_by)
    REFERENCES board.admin_account(community_id,id);

CREATE TABLE board.dict_item (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL REFERENCES board.community(id),
    type varchar(12) NOT NULL CHECK (type IN ('reason','pickup')),
    code varchar(64) NOT NULL CHECK (code ~ '^[A-Z][A-Z0-9_]*$'),
    label varchar(160) NOT NULL,
    sort_order integer NOT NULL DEFAULT 0,
    enabled boolean NOT NULL DEFAULT true,
    version bigint NOT NULL DEFAULT 1 CHECK (version>0),
    updated_by uuid,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id,updated_by) REFERENCES board.admin_account(community_id,id),
    UNIQUE (community_id,type,code)
);
CREATE FUNCTION board.keep_dict_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id,NEW.community_id,NEW.type,NEW.code) IS DISTINCT FROM ROW(OLD.id,OLD.community_id,OLD.type,OLD.code) THEN
        RAISE EXCEPTION 'dictionary identity is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dict_identity BEFORE UPDATE ON board.dict_item FOR EACH ROW EXECUTE FUNCTION board.keep_dict_identity();

CREATE TABLE board.knowledge_doc (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL REFERENCES board.community(id),
    audience varchar(16) NOT NULL DEFAULT 'resident' CHECK (audience IN ('resident','staff')),
    published_version integer,
    withdrawn_at timestamptz,
    version bigint NOT NULL DEFAULT 1 CHECK (version>0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (withdrawn_at IS NULL OR published_version IS NULL),
    UNIQUE (community_id,id)
);
CREATE TABLE board.knowledge_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    doc_id uuid NOT NULL,
    version integer NOT NULL CHECK (version>0),
    title varchar(160) NOT NULL,
    body text NOT NULL,
    index_state varchar(10) NOT NULL DEFAULT 'draft' CHECK (index_state IN ('draft','queued','indexing','ready','failed')),
    -- Only a ready version may become a published pointer, checked by composite FK below.
    is_ready boolean GENERATED ALWAYS AS (index_state='ready') STORED,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id,doc_id) REFERENCES board.knowledge_doc(community_id,id),
    UNIQUE (community_id,doc_id,version),
    UNIQUE (community_id,doc_id,version,is_ready)
);
ALTER TABLE board.knowledge_doc ADD COLUMN requires_ready boolean NOT NULL DEFAULT true CHECK (requires_ready);
ALTER TABLE board.knowledge_doc ADD FOREIGN KEY (community_id,id,published_version,requires_ready)
    REFERENCES board.knowledge_version(community_id,doc_id,version,is_ready);
CREATE INDEX knowledge_index_queue ON board.knowledge_version(updated_at,id) WHERE index_state IN ('queued','indexing');

CREATE TABLE board.knowledge_chunk (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    doc_id uuid NOT NULL,
    version integer NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal>=0),
    section varchar(240) NOT NULL,
    anchor varchar(160) NOT NULL,
    content text NOT NULL,
    FOREIGN KEY (community_id,doc_id,version) REFERENCES board.knowledge_version(community_id,doc_id,version),
    UNIQUE (community_id,doc_id,version,ordinal),
    UNIQUE (community_id,id)
);
CREATE TABLE board.admin_audit (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    action varchar(64) NOT NULL,
    object_type varchar(40) NOT NULL,
    object_id text NOT NULL,
    request_key varchar(128) NOT NULL,
    trace_id varchar(96) NOT NULL,
    before_summary jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(before_summary)='object'),
    after_summary jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(after_summary)='object'),
    reason varchar(240) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (community_id,actor_id) REFERENCES board.admin_account(community_id,id),
    UNIQUE (community_id,actor_id,action,request_key)
);
CREATE INDEX audit_object ON board.admin_audit (community_id,object_type,object_id,created_at DESC,id DESC);
CREATE INDEX audit_recent ON board.admin_audit (community_id,created_at DESC,id DESC);
