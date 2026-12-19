"""Browse the current resident's listings without treating a category as a search term."""

from datetime import date, datetime
import re
from typing import NamedTuple

from agenttools import ToolError
from popular_posts import public_title
from post_search import (
    APPLIANCES, DIGITAL_ITEMS, FOUND, FURNITURE, GIFT_SEEKER, GROCERIES, INVITE, LOST, OFFERED_GIFT,
    RECIPE, REPAIR, RETIRED, ROOM, SHANGHAI, SMALL_APPLIANCES, SPACE, WANT, _accessory_listing, _norm,
    _MEMORY_OBJECT, _public_clauses, _role_supported,
)


_LABEL = {"idle": "闲置物品", "sams": "山姆拼单"}
# 工具只提供一级栏目。按公开标题识别可浏览的子类，避免把正文中顺带提及的物品当成出售目标。
IDLE_GROUPS = {
    "家电": re.compile(rf"家电|电器|{APPLIANCES}"), "小家电": re.compile(rf"小家电|{SMALL_APPLIANCES}"),
    "家具": re.compile(rf"家具|{FURNITURE}"), "家具家电": re.compile(rf"家电|电器|家具|{FURNITURE}|{APPLIANCES}"),
    "数码": re.compile(rf"数码|电子产品|{DIGITAL_ITEMS}"),
}
_PARTS = re.compile(r"配件|零件|遥控器|滤芯|滤网|排水管|保护套|手机壳|手机膜|电视柜|电脑桌|电脑椅")
_GOODS = re.compile(r"塑料杯|玻璃杯|纸杯|雨伞|行李箱|自行车|电钻|梯子|婴儿车|露营椅|绘本|玩具|图书|扳手")
_SEEKING = re.compile(r"求收|收购|求买|想要收|求闲置|有没有(?:人|谁|邻居)|借给?我|能借|找失主|失物|"
                      r"(?<![可愿以])借(?:用|个|一|把|台|张|辆)|(?:想|求|有偿)借")
_BUYER_INVITATION = re.compile(r"(?:想买|想收|想借)的(?:邻居|朋友)?(?:请|可以|来|留|私信)|谁有需要|有没有人要")
_SUPPLY = re.compile(r"转让|转卖|转手|出让|出售|出手|出借|可借|可外借|甩卖|(?:^|低价|便宜|一起|打包)出(?!租)")
_UNRELATED = re.compile(r"房源|招室友|房屋|二手房|租客|聚会|活动报名|找人|找朋友|加群|拼车|上门服务|"
                        r"提供服务|寻人|寻主|家政|保洁|上门清洗|经验分享|邻里互助")
_FINISHED = re.compile(r"已(?:经)?(?:出掉|出售|售出|出手|转出|送完|赠出|出清|拼满|成团|截单)|停止拼单")
_PHONE_PRODUCT = re.compile(r"手机(?!(?:号|号码|联系|[:：\s\d]))|电话手表")


def listing_filter(subject, category):
    """Only catalog nouns may persist. Never store the unparsed question."""
    name = _norm(subject)
    if category == "idle":
        name = {"电器": "家电", "数码产品": "数码", "电子产品": "数码"}.get(name, name)
        if name in IDLE_GROUPS:
            return {"group": name}
        nouns = [name]
        if _MEMORY_OBJECT.fullmatch(name):
            nouns.append(re.sub(r"^(?:折叠|便携|迷你|实木|儿童|厨房)", "", name))
        if any(_GOODS.fullmatch(noun) or any(group.fullmatch(noun) for group in IDLE_GROUPS.values()) for noun in nouns):
            return {"item": name}
    elif category == "sams" and re.fullmatch(GROCERIES, name):
        return {"item": name}
    return {}


def excluded_by(title, name):
    return bool(IDLE_GROUPS[name].search(title)) if name in IDLE_GROUPS else name in title


def _is_item_offer(title, body):
    """The idle bucket also contains requests, housing, social and service messages."""
    heading = _BUYER_INVITATION.sub("", _norm(title))
    detail = _BUYER_INVITATION.sub("", _norm(body))
    full = heading + " " + detail
    if any(pattern.search(heading) for pattern in (ROOM, SPACE, FOUND, LOST, _UNRELATED)):
        return False
    for part in (heading, detail):
        if any(pattern.search(part) for pattern in (WANT, GIFT_SEEKER, _SEEKING)):
            return False
        if _SUPPLY.search(part) or OFFERED_GIFT.search(part):
            return True
    return not any(pattern.search(full) for pattern in (ROOM, SPACE, FOUND, LOST, INVITE, REPAIR, RECIPE, _UNRELATED))


class ListingPage(NamedTuple):
    text: str
    refs: list[dict]
    more: bool = False
    suggested: str | None = None


# 列表的一页最多展示三项。它和后端工具的网络分页独立，后者要先把授权范围内的记录读完整。
def browse_listings(ctx, category: str, start: date | None, end: date, *, offset=0, group=None,
                    item=None, excluded=(), open_only=False) -> ListingPage:
    """Page over authorized, deduplicated rows in Shanghai publication order."""
    label = "闲置" + group if group else _LABEL[category]
    if item:
        label += f"「{item}」"
    if excluded:
        label += "（已排除指定物品）"
    if open_only and start:
        label += "（仅看仍开放的帖子）"
    # 有起始日就按发布历史查，没有则要求当前仍开放。这个区别也会影响下方如何处理已关闭帖子。
    historical = start is not None
    if not historical:
        scope = f"截至 {end}，本小区当前开放的{label}"
    else:
        period = str(start) if start == end else f"{start} 至 {end}"
        scope = f"{period} 本小区发布的{label}"
    try:
        rows = ctx.visible_posts(history=historical, since=start)
    except ToolError as exc:
        if exc.status < 500 and exc.status != 404:
            raise
        return ListingPage(f"{scope}暂时无法完整读取，请稍后再试。", [])

    # 字典按 postId 去重。相同标题可能来自两个邻居，因此不能用标题当唯一标识。
    listings = {}
    for row in rows:
        if row.get("category") != category or row.get("state") not in ("open", "closed"):
            continue
        post_id, title, body = row.get("postId"), row.get("title"), row.get("body") or ""
        if not isinstance(post_id, str) or not post_id or not isinstance(title, str) or not isinstance(body, str):
            continue
        title = title.strip()
        # A phone being sold is a product, but a phone number must never become a listing.
        # 先检查标题能否公开展示。正文也要选出可展示的片段，不能把整篇帖子直接塞进引用。
        if not public_title(_PHONE_PRODUCT.sub("设备", title)):
            continue
        try:
            stamp = datetime.fromisoformat(row.get("createdAt"))
            if stamp.tzinfo is None:
                continue
            # 转成上海时间再比较日期，特别留意午夜附近发布的帖子。
            stamp = stamp.astimezone(SHANGHAI)
        except (TypeError, ValueError, OverflowError):
            continue
        if stamp.date() > end or (historical and stamp.date() < start):
            continue
        if post_id in listings and listings[post_id][0] >= stamp:
            continue
        if category == "idle" and not _is_item_offer(title, body):
            continue
        if excluded:
            full_title = _norm(title)
            if any(excluded_by(full_title, name) for name in excluded):
                continue
        if group or item:
            subject = _norm(re.split(r"附带|赠送|附赠|配有", title, maxsplit=1)[0] or title)
            if group and not IDLE_GROUPS[group].search(subject):
                continue
            if item and item not in subject:
                continue
            if item and category == "idle" and not _role_supported("闲置" + item, subject, _norm(body), category, historical):
                continue
            if category == "idle" and (_PARTS.search(subject) or _accessory_listing("", subject, body)):
                continue
        full = title + " " + body
        # 标记关闭既看状态也看撤下、结束等文字。历史页可以展示，但要明确标出“已关闭”。
        closed = row["state"] == "closed" or RETIRED.search(full) or _FINISHED.search(full)
        if closed and (not historical or open_only):
            continue
        quote = next((c for c in _public_clauses(body) if public_title(c)), title)
        ref = {"postId": post_id, "title": title, "createdAt": row["createdAt"], "quote": quote}
        listings[post_id] = (stamp, ref, bool(closed))

    # 同一时刻发布的记录按 ID 再排一次，确保数据没变时翻页顺序稳定。
    ordered = sorted(listings.values(), key=lambda x: (x[0], x[1]["postId"]), reverse=True)
    page = ordered[offset:offset + 3]
    if not page:
        if offset:
            return ListingPage(f"{scope}没有更多了。可以换个日期看看。", [])
        # 空结果时建议放宽时间范围。这里只留下建议，等用户同意再查。
        suggestion = "最近七天" if start == end else "最近三十天"
        if start and (end - start).days >= 29:
            suggestion = None
        hint = f"要看看{suggestion}的{label}吗？" if suggestion else "可以换个日期再查。"
        return ListingPage(f"{scope}暂时没有符合条件的帖子。{hint}", [], suggested=suggestion)

    lines = [f"{scope}共 {len(ordered)} 条。"]
    refs = []
    for stamp, ref, closed in page:
        when = stamp.strftime("%H:%M" if start == end else "%Y-%m-%d %H:%M")
        lines.append(f"{when} 《{ref['title']}》" + ("（已关闭）" if closed else ""))
        refs.append(ref)
    # 还有剩余记录才展示翻页提示，more 随结果一起交给 post_skill 供下一轮判断。
    more = len(ordered) > offset + len(page)
    if more:
        lines.append("还有更多，回复「下一页」继续看。")
    return ListingPage("\n".join(lines), refs, more)
