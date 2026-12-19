-- Manual, local D001 fixture for the resident chat and listing feeds.
-- PGOPTIONS='-c board.seed_mode=development' psql -X -v ON_ERROR_STOP=1 -d neighborhood_dev -f scripts/seed-listings.sql
BEGIN;
SET LOCAL TIME ZONE 'Asia/Shanghai';
DO $guard$
BEGIN
    IF current_setting('board.seed_mode', true) IS DISTINCT FROM 'development'
       OR current_database() <> 'neighborhood_dev'
       OR (inet_server_addr() IS NOT NULL AND NOT
           (inet_server_addr() <<= inet '127.0.0.0/8' OR inet_server_addr() = inet '::1')) THEN
        RAISE EXCEPTION '仅允许在本机 neighborhood_dev 开发库显式导入演示数据';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM board.community c
          JOIN board.member m ON m.community_id=c.id
          JOIN board.wx_identity i ON i.id=m.identity_id
         WHERE c.id='00000000-0000-4000-8000-000000000001' AND c.code='D001'
           AND m.id='00000000-0000-4000-8000-000000000102' AND m.status='approved'
           AND i.app_id='demo-only'
           AND i.openid_hmac=encode(sha256(convert_to('synthetic/seller','UTF8')),'hex')
    ) THEN
        RAISE EXCEPTION '未找到获批的 D001 演示账号';
    END IF;
END
$guard$;

-- Rotate by calendar date. Reruns, even on another day, never reopen or edit old posts.
WITH dates AS (
    SELECT current_date - n AS day, (current_date - n - date '2020-01-01') AS idx
      FROM generate_series(0,29) n
), catalog(category,subtype,items,price,detail) AS (VALUES
    ('idle','furniture', ARRAY['折叠书桌','藤编椅','床头柜','小茶几','换鞋凳','书架','实木餐椅','落地灯','儿童书桌','三层置物架'], 3900,
      '搬家整理，使用正常，有轻微使用痕迹，可在楼下自取。'),
    ('idle','daily', ARRAY['护眼台灯','手冲咖啡壶','收纳箱','保温杯','雨伞','陶瓷餐盘','不锈钢锅','便携水壶','露营垫','旅行背包','花架'], 1200,
      '家里多出来的，已清洁，详情可在原帖留言询问。'),
    ('sams','food', ARRAY['蓝莓','牛奶','瑞士卷','牛角包','橙子','鸡蛋','希腊酸奶','山核桃','苹果','芝士面包','小番茄','燕麦片','奇异果'], 1900,
      '按小包装分，每份为预计价格，想参加的邻居请在原帖留言。')
), examples AS (
    SELECT day,category,subtype,items[1 + idx % cardinality(items)] AS item,price,detail,
           day + CASE WHEN category='sams' THEN time '11:45'
                      WHEN subtype='daily' THEN time '10:20' ELSE time '08:45' END AS posted
      FROM dates CROSS JOIN catalog
)
INSERT INTO board.post (community_id,owner_id,category,subtype,title,body,display_price_fen,
                        created_at,cutoff_at,state,request_key)
SELECT '00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000102',
       category,subtype,CASE WHEN category='sams' THEN '山姆'||item||'拼单' ELSE '闲置转让'||item END,
       '【演示数据】'||detail,price,least(posted,localtimestamp),
       CASE WHEN category='sams' THEN day + 1 + time '20:00' END,
       CASE WHEN day < current_date - CASE WHEN category='sams' THEN 1 ELSE 2 END
              OR (category='sams' AND day + 1 + time '20:00' <= localtimestamp)
            THEN 'closed' ELSE 'open' END,
       'listing-demo/v1/'||to_char(day,'YYYY-MM-DD')||'/'||subtype
  FROM examples
ON CONFLICT (community_id,owner_id,request_key) DO NOTHING;
COMMIT;
