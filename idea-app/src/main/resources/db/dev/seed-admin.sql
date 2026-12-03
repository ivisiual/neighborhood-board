-- Optional B03 login/role fixtures. Provide an encoded password hash via a
-- session setting using a locally generated disposable password, never a production secret.
BEGIN;
DO $$
DECLARE
    prefix constant text := '00000000-0000-4000-8000-';
    encoded text := nullif(current_setting('board.demo_password_hash',true),'');
    row_data record;
BEGIN
    IF current_setting('board.seed_mode',true) IS DISTINCT FROM 'development' THEN
        RAISE EXCEPTION 'development seed requires board.seed_mode=development';
    END IF;
    IF encoded IS NULL THEN RAISE EXCEPTION 'set board.demo_password_hash using the application password encoder'; END IF;
    FOR row_data IN SELECT * FROM (VALUES (106,'super'),(107,'ops'),(108,'viewer')) AS a(n,role_code) LOOP
        INSERT INTO board.admin_account(id,community_id,member_id,login_name,display_name,password_hash,role)
        SELECT (prefix||lpad((row_data.n+600)::text,12,'0'))::uuid,community_id,id,'demo-'||row_data.role_code,
               nickname,encoded,row_data.role_code FROM board.member WHERE id=(prefix||lpad(row_data.n::text,12,'0'))::uuid
        ON CONFLICT(id) DO NOTHING;
        IF NOT EXISTS(SELECT 1 FROM board.admin_account WHERE id=(prefix||lpad((row_data.n+600)::text,12,'0'))::uuid) THEN
            RAISE EXCEPTION 'run dev/seed.sql first';
        END IF;
    END LOOP;
    INSERT INTO board.dict_item(community_id,type,code,label,sort_order) VALUES
       ((prefix||'000000000001')::uuid,'reason','PRIVATE_INFO','涉及个人隐私',10),
       ((prefix||'000000000001')::uuid,'pickup','NORTH_GATE','北门取餐台',10)
    ON CONFLICT(community_id,type,code) DO NOTHING;
END $$;
COMMIT;
