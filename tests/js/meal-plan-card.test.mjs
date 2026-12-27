import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const card = require("../../app/static/meal-plan-card.js");

const plan = {
  scope: "week",
  start_date: "2026-12-28",
  end_date: "2027-01-03",
  average_totals: { calories_kcal: 1900, protein_g: 120 },
  unique_recipe_count: 30,
  reference_profile: true,
  reference_profile_note: "当前餐单按系统参考画像估算",
  days: [
    {
      date: "2026-12-28",
      weekday_label: "周一",
      day_type_label: "普通日",
      totals: { calories_kcal: 1880, protein_g: 118 },
      meals: [
        { slot: "breakfast", slot_label: "早餐", recipe_id: 1, title: "燕麦牛奶杯", calories_kcal: 380, protein_g: 18 },
        { slot: "breakfast", slot_label: "早餐", recipe_id: 2, title: "番茄炒蛋", calories_kcal: 260, protein_g: 18 },
        { slot: "lunch", slot_label: "午餐", recipe_id: 3, title: "香煎三文鱼", calories_kcal: 380, protein_g: 38 },
        { slot: "lunch", slot_label: "午餐", recipe_id: 4, title: "紫菜蛋花汤", calories_kcal: 110, protein_g: 9 },
        { slot: "lunch", slot_label: "午餐", recipe_id: 5, title: "蛋炒饭", calories_kcal: 430, protein_g: 18 },
        { slot: "dinner", slot_label: "晚餐", recipe_id: 6, title: "麻婆豆腐", calories_kcal: 360, protein_g: 24 },
        { slot: "dinner", slot_label: "晚餐", recipe_id: 7, title: "凉拌黄瓜", calories_kcal: 80, protein_g: 3 },
      ],
    },
  ],
  shopping: {
    count: 2,
    need_to_buy_count: 2,
    items: [
      { name: "鸡蛋", amount: "2", unit: "个", in_pantry: false },
      { name: "葱", amount: "1", unit: "根", in_pantry: true },
    ],
  },
  disclaimer: "营养数字为估算，仅供参考。",
};

test("周餐视图按早餐/午餐/晚餐聚合同一餐的多道菜", () => {
  const view = card.buildViewModel(plan);
  assert.equal(view.scope, "week");
  assert.equal(view.title, "12月28日 – 1月3日");
  assert.equal(view.days[0].weekday, "周一");
  assert.equal(view.days[0].main[0].length, 2);
  assert.equal(view.days[0].main[1].length, 3);
  assert.equal(view.days[0].main[2].length, 2);
  assert.ok(view.chips.includes("共 30 种菜"));
  assert.ok(view.referenceNote.includes("参考画像"));
});

test("复制文本保留餐次和多道菜、且不含人份/份数写法", () => {
  const text = card.formatPlanText(plan);
  assert.ok(text.includes("【一周餐单】12月28日 – 1月3日"));
  assert.ok(text.includes("早餐：燕麦牛奶杯 + 番茄炒蛋"));
  assert.ok(text.includes("午餐：香煎三文鱼 + 紫菜蛋花汤 + 蛋炒饭"));
  assert.ok(text.includes("晚餐：麻婆豆腐 + 凉拌黄瓜"));
  assert.ok(text.includes("参考画像"));
  assert.ok(!text.includes("人份"));
  assert.ok(!text.includes("菜谱 id"));
});

test("旧版单日单菜结构仍可渲染，异常输入返回 null", () => {
  const single = {
    scope: "day",
    meals: [
      { slot: "breakfast", slot_label: "早餐", title: "香蕉燕麦饼", calories_kcal: 300, protein_g: 12 },
      { slot: "lunch", slot_label: "午餐", title: "番茄炒蛋", calories_kcal: 260, protein_g: 18 },
    ],
    totals: { calories_kcal: 560, protein_g: 30 },
    disclaimer: "估算",
  };
  const view = card.buildViewModel(single);
  assert.equal(view.scope, "day");
  assert.equal(view.meals.length, 2);
  assert.ok(card.formatPlanText(single).includes("早餐：香蕉燕麦饼"));
  assert.equal(card.buildViewModel(null), null);
  assert.equal(card.buildViewModel({ scope: "week", days: [] }), null);
  assert.equal(card.buildViewModel({ scope: "day", meals: [] }), null);
});

test("导出表格 CSV 含 BOM、表头、七天与多道菜", () => {
  const csv = card.buildCsvText(plan);
  assert.ok(csv.startsWith("\ufeff"));
  assert.ok(csv.includes('"日期","星期","餐次","菜品","热量(kcal)","蛋白质(g)"'));
  assert.ok(csv.includes('"2026-12-28","周一","早餐","燕麦牛奶杯"'));
  assert.ok(csv.includes('"2026-12-28","周一","午餐","蛋炒饭"'));
});

test("偏好标签与已应用偏好进入视图", () => {
  const view = card.buildViewModel({
    ...plan,
    applied_preferences: ["省钱平价", "快手省时"],
  });
  assert.deepEqual(view.preferences, ["省钱平价", "快手省时"]);
  assert.ok(view.chips.some((chip) => chip.includes("偏好：省钱平价 · 快手省时")));
});
