-- Explicit, single-transaction D001 fixture. See scripts/demo-orders.md.
-- Only an INSERT ... RETURNING on a new fixture post may create stock or orders.
DO $orders$
DECLARE
    tenant constant uuid := '00000000-0000-4000-8000-000000000001';
    resident constant uuid := '00000000-0000-4000-8000-000000000101';
    seller constant uuid := '00000000-0000-4000-8000-000000000102';
    buyers uuid[] := ARRAY[resident];
    identity_hash text;
    identity_ref uuid;
    buyer uuid;
    actor uuid;
    post_ref uuid;
    offer_ref uuid;
    draft_ref uuid;
    order_ref uuid;
    conversation uuid;
    meal record;
    fixture_key text;
    action_key text;
    pickup constant text := '【演示订单】北门取餐台';
    cutoff timestamptz;
    anchor_time timestamptz;
    spacing interval;
    placed timestamptz;
    finished timestamptz;
    terminal_status text;
    source_kind text;
    extra_orders integer;
    portions integer;
    created integer := 0;
BEGIN
    SET LOCAL TIME ZONE 'Asia/Shanghai';
    SET LOCAL lock_timeout = '3s';
    IF current_setting('board.seed_mode',true) IS DISTINCT FROM 'development'
       OR current_database() <> 'neighborhood_dev'
       OR (inet_server_addr() IS NOT NULL AND NOT
           (inet_server_addr() <<= inet '127.0.0.0/8' OR inet_server_addr() = inet '::1')) THEN
        RAISE EXCEPTION '仅允许在本机 neighborhood_dev 开发库显式导入演示订单';
    END IF;

    PERFORM 1 FROM board.community c
      JOIN board.feature_flag f ON f.community_id=c.id AND f.code='booking' AND f.enabled
      JOIN board.member m ON m.community_id=c.id AND m.status='approved'
      JOIN board.wx_identity i ON i.id=m.identity_id AND i.app_id='demo-only'
     WHERE c.id=tenant AND c.code='D001' AND m.id IN (resident,seller)
       AND i.openid_hmac=encode(sha256(convert_to(
           CASE WHEN m.id=resident THEN 'synthetic/approved' ELSE 'synthetic/seller' END,'UTF8')),'hex')
     FOR SHARE OF m,f;
    GET DIAGNOSTICS created = ROW_COUNT;
    IF created <> 2 THEN
        RAISE EXCEPTION '请确认 D001 开启预订且演示住户和供餐人均已获批';
    END IF;
    created := 0;

    -- These synthetic buyers have no credentials. Never change an existing membership.
    FOR n IN 1..9 LOOP
        identity_hash := encode(sha256(convert_to('synthetic/order-demo/'||n,'UTF8')),'hex');
        INSERT INTO board.wx_identity(app_id,openid_hmac,created_at)
        VALUES ('demo-only',identity_hash,current_date-31)
        ON CONFLICT (app_id,openid_hmac) DO NOTHING;
        SELECT id INTO STRICT identity_ref FROM board.wx_identity
         WHERE app_id='demo-only' AND openid_hmac=identity_hash;
        INSERT INTO board.member(community_id,identity_id,nickname,status,source,created_at)
        VALUES (tenant,identity_ref,'销量演示住户'||n,'approved','direct',current_date-31)
        ON CONFLICT (community_id,identity_id) DO NOTHING;
        SELECT id INTO STRICT buyer FROM board.member
         WHERE community_id=tenant AND identity_id=identity_ref AND status='approved'
           AND NOT EXISTS (SELECT 1 FROM board.phone_credential WHERE identity_id=identity_ref)
         FOR SHARE;
        buyers := array_append(buyers,buyer);
    END LOOP;

    -- Alternate the leading slot. Vary the number of buyers independently of the menu rotation.
    FOR meal IN
        WITH dates AS (
            SELECT current_date-n AS day, current_date-n-date '2020-01-01' AS idx
              FROM generate_series(0,29) n
        ), menus(s,slot,book_by,stop_at,serve_at,names,prices) AS (VALUES
            (0,'lunch', time '09:00',time '10:30',time '12:10',
             ARRAY['番茄牛腩饭','香菇滑鸡饭','清蒸鲈鱼套餐','青椒肉丝饭','咖喱鸡排饭','虾仁蛋炒饭'],
             ARRAY[1800,1580,2380,1500,1680,1480]),
            (1,'dinner',time '16:00',time '17:30',time '18:15',
             ARRAY['韭菜鸡蛋水饺','红烧排骨饭','白灼虾仁西兰花饭','葱油拌面','鱼香肉丝盖饭','香煎鸡腿饭'],
             ARRAY[1380,2180,1980,1200,1680,1780])
        )
        SELECT day,s,slot,book_by,stop_at,serve_at,pos,idx,idx%2=s AS leads,
               (ARRAY[0,2,1,4,3,1,2])[1+idx%7] AS demand,
               names[1+(idx+pos)%cardinality(names)] AS title,
               prices[1+(idx+pos)%cardinality(prices)] AS price,
               CASE WHEN idx%2=s THEN (ARRAY[5,3,1])[1+pos] ELSE (ARRAY[4,2,1])[1+pos] END AS qty
          FROM dates CROSS JOIN menus CROSS JOIN generate_series(0,2) pos
         ORDER BY day,s,pos
    LOOP
        fixture_key := 'order-demo/v1/'||to_char(meal.day,'YYYY-MM-DD')||'/'||meal.slot||'/'||meal.pos;
        -- Compress today's schedule before the actual wall clock, even just after midnight.
        cutoff := least(meal.day+meal.stop_at,now());
        anchor_time := least(meal.day+meal.book_by+meal.pos*interval '4 minutes',now());
        spacing := least(interval '10 minutes',(anchor_time-meal.day::timestamptz)/10);
        IF spacing=interval '0' THEN RAISE EXCEPTION '请在零点后稍候重试'; END IF;
        INSERT INTO board.post(community_id,owner_id,category,title,body,display_price_fen,
                               service_date,slots,cutoff_at,request_key,created_at)
        VALUES (tenant,seller,'meal',meal.title,'【演示数据】销量榜历史餐食，已截单。',meal.price,
                meal.day,ARRAY[meal.slot],cutoff,fixture_key,
                least(meal.day+time '06:30',anchor_time-interval '2 hours'))
        ON CONFLICT (community_id,owner_id,request_key) DO NOTHING RETURNING id INTO post_ref;
        IF NOT FOUND THEN CONTINUE; END IF;

        extra_orders := CASE WHEN meal.pos=0 THEN 1+meal.demand
                             WHEN meal.pos=1 AND meal.demand>=2 THEN 1 ELSE 0 END;
        INSERT INTO board.meal_offer(community_id,post_id,seller_id,service_date,slots,cutoff_at,
                                     unit_price_fen,remaining_qty,pickup_note,enabled)
        VALUES (tenant,post_ref,seller,meal.day,ARRAY[meal.slot],cutoff,meal.price,
                meal.qty+2*extra_orders,pickup,true)
        RETURNING id INTO offer_ref;

        -- Phase -1 leaves 1–3 unconfirmed drafts per day. Phase 0 cancels five portions of
        -- the runner-up before reuse of that stock. The remaining purchases count in the ranking.
        FOR phase IN -1..1+extra_orders LOOP
            CONTINUE WHEN phase=-1 AND (meal.s<>0 OR meal.pos>meal.idx%3);
            CONTINUE WHEN phase=0 AND (meal.leads OR meal.pos<>0);
            buyer := CASE WHEN phase<=0 THEN buyers[10]
                          WHEN phase=1 THEN buyers[1+meal.s+meal.pos]
                          WHEN meal.pos=1 THEN buyers[9+meal.s]
                          ELSE buyers[2+phase+meal.s] END;
            portions := CASE phase WHEN 0 THEN 5 WHEN 1 THEN meal.qty ELSE 2 END;
            placed := anchor_time-(7-phase)*spacing;
            action_key := fixture_key||'/'||phase;

            -- Only dedicated, non-login identities receive synthetic conversation bindings.
            conversation := NULL;
            source_kind := 'manual';
            IF buyer<>resident AND ((meal.idx+phase+meal.s+meal.pos)%4=0
                 OR (meal.s=0 AND meal.pos=0 AND phase=2)) THEN
                source_kind := 'agent';
                INSERT INTO board.chat_conversation(id,community_id,member_id,created_at)
                VALUES (gen_random_uuid(),tenant,buyer,placed-least(interval '2 minutes',spacing)) RETURNING id INTO conversation;
            END IF;
            INSERT INTO board.order_draft(community_id,buyer_id,offer_id,seller_id,title,service_date,
                cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source,conversation_id,created_at,expires_at,
                request_key,request_hash)
            VALUES (tenant,buyer,offer_ref,seller,meal.title,meal.day,cutoff,pickup,meal.slot,portions,
                meal.price,1,source_kind,conversation,placed-least(interval '1 minute',spacing/2),
                least(placed+interval '9 minutes',cutoff),
                action_key,sha256(convert_to(concat_ws(E'\n',offer_ref,meal.slot,portions,conversation),'UTF8')))
            RETURNING id INTO draft_ref;
            CONTINUE WHEN phase=-1;
            UPDATE board.meal_offer SET remaining_qty=remaining_qty-portions WHERE id=offer_ref;
            INSERT INTO board.meal_order(community_id,draft_id,buyer_id,offer_id,seller_id,title,
                service_date,cutoff_at,pickup_note,slot,qty,unit_price_fen,terms_version,source,submitted_at)
            SELECT community_id,id,buyer_id,offer_id,seller_id,title,service_date,cutoff_at,
                   pickup_note,slot,qty,unit_price_fen,terms_version,source,placed
              FROM board.order_draft WHERE id=draft_ref RETURNING id INTO order_ref;
            INSERT INTO board.order_action(community_id,order_id,to_status,member_actor_id,request_key,created_at)
            VALUES (tenant,order_ref,'SUBMITTED',buyer,action_key,placed);
            INSERT INTO board.idempotency_record(community_id,buyer_id,operation,request_key,request_hash,result_id,created_at)
            VALUES (tenant,buyer,'confirm-draft',action_key,sha256(convert_to(draft_ref::text,'UTF8')),order_ref,placed);
            created := created+1;

            IF phase=0 THEN
                actor := buyer;
                terminal_status := 'CANCELLED';
                finished := placed+spacing/2;
                UPDATE board.meal_order SET status=terminal_status,cancelled_at=finished WHERE id=order_ref;
                UPDATE board.meal_offer SET remaining_qty=remaining_qty+portions WHERE id=offer_ref;
            ELSE
                actor := seller;
                terminal_status := 'COMPLETED';
                finished := meal.day+meal.serve_at;
                CONTINUE WHEN finished > now();
                UPDATE board.meal_order SET status=terminal_status,completed_at=finished WHERE id=order_ref;
            END IF;
            INSERT INTO board.order_action(community_id,order_id,from_status,to_status,member_actor_id,request_key,created_at)
            VALUES (tenant,order_ref,'SUBMITTED',terminal_status,actor,action_key,finished);
            INSERT INTO board.idempotency_record(community_id,buyer_id,operation,request_key,request_hash,result_id,created_at)
            SELECT tenant,actor,verb||'-order',action_key,
                   sha256(convert_to(verb||E'\n'||order_ref,'UTF8')),order_ref,finished
              FROM (SELECT CASE WHEN phase=0 THEN 'cancel' ELSE 'complete' END AS verb) op;
        END LOOP;
    END LOOP;
    RAISE NOTICE 'D001 演示订单新增 % 笔（含取消单）',created;
END
$orders$;
