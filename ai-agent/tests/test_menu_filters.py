import unittest
from dataclasses import asdict

from menu_filters import MenuFilters, is_filter_followup, parse_menu_filters, parse_menu_update


def offer(title, fen):
    return {"title": title, "unitPriceFen": fen}


class MenuFilterTest(unittest.TestCase):
    def test_resident_question_against_d001_saturday_offers(self):
        lunch = [offer("扬州炒饭", 1750), offer("杏鲍菇素炒面", 1450)]
        dinner = [offer("山药玉米排骨汤饭", 2350), offer("咖喱土豆鸡饭", 1950)]
        filters = parse_menu_filters("有什么好吃的素菜 15元以下的")
        self.assertEqual(filters.describe(), "不超过15元、素菜")
        self.assertEqual([row for row in lunch + dinner if filters.matches(row)], lunch[1:])

    def test_money_operators_intervals_and_colloquial_yuan(self):
        cases = {
            "15元以下": (None, 1500), "不要超过十五块": (None, 1500),
            "每份预算１２．５０元": (None, 1250), "低于十二块五": (None, 1249),
            "少于12元零五分": (None, 1204), "不到十二点零五元": (None, 1204),
            "≤15元": (None, 1500), "<15": (None, 1499), "预算0元": (None, 0),
            "至少十五块五毛五分": (1555, None), "大于十块": (1001, None),
            "预算15元以上": (1500, None), "15块起": (1500, None), "≥10": (1000, None),
            "十元到十五元": (1000, 1500), "12.5—15.99元": (1250, 1599),
            "预算10至15": (1000, 1500), "超过10元且不超过15块": (1001, 1500),
        }
        for query, (low, high) in cases.items():
            with self.subTest(query=query):
                self.assertEqual(parse_menu_filters(query), MenuFilters(low, high))

    def test_boundaries_and_unknown_prices(self):
        constraint = parse_menu_filters("不低于十元且低于十五元")
        for price in (1000, 1499):
            self.assertTrue(constraint.matches(offer("家常小炒", price)))
        for price in (999, 1500, True, None, "12", 1499.0, -1):
            with self.subTest(price=price):
                self.assertFalse(constraint.matches(offer("家常小炒", price)))
        self.assertFalse(parse_menu_filters("20元以上且低于10元").matches(offer("饭", 1500)))

    def test_no_spurious_budget_from_dates_counts_or_penalties(self):
        for text in ("明天两份", "下周10到15号", "三至五份", "不超过15人", "迟到罚20元吗", "15分钟以内", "15.001元以下"):
            with self.subTest(text=text):
                self.assertFalse(parse_menu_filters(text).active)

    def test_vegetarian_candidates_require_positive_title_evidence(self):
        filters = parse_menu_filters("想吃素的")
        for title in ("时蔬饭", "西兰花豆腐杂粮饭", "南瓜鹰嘴豆咖喱饭", "香干毛豆杂粮饭", "家常地三鲜盖饭", "香菇青菜水饺"):
            with self.subTest(title=title):
                self.assertTrue(filters.matches(offer(title, 1600)))
        for title in ("香煎鲈鱼时蔬饭", "扬州炒饭", "麻婆豆腐", "青菜肉末", "清炒时蔬配虾皮",
                      "西芹百合虾仁饭", "蚝油生菜", "素菜拼盘加培根", "青菜饺子配肉汤", "招牌套餐", "非素食套餐"):
            with self.subTest(title=title):
                self.assertFalse(filters.matches(offer(title, 1400)))

    def test_vegan_requests_require_a_vegan_label_and_consistent_title(self):
        filters = parse_menu_filters("有没有纯素菜")
        self.assertEqual(filters.diet, "vegan")
        self.assertTrue(filters.matches(offer("全素时蔬饭", 1500)))
        for title in ("时蔬饭", "杏鲍菇素炒面", "鸡蛋炒饭", "纯素芝士面", "全素炒饭加鱼丸"):
            self.assertFalse(filters.matches(offer(title, 1500)))
        for query in ("不想吃素菜", "不是素菜", "不需要纯素", "不要吃素的"):
            with self.subTest(query=query):
                self.assertIsNone(parse_menu_filters(query).diet)

    def test_only_a_filter_change_can_be_a_short_menu_followup(self):
        for text in ("那20元呢", "那20块的呢", "那预算改成20元呢", "我想吃素菜", "那十块到十五块呢？", "纯素的"):
            with self.subTest(text=text):
                self.assertTrue(is_filter_followup(text))
        for text in ("15元以下的玩具", "15元以下的机票", "罚款不超过20元吗", "改成2份", "15号", "那我的订单呢", "我想要" * 20 + "15元以下的机票"):
            with self.subTest(text=text):
                self.assertFalse(is_filter_followup(text))

    def test_new_budget_replaces_old_range_and_remembers_diet(self):
        before = parse_menu_filters("要10到15元的素菜")
        updated = before.updated(parse_menu_filters("那20元呢"))
        self.assertEqual(updated, MenuFilters(None, 2000, "vegetarian"))
        self.assertEqual(updated.updated(parse_menu_filters("全素的")), MenuFilters(None, 2000, "vegan"))
        self.assertEqual(MenuFilters(**asdict(updated)), updated)


class IncrementalMenuUpdateTest(unittest.TestCase):
    def test_add_compatible_constraints_in_either_order(self):
        current = MenuFilters(max_fen=2000)
        with_floor = parse_menu_update("也别低于十二块").apply(current)
        self.assertEqual(with_floor, MenuFilters(min_fen=1200, max_fen=2000))
        self.assertEqual(parse_menu_update("只看15块以内的").apply(with_floor), MenuFilters(1200, 1500))
        full = parse_menu_update("不要肉，换成晚餐呢").apply(with_floor)
        self.assertEqual(full, MenuFilters(1200, 2000, "vegetarian"))
        self.assertEqual(parse_menu_update("预算提到二十五").apply(full), MenuFilters(1200, 2500, "vegetarian"))
        self.assertEqual(parse_menu_update("预算改成30元").apply(full), MenuFilters(None, 3000, "vegetarian"))

    def test_an_explicit_clear_affects_only_the_named_dimension(self):
        old = MenuFilters(1000, 2000, "vegetarian")
        for text in ("荤素都行，预算不变", "不挑荤素", "荤的也可以", "不要求素食了"):
            with self.subTest(text=text):
                edit = parse_menu_update(text)
                self.assertTrue(edit.active and is_filter_followup(text))
                self.assertEqual(edit.apply(old), MenuFilters(1000, 2000))
        for text in ("价格不限，还是素的", "预算不限", "多少钱都行", "不用限价了"):
            with self.subTest(text=text):
                self.assertTrue(is_filter_followup(text))
                self.assertEqual(parse_menu_update(text).apply(old), MenuFilters(diet="vegetarian"))
        self.assertEqual(parse_menu_update("荤素不限，价格也不限").apply(old), MenuFilters())
        self.assertEqual(parse_menu_update("不挑荤素，每份别超过十五块").apply(old), MenuFilters(1000, 1500))

    def test_keep_no_instruction_and_clear_have_distinct_meanings(self):
        old = MenuFilters(1000, 2000, "vegan")
        for text in ("预算不变", "还是原来的预算", "荤素要求不变"):
            with self.subTest(text=text):
                self.assertTrue(parse_menu_update(text).active)
                self.assertTrue(is_filter_followup(text))
                self.assertEqual(parse_menu_update(text).apply(old), old)
        for text in ("我想查我的订单", "不要牛肉，鸡肉可以", "电影院有什么好看的"):
            self.assertFalse(parse_menu_update(text).active)
        for text in ("预算不限的电影票", "别超过十五块的手机壳"):
            self.assertFalse(is_filter_followup(text))
        self.assertTrue(is_filter_followup("只看别超过十五块的"))
        self.assertEqual(parse_menu_filters("推荐点二十块封顶的晚餐").max_fen, 2000)

    def test_later_specific_edits_override_an_in_turn_reset(self):
        old = MenuFilters(1000, 2000, "vegan")
        self.assertEqual(parse_menu_update("荤素都行，还是要纯素").apply(old), old)
        self.assertEqual(parse_menu_update("纯素也好，算了荤素都行").apply(old), MenuFilters(1000, 2000))
        self.assertEqual(parse_menu_update("不限制预算，还是不要超过12块").apply(old),
                         MenuFilters(None, 1200, "vegan"))
        self.assertEqual(parse_menu_update("15块以内，算了价格不限").apply(old), MenuFilters(diet="vegan"))


    def test_general_meat_exclusions_are_distinct_from_naming_one_ingredient(self):
        previous = MenuFilters(max_fen=2000)
        for text in ("换成不带肉的", "我要不含肉的晚餐", "不要加肉", "不要任何肉类", "不放荤菜", "无肉的"):
            with self.subTest(text=text):
                filters = parse_menu_update(text).apply(previous)
                self.assertEqual(filters, MenuFilters(None, 2000, "vegetarian"))
                self.assertFalse(filters.matches(offer("咖喱土豆鸡饭", 1500)))
                self.assertTrue(filters.matches(offer("杏鲍菇素炒面", 1500)))
        for text in ("不带牛肉的", "不要鸡肉", "不含猪肉", "不放肉丝", "无肉末", "不是不含肉的"):
            with self.subTest(text=text):
                self.assertIsNone(parse_menu_update(text).values.diet)

    def test_elliptical_budget_revisions_honor_the_units_and_prior_constraints(self):
        before = MenuFilters(1200, 1500, "vegetarian")
        for text in ("放宽到十八块", "放宽到18元呢", "把预算稍微提高到十八块", "上调到十八元"):
            with self.subTest(text=text):
                self.assertTrue(is_filter_followup(text))
                self.assertEqual(parse_menu_update(text).apply(before), MenuFilters(1200, 1800, "vegetarian"))
        self.assertEqual(parse_menu_update("下限提高到十三块").apply(before), MenuFilters(1300, 1500, "vegetarian"))
        for text in ("放宽到18份", "调高到20摄氏度", "把取餐时间推迟到18点"):
            with self.subTest(text=text):
                self.assertFalse(parse_menu_update(text).active)


    def test_accepting_a_round_amount_relaxes_the_former_strict_boundary(self):
        before = parse_menu_update("今天晚餐每份低于20元有哪些菜").apply(MenuFilters())
        self.assertEqual(before.max_fen, 1999)
        for text in ("那20元也可以", "20块也行", "二十元也能接受"):
            with self.subTest(text=text):
                self.assertTrue(is_filter_followup(text))
                self.assertEqual(parse_menu_update(text).apply(before).max_fen, 2000)
        for text in ("20元的电影票也可以", "20元也可以给我查张票吗"):
            with self.subTest(text=text):
                self.assertFalse(is_filter_followup(text))

    def test_conditional_price_relaxation_belongs_to_the_last_search(self):
        previous = MenuFilters(None, 1500, "vegetarian")
        for text in ("不行就放宽到18块吧", "如果不行，就提高到十八元", "不合适的话就把预算提高到18块"):
            with self.subTest(text=text):
                self.assertTrue(is_filter_followup(text))
                self.assertEqual(parse_menu_update(text).apply(previous), MenuFilters(None, 1800, "vegetarian"))
        for text in ("不行就去看18块的电影", "预算不变，不行就去看电影", "不行就放宽到18份吧",
                     "不行就放宽到18块改买一盒玩具", "不行就素菜"):
            with self.subTest(text=text):
                self.assertFalse(is_filter_followup(text))
