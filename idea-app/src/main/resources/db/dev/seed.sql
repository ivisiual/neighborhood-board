-- B01 only; safe to rerun after later migrations. Run on a dedicated dev database.
BEGIN;
DO $$
DECLARE
    at_time timestamptz := coalesce(nullif(current_setting('board.seed_now',true),'')::timestamptz,clock_timestamp());
    prefix constant text := '00000000-0000-4000-8000-';
    row_data record;
    owner_uuid uuid;
    tenant_uuid uuid;
    deadline timestamptz;
    meal_day date;
BEGIN
    IF current_setting('board.seed_mode',true) IS DISTINCT FROM 'development' THEN
        RAISE EXCEPTION 'development seed requires board.seed_mode=development';
    END IF;
    INSERT INTO board.community(id,code,name) VALUES
        ((prefix||'000000000001')::uuid,'D001','梧桐里（演示）'),
        ((prefix||'000000000002')::uuid,'D002','青松苑（隔离对照）')
    ON CONFLICT(id) DO NOTHING;
    FOR row_data IN SELECT * FROM (VALUES
       (101,1,'approved','approved','住户甲'),(102,1,'seller','approved','邻里厨房'),
       (103,1,'pending','pending','待审住户'),(104,1,'revoked','revoked','已撤权住户'),
       (105,2,'other','approved','外小区住户'),(106,1,'super','approved','管理甲'),
       (107,1,'ops','approved','运营乙'),(108,1,'viewer','approved','观察丙')
    ) AS identity_row(n,tenant,persona,member_status,display_name) LOOP
        tenant_uuid := (prefix||lpad(row_data.tenant::text,12,'0'))::uuid;
        INSERT INTO board.wx_identity(id,app_id,openid_hmac)
        VALUES ((prefix||lpad((row_data.n+400)::text,12,'0'))::uuid,'demo-only',
            encode(sha256(convert_to('synthetic/'||row_data.persona,'UTF8')),'hex'))
        ON CONFLICT(id) DO NOTHING;
        INSERT INTO board.member(id,community_id,identity_id,nickname,status,source,created_at)
        VALUES ((prefix||lpad(row_data.n::text,12,'0'))::uuid,tenant_uuid,
            (prefix||lpad((row_data.n+400)::text,12,'0'))::uuid,row_data.display_name,row_data.member_status,'direct',at_time)
        ON CONFLICT(id) DO NOTHING;
    END LOOP;
    FOR row_data IN SELECT * FROM (VALUES
        (1,1,102,'番茄牛腩饭',true,'open',  2,7),
        (2,1,102,'已过截单时间的餐食',true,'open', -2,7),
        (3,1,102,'已关闭的餐食',false,'closed', 2,7),
        (4,2,105,'外小区餐食',true,'open', 2,7),
        (5,1,102,'已售罄的餐食',true,'open', 2,0),
        (6,1,102,'已关闭预订的展示帖',false,'open', 2,7)
    ) AS offer_row(n,tenant,seller,title,enabled,state,hours,qty) LOOP
        tenant_uuid := (prefix||lpad(row_data.tenant::text,12,'0'))::uuid;
        owner_uuid := (prefix||lpad(row_data.seller::text,12,'0'))::uuid;
        deadline := at_time + row_data.hours*interval '1 hour';
        meal_day := (deadline AT TIME ZONE 'Asia/Shanghai')::date;
        INSERT INTO board.post (id,community_id,owner_id,category,title,body,display_price_fen,service_date,slots,cutoff_at,state,request_key,created_at)
        VALUES ((prefix||lpad((200+row_data.n)::text,12,'0'))::uuid,tenant_uuid,owner_uuid,'meal',row_data.title,'演示餐食，可到北门取餐。',1800,
            meal_day,ARRAY['lunch','dinner'],deadline,row_data.state,'seed-post-'||row_data.n,at_time-interval '3 hours')
        ON CONFLICT(id) DO NOTHING;
        INSERT INTO board.meal_offer (id,community_id,post_id,seller_id,service_date,slots,cutoff_at,unit_price_fen,remaining_qty,pickup_note,enabled)
        VALUES ((prefix||lpad((300+row_data.n)::text,12,'0'))::uuid,tenant_uuid,(prefix||lpad((200+row_data.n)::text,12,'0'))::uuid,
            owner_uuid,meal_day,ARRAY['lunch','dinner'],deadline,1800,row_data.qty,'北门取餐台',row_data.enabled)
        ON CONFLICT(id) DO NOTHING;
    END LOOP;
END $$;
COMMIT;
