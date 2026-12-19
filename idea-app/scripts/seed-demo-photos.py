"""Attach sample JPEG covers to pristine D001 demo posts via the local photo service."""
import argparse
import os
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg


COMMUNITY = UUID("00000000-0000-4000-8000-000000000001")
SELLER = UUID("00000000-0000-4000-8000-000000000102")
IMAGES = Path(__file__).resolve().parent / "demo-photos"
COVERS = {
    ("idle", "闲置转让保温杯"): "thermos.jpg",
    ("idle", "闲置转让换鞋凳"): "shoe-bench.jpg",
    ("sams", "山姆芝士面包拼单"): "cheese-bread.jpg",
    ("meal", "韭菜鸡蛋水饺"): "dumplings.jpg",
    ("meal", "白灼虾仁西兰花饭"): "shrimp-rice.jpg",
}


def targets(db):
    db.execute("SET LOCAL TIME ZONE 'Asia/Shanghai'")
    db.execute("SET LOCAL lock_timeout = '3s'")
    if not db.execute("""
        SELECT 1 FROM board.community c
          JOIN board.member m ON m.community_id=c.id
          JOIN board.wx_identity i ON i.id=m.identity_id
         WHERE current_database()='neighborhood_dev' AND inet_server_addr()=inet '127.0.0.1'
           AND c.id=%s AND c.code='D001' AND m.id=%s AND m.status='approved'
           AND i.app_id='demo-only'
           AND i.openid_hmac=encode(sha256(convert_to('synthetic/seller','UTF8')),'hex')
    """, (COMMUNITY, SELLER)).fetchone():
        raise SystemExit("仅允许在本机 neighborhood_dev 的 D001 已审核演示账号补图。")
    rows = db.execute("""
        SELECT p.id, p.category, p.title FROM board.post p
         WHERE p.community_id=%s AND p.owner_id=%s AND p.version=1 AND p.state='open'
           AND p.title=ANY(%s) AND (p.cutoff_at IS NULL OR p.cutoff_at>now())
           AND ((p.category IN ('idle','sams') AND starts_with(p.body,'【演示数据】')
                 AND p.request_key='listing-demo/v1/'||to_char(p.created_at,'YYYY-MM-DD')||'/'||p.subtype)
             OR (p.category='meal'
                 AND p.request_key ~ '^dev-menu/d001/[0-9]{6}/v[0-9]+/[0-9]{8}/(lunch|dinner)/[0-9]+$'
                 AND split_part(p.request_key,'/',5)=to_char(p.service_date,'YYYYMMDD')))
           AND NOT EXISTS (SELECT FROM board.post_photo f WHERE f.post_id=p.id)
         ORDER BY p.id FOR NO KEY UPDATE OF p
    """, (COMMUNITY, SELLER, [title for category, title in COVERS]))
    return [(post, title, IMAGES / COVERS[category, title])
            for post, category, title in rows if (category, title) in COVERS]


def attach(db, api, post, title, image):
    detail = api.get(f"posts/{post}").raise_for_status().json()
    if not detail["mine"] or detail["title"] != title or detail["photos"] or detail["state"] != "open":
        raise SystemExit("开发 API 和数据库的原帖不一致，已取消绑定。")

    # The regular upload API validates, decodes and stores both private variants.
    key = "demo-cover-" + uuid4().hex
    data = image.read_bytes()
    uploaded = api.post("photos", headers={"Idempotency-Key": key},
                        files={"file": (image.name, data, "image/jpeg")}).raise_for_status()
    photo = UUID(uploaded.json()["photoId"])
    if api.get(f"photos/{photo}?variant=original").raise_for_status().content != data:
        raise SystemExit("原图回读失败，已取消绑定。")
    thumb = api.get(f"photos/{photo}").raise_for_status()
    if not thumb.content.startswith(b"\xff\xd8") or "no-store" not in thumb.headers["cache-control"]:
        raise SystemExit("私有缩略图校验失败，已取消绑定。")
    count = db.execute("""
        UPDATE board.post_photo f SET post_id=p.id,sort_index=0,draft_request_key=p.request_key
          FROM board.post p
         WHERE p.id=%s AND p.community_id=%s AND p.owner_id=%s
           AND f.id=%s AND f.community_id=p.community_id AND f.owner_id=p.owner_id
           AND f.upload_request_key=%s AND f.post_id IS NULL AND f.staged_until>clock_timestamp()
           AND NOT EXISTS (SELECT FROM board.post_photo old WHERE old.post_id=p.id)
    """, (post, COMMUNITY, SELLER, photo, key)).rowcount
    if count != 1:
        raise SystemExit("图片已失效、已被绑定或服务指向其他数据库，已取消绑定。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080, help="本机 Java 开发端口")
    parser.add_argument("--apply", action="store_true", help="确认写入，默认仅显示待补图帖子")
    args = parser.parse_args()
    with psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", dbname="neighborhood_dev",
                         user=os.getenv("PGUSER", "board"), connect_timeout=5) as db:
        rows = targets(db)
        for post, title, image in rows:
            print(f"{title} · {post} ← {image.name}")
        if not args.apply or not rows:
            print(f"待补图 {len(rows)} 条，未写入。")
            return
        for _, _, image in rows:
            if not image.is_file() or image.is_symlink() or not 0 < image.stat().st_size <= 8 * 1024**2:
                raise SystemExit(f"请检查本地样图 {image.name}")
        with httpx.Client(base_url=f"http://127.0.0.1:{args.port}/api/v1/", trust_env=False, timeout=12) as api:
            session = api.post("dev/sessions", json={"persona": "seller"}).raise_for_status().json()
            api.headers["Authorization"] = "Bearer " + session["accessToken"]
            try:
                for row in rows:
                    attach(db, api, *row)
            finally:
                api.post("auth/logout").raise_for_status()
    print(f"已补首图 {len(rows)} 条。")


if __name__ == "__main__":
    main()
