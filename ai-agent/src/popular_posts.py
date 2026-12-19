"""Supply examples from the delegated post feed when booking evidence is insufficient."""

from collections import Counter
from datetime import date, datetime
from itertools import groupby
import re
from unicodedata import normalize

from agenttools import ToolError
from post_search import PRIVATE, SHANGHAI


_CONTACT = re.compile(r"联系方式?|电话|手机|微\s*信|[wv]x|qq|@|加\s*[微v]|(?:\d\D{0,2}){7}", re.I)


def public_title(title):
    key = normalize("NFKC", title.strip())
    return bool(key and len(title) <= 100 and not PRIVATE.search(key) and not _CONTACT.search(key))


def meal_post_examples(ctx, start: date, end: date, slot=None) -> tuple[str, list[dict]]:
    try:
        rows = ctx.visible_posts(history=True, since=start)
    except ToolError as exc:
        if exc.status == 404 or exc.status >= 500:
            return "", []
        raise

    counts, newest, seen = Counter(), {}, set()
    for row in rows:
        if row.get("category") != "meal" or row.get("state") not in ("open", "closed"):
            continue
        # The current feed omits slots. A publication time cannot establish a meal slot.
        if slot and (not isinstance(row.get("slots"), list) or slot not in row["slots"]):
            continue
        post_id, title = row.get("postId"), row.get("title")
        if not isinstance(post_id, str) or not post_id or post_id in seen or not isinstance(title, str):
            continue
        title = title.strip()
        key = normalize("NFKC", title)
        if not public_title(title):
            continue
        try:
            stamp = datetime.fromisoformat(row.get("createdAt"))
            if not stamp.tzinfo or not start <= stamp.astimezone(SHANGHAI).date() <= end:
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        seen.add(post_id)
        counts[key] += 1
        if key not in newest or stamp > newest[key][0]:
            # Cite only the public heading. Body text can include contact or pickup details.
            newest[key] = (stamp, {"postId": post_id, "createdAt": row["createdAt"], "title": title, "quote": title})

    if not counts:
        return "", []
    keys = sorted(counts, key=lambda key: (counts[key], newest[key][0]), reverse=True)[:3]
    refs = [newest[key][1] for key in keys]
    entries = []
    for count, group in groupby(keys, counts.get):
        titles = [f"《{newest[key][1]['title']}》" for key in group]
        frequency = f"各 {count} 条（并列）" if len(titles) > 1 else f"{count} 条"
        entries.append("、".join(titles) + frequency)
    return "这段时间本小区发布的供餐帖中，" + "，".join(entries) + "。同名帖出现次数仅供参考。", refs
