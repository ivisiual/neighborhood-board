"""Conservative item-name matching for a resident asking to borrow a physical item."""
import json
import re
from functools import lru_cache
from pathlib import Path


MODEL = Path(__file__).resolve().parents[1] / "profiles/meal_ordering/post_loan_entities.json"
# Parse only bounded requests. Unrecognized words stay in the subject so a loose
# substring cannot silently discard a material, model number or another constraint.
BORROW = re.compile(r"(?:借(?:我|给我)?|求借|借用)(?:用|到)?\s*(?:一[把个台辆件本张部套根条块只支盏]|个)?")
END = re.compile(r"(?:可以吗|行不行|有没有|附近有吗|有吗|在哪借|可以外借吗|吗|呢|呀|啊|吧|[，,。？！?!\s])+$")
WEEKEND = re.compile(r"周末|双休|星期[六日天]|周[六日天]|礼拜[六日天]")
NO_WEEKEND = re.compile(r"只[在限]?工作日|仅[在限]?工作日|周末(?:不[能可便外]?借|没空|不行|不外借|不可用)|周六日不借")
ACCESSORY = re.compile(r"配件|零件|收纳袋|防雨罩|保护套|保护壳|内胆|底座|刀片|锯片|电池|挂绳|"
                       r"数据线|电源线|充电线|软管|滤芯|气针|针头|镜头盖|三脚架|幕布|遥控器|隔热垫|转接头|把手|灯泡")
INCLUDED = re.compile(r"附送|附带|附赠|配有|自带|随附|连同|含(?:有)?")
IMITATION = re.compile(r"玩具(?!收纳)|仿真|模型|摆件")
PURPOSE_DENIAL = re.compile(r"(?:不能|不可|不要|不准|不适合|不用于|禁止|无法|严禁)(?:用来|拿来|用于|用以)?$")
DESCRIPTION = re.compile(r"家用|电动|便携|迷你|折叠|桌面|闲置|二手|九成新|全新|小区")
TAIL = re.compile(r"(?:有需要的|欢迎|有偿|免费|仅供|可以|可外借|可出借|可借|可短借|短借|外借|出借|借给|借用|[，,。；;！!]).*$")


@lru_cache(maxsize=1)
def _model():
    return json.loads(MODEL.read_text(encoding="utf-8"))


# 先把借物请求拆成物品、用途和是否要求周末可借。下方 loan_evidence 再核对帖子证据。
def loan_request(query, model=None):
    """Return (whole item name, supported purpose, weekend) for a positive loan request."""
    if "借" not in query:
        return None
    match = BORROW.search(query)
    if not match:
        return None
    text = END.sub("", query[match.end():]).strip()
    model = _model() if model is None else model
    purpose = None
    # 用途可能写在物品前面，也可能在句尾。提取后仍要保留完整物品名，避免只凭一个字匹配。
    for group in model["purposes"]:
        prefix_purpose = any(word in query[:match.start()] for word in group["phrases"])
        for word in group["phrases"]:
            if text.endswith(word):
                text = text[:-len(word)].rstrip("用去来，, ")
                purpose = group["id"]
                break
        if prefix_purpose:
            purpose = group["id"]
        if purpose:
            break
    # 剩下的文字无法当作一个明确物品名时交还给调用方，不在这里猜。
    if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]{2,16}", text):
        return None
    return text, purpose, bool(WEEKEND.search(query))


def _name_forms(name, model):
    forms = {name}
    for equivalent in model["aliases"]:
        if name in equivalent:
            forms.update(equivalent)
    for left, right in model["suffixes"]:
        for old, new in ((left, right), (right, left)):
            if len(name) >= len(old) + 2 and name.endswith(old):
                forms.add(name[:-len(old)] + new)
    return forms


# 两个布尔值分别表达候选能否继续考虑，以及标题里的物品名是否直接吻合。
def loan_evidence(request, title, public_body, model=None):
    """Return (eligible, matched). Eligibility also constrains the older lexical path."""
    name, purpose, weekend = request
    # 用户明确要求周末，原帖又明确说周末不借，即便物品名称相同也要排除。
    if weekend and NO_WEEKEND.search(title + "。" + public_body):
        return False, False
    if IMITATION.search(title) and not IMITATION.search(name):
        return False, False
    if purpose:
        model = _model() if model is None else model
        phrases = next(group["phrases"] for group in model["purposes"] if group["id"] == purpose)
        evidence = title + "。" + public_body
        occurrences = [match for phrase in phrases for match in re.finditer(re.escape(phrase), evidence)]
        # 指定用途需要有正面证据，不能仅仅因为正文出现用途关键词就通过。
        if not occurrences or any(PURPOSE_DENIAL.search(evidence[:m.start()]) for m in occurrences):
            return False, False
    listing = TAIL.sub("", title).strip()
    # 留心整机与配件。“借电饭锅”和“出借电饭锅内胆”只共享部分文字，不能据此认定找到了。
    accessory = ACCESSORY.search(listing)
    if accessory and not ACCESSORY.search(name) and not INCLUDED.search(listing[:accessory.start()]):
        return False, False
    if not listing:
        return True, False
    model = _model() if model is None else model
    # With an independently attested use, a colloquial size prefix can be omitted
    # (e.g. "小剪刀剪布" and "裁缝剪刀"). Other qualifiers are kept in the name.
    names = _name_forms(name, model)
    if purpose and name.startswith("小") and len(name) >= 3:
        names.update(_name_forms(name[1:], model))
    # A qualifying title ends with the item or begins with the item plus a stated
    # included accessory. In particular "电饭锅" cannot match "电饭锅内胆".
    listed_name = DESCRIPTION.sub("", INCLUDED.split(listing, maxsplit=1)[0]).strip()
    return True, any(listed_name.endswith(n) for n in names)
