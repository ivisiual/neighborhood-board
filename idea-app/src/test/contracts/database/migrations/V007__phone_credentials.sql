-- A verified phone is provisioned out of band, never inferred from a login request.
CREATE TABLE board.phone_credential (
    identity_id uuid PRIMARY KEY REFERENCES board.wx_identity(id),
    phone_hmac bytea NOT NULL UNIQUE CHECK (octet_length(phone_hmac) = 32),
    password_hash varchar(60) NOT NULL CHECK (length(password_hash) = 60 AND left(password_hash, 2) = '$2'),
    is_demo boolean NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT now()
);

-- Old sessions retain their privileges, but do not prove password authentication.
ALTER TABLE board.member_session ADD COLUMN auth_method varchar(12) NOT NULL DEFAULT 'standard'
    CHECK (auth_method IN ('standard','phone','phone_demo'));
ALTER TABLE board.member_session ADD CONSTRAINT phone_session_member
    CHECK (auth_method = 'standard' OR member_id IS NOT NULL);
CREATE INDEX member_session_active_identity ON board.member_session(identity_id) WHERE revoked_at IS NULL;

-- One short-lived, pseudonymous counter per source or subject, shared across JVMs.
CREATE TABLE board.phone_auth_rate (
    bucket bytea PRIMARY KEY CHECK (octet_length(bucket) = 32),
    until_at timestamptz NOT NULL,
    used smallint NOT NULL CHECK (used > 0)
);
CREATE INDEX phone_auth_rate_expiry ON board.phone_auth_rate(until_at);
