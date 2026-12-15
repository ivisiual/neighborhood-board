\set ON_ERROR_STOP on
\if :{?apply}
\else
    \set apply false
\endif
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL TIME ZONE 'Asia/Shanghai';
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '25s';

DO $guard$
BEGIN
    IF current_database() <> 'neighborhood_dev' OR current_user <> 'board'
       OR current_setting('board.seed_mode', true) IS DISTINCT FROM 'development'
       OR inet_server_port() IS DISTINCT FROM 5432
       OR NOT coalesce(inet_server_addr() IN (inet '127.0.0.1', inet '::1'),false)
       OR NOT coalesce(inet_client_addr() IN (inet '127.0.0.1', inet '::1'),false) THEN
        RAISE EXCEPTION 'Only local TCP board@localhost:5432/neighborhood_dev with board.seed_mode=development';
    END IF;
    PERFORM pg_advisory_xact_lock(202612, 1);
    PERFORM 1 FROM board.community c
      JOIN board.member m ON m.community_id=c.id
      JOIN board.wx_identity i ON i.id=m.identity_id
      JOIN board.feature_flag f ON f.community_id=c.id
     WHERE c.code='D001' AND c.id='00000000-0000-4000-8000-000000000001'
       AND m.id='00000000-0000-4000-8000-000000000102' AND m.status='approved'
       AND i.app_id='demo-only'
       AND i.openid_hmac=encode(sha256(convert_to('synthetic/seller','UTF8')),'hex')
       AND f.code='booking' AND f.enabled FOR SHARE OF c,m,i,f;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'D001 demo seller or booking flag unavailable';
    END IF;
END
$guard$;

-- One offer per new post. Historical dates use their own cutoff, never a later live cutoff.
DO $seed$
DECLARE
    cid CONSTANT uuid := '00000000-0000-4000-8000-000000000001';
    seller CONSTANT uuid := '00000000-0000-4000-8000-000000000102';
    prefix CONSTANT text := 'dev-menu/d001/202612/v1/';
    places text[];
    inserted_posts integer;
    inserted_offers integer;
    foreign_writes integer;
BEGIN
    SELECT array_agg(label ORDER BY sort_order,code) INTO places
      FROM (SELECT label,sort_order,code FROM board.dict_item
            WHERE community_id=cid AND type='pickup' AND enabled FOR SHARE) AS pickup;
    IF places IS NULL THEN RAISE EXCEPTION 'No active pickup location'; END IF;

    WITH dishes(style,idx,title,fen) AS (VALUES
       (1,0,'素三鲜蒸饺',1250),(1,1,'香菇青菜素炒饭',1300),(1,2,'素烧茄子盖饭',1200),
       (1,3,'清炒双菇素面',1350),(1,4,'家常素豆腐盖饭',1400),(1,5,'南瓜杂粮素饭',1100),
       (1,6,'木耳荷兰豆素炒饭',1450),(1,7,'番茄菌菇素意面',1500),
       (2,0,'清蒸鲈鱼时蔬饭',2450),(2,1,'清淡冬瓜虾仁汤饭',1800),(2,2,'清蒸鸡腿杂粮饭',1850),
       (2,3,'清淡山药小米粥配蒸蛋',1200),(2,4,'白灼虾仁西兰花饭',2200),(2,5,'清蒸豆腐配糙米饭',1350),
       (2,6,'清淡丝瓜鸡蛋面',1400),(2,7,'清蒸鳕鱼南瓜饭',2600),
       (3,0,'家常番茄炒蛋饭',1300),(3,1,'香葱肉末拌面',1600),(3,2,'青椒土豆丝盖浇饭',1150),
       (3,3,'家常豆角焖面',1450),(3,4,'玉米排骨汤配米饭',2150),(3,5,'韭菜鸡蛋水饺',1550),
       (3,6,'家常肉末豆腐饭',1700),(3,7,'酱香鸡蛋炒面',1400),
       (4,0,'红烧牛腩土豆饭',2350),(4,1,'香煎鸡胸肉糙米饭',1800),(4,2,'梅菜扣肉饭',1900),
       (4,3,'黑椒牛肉意面',2300),(4,4,'照烧鸡腿时蔬饭',1850),(4,5,'卤香猪脚饭',2000),
       (4,6,'豉汁蒸排骨饭',2100),(4,7,'洋葱牛肉盖饭',2200)
    ), calendar AS (
       SELECT date '2026-12-01'+n AS day, n, slot, shift,
              prefix || to_char(date '2026-12-01'+n,'YYYYMMDD') || '/' || slot || '/' AS key_prefix
         FROM generate_series(0,29) n CROSS JOIN (VALUES ('lunch',0),('dinner',1)) s(slot,shift)
    ), gaps AS (
       SELECT c.*, 4 - (
           SELECT count(DISTINCT btrim(p.title)) FROM board.post p
           JOIN board.meal_offer o ON o.community_id=p.community_id AND o.post_id=p.id
           JOIN board.member m ON m.community_id=o.community_id AND m.id=o.seller_id
           WHERE p.community_id=cid AND p.category='meal' AND p.state='open'
             AND o.service_date=c.day AND c.slot=ANY(o.slots)
             AND m.status='approved' AND o.enabled AND o.remaining_qty>0
             AND (o.cutoff_at>now() OR
                 (c.day+CASE c.shift WHEN 0 THEN time '11:00' ELSE time '19:00' END)
                    AT TIME ZONE 'Asia/Shanghai' <= now())
       ) AS need
       FROM calendar c
       -- Never replace a seeded dish after a sale, moderation or a rename.
       WHERE NOT EXISTS (SELECT 1 FROM board.post p WHERE p.community_id=cid
                          AND p.owner_id=seller AND starts_with(p.request_key,c.key_prefix))
    ), choices AS (
       SELECT g.*,d.*,
              row_number() OVER (PARTITION BY day,slot ORDER BY
                 (idx-(n*3+shift*4+style)%8+8)%8,style) AS pos
       FROM gaps g CROSS JOIN dishes d
       WHERE g.need>0 AND NOT EXISTS (
          SELECT 1 FROM board.post p WHERE p.community_id=cid AND p.category='meal'
            AND p.service_date=g.day AND g.slot=ANY(p.slots) AND btrim(p.title)=d.title)
    ), planned AS (
       SELECT day,slot,title,fen, key_prefix||pos AS req, 6+(n+style+shift)%9 AS qty,
              (day+CASE shift WHEN 0 THEN time '11:00' ELSE time '19:00' END)
                  AT TIME ZONE 'Asia/Shanghai' AS cutoff,
              places[1+(n+style+shift)%cardinality(places)] ||
                CASE shift WHEN 0 THEN ' · 11:45–12:30' ELSE ' · 19:15–20:00' END AS pickup,
              least(((day-1)+time '18:00') AT TIME ZONE 'Asia/Shanghai',now())
                  - (n*10+shift*4+pos)*interval '1 minute' AS posted
       FROM choices WHERE pos<=need
    ), posts AS (
       INSERT INTO board.post(community_id,owner_id,category,title,body,display_price_fen,
                              service_date,slots,cutoff_at,request_key,created_at)
       SELECT cid,seller,'meal',title,'邻里厨房演示餐食，取餐安排：'||pickup,fen,
              day,ARRAY[slot],cutoff,req,posted FROM planned
       ON CONFLICT (community_id,owner_id,request_key) DO NOTHING
       RETURNING id,community_id,owner_id,request_key
    ), offers AS (
       INSERT INTO board.meal_offer(community_id,post_id,seller_id,service_date,slots,cutoff_at,
                                    unit_price_fen,remaining_qty,pickup_note,enabled)
       SELECT p.community_id,p.id,p.owner_id,t.day,ARRAY[t.slot],t.cutoff,t.fen,t.qty,t.pickup,true
         FROM posts p JOIN planned t ON t.req=p.request_key
       RETURNING community_id,seller_id
    )
    SELECT (SELECT count(*) FROM posts), count(*),
           count(*) FILTER (WHERE community_id<>cid OR seller_id<>seller)
      INTO inserted_posts,inserted_offers,foreign_writes FROM offers;

    IF inserted_posts<>inserted_offers OR foreign_writes<>0 OR EXISTS (
        SELECT 1 FROM pg_stat_xact_user_tables WHERE n_tup_upd+n_tup_del>0
          OR (n_tup_ins>0 AND (schemaname<>'board' OR relname NOT IN ('post','meal_offer')))
    ) THEN RAISE EXCEPTION 'Unexpected writes'; END IF;

    IF EXISTS (
        SELECT 1 FROM generate_series(0,29) n CROSS JOIN (VALUES ('lunch'),('dinner')) s(slot)
        WHERE (SELECT count(DISTINCT btrim(p.title))
               FROM board.meal_offer o JOIN board.post p ON p.community_id=o.community_id AND p.id=o.post_id
               WHERE o.community_id=cid AND o.service_date=date '2026-12-01'+n
                 AND s.slot=ANY(o.slots) AND p.state<>'hidden')<4
    ) THEN RAISE EXCEPTION 'Incomplete menu, check existing edits before rerunning'; END IF;
    RAISE NOTICE 'inserted posts=%, offers=%, outside D001/demo seller=%',inserted_posts,inserted_offers,foreign_writes;
END
$seed$;

-- dates, distinct visible dishes, still bookable now (OfferRepository.listAvailable)
WITH menu AS (
    SELECT o.service_date, s.slot, btrim(p.title) AS title,
           p.state='open' AND o.enabled AND o.remaining_qty>0 AND o.cutoff_at>now()
             AND m.status='approved' AS bookable
    FROM board.meal_offer o JOIN board.post p ON p.community_id=o.community_id AND p.id=o.post_id
    JOIN board.member m ON m.community_id=o.community_id AND m.id=o.seller_id
    CROSS JOIN LATERAL unnest(o.slots) s(slot)
    WHERE o.community_id='00000000-0000-4000-8000-000000000001' AND p.state<>'hidden'
      AND o.service_date BETWEEN date '2026-12-01' AND date '2026-12-30'
)
SELECT service_date, count(DISTINCT title) FILTER (WHERE slot='lunch') AS lunch,
       count(DISTINCT title) FILTER (WHERE slot='dinner') AS dinner,
       count(DISTINCT title) FILTER (WHERE slot='lunch' AND bookable) AS lunch_live,
       count(DISTINCT title) FILTER (WHERE slot='dinner' AND bookable) AS dinner_live
  FROM menu GROUP BY 1 ORDER BY 1;

\if :apply
    COMMIT;
\else
    ROLLBACK;
\endif
