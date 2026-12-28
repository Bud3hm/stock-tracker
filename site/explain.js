// يفسر القرار بأرقامه ويقرأ سجل قرارات المالك. إجابات محسوبة من البيانات، لا نص مولّد.
import { chance } from "./advice.js";

const n = (value, digits = 0) => `\u2066${value.toLocaleString("en-US", { maximumFractionDigits: digits })}\u2069`;
const p = (value, digits = 0) => `\u2066${value.toLocaleString("en-US", { maximumFractionDigits: digits })}%\u2069`;
const has = (value) => value !== null && value !== undefined;
const mark = (value) => has(value) && value !== 0 ? (value > 0 ? "\u2066+1\u2069" : "\u2066-1\u2069") : "0";
const QUARTERS = { 1: "جيد", 0: "متساوٍ", "-1": "سيئ" };
const LEVEL = { good: "جيد", neutral: "محايد", weak: "ضعيف", bad: "سيئ" };
const negative = (level) => level === "weak" || level === "bad";

function reasons(c, limits) {
  const a = c.advice, s = a.signals, o = c.outlook;
  const lines = [
    `قوة الشركة ${mark(s.score)}: درجتها ${n(c.score)} من 100. القوي فوق ${n(limits[1])}، والضعيف حتى ${n(limits[0])}.`,
    has(s.profit)
      ? `الأرباح القادمة ${mark(s.profit)}: احتمال تحسن ربح الربع القادم ${p(o.profit_1)}${o.sure ? " (توقع واثق)" : " (ترجيح)"}. ${o.quarters ? `آخر 4 أرباع: ${o.quarters.map((q) => QUARTERS[q]).join("، ")} (الأحدث أولًا). ` : ""}وأهم ما يحدده مقارنة الربح الحالي بربح الربع نفسه من السنة السابقة.`
      : "الأرباح القادمة 0: لا نسبة، لأن الأرباع أو السعر ناقص.",
    `اتجاه السهم ${mark(s.trend)}: سعره ${a.trend_gap >= 0 ? "أعلى" : "أقل"} من متوسط آخر 10 أشهر بنسبة ${p(Math.abs(a.trend_gap), 1)}. يُحسب صاعدًا أو هابطًا بعد 3%.`,
    has(a.price_gap)
      ? `السعر مقارنة بأرباحها ${mark(s.price)}: ${a.price_gap >= 0 ? "أغلى" : "أرخص"} من المعتاد في تاريخها بنسبة ${p(Math.abs(a.price_gap))}، بأسعار سابقة خُصمت منها التوزيعات. هذا يُظهر الشركات كثيرة التوزيع أغلى قليلًا. يُحسب غاليًا أو رخيصًا بعد 15%.`
      : `السعر مقارنة بأرباحها ${mark(s.price)}: ${s.price === -1 ? "الشركة خاسرة في آخر سنة." : "تاريخها لا يكفي للمقارنة."}`,
  ];
  return [...lines, `المجموع ${n(a.points)} من 4، فالقرار ${LEVEL[a.level]}.`];
}

function changes(c) {
  const a = c.advice, s = a.signals, lines = [];
  if (has(a.trend_up) && s.trend < 1) lines.push(`يتحسن الاتجاه إذا تجاوز السهم ${n(a.trend_up, 2)} هذا الشهر.`);
  if (has(a.trend_down) && s.trend > -1) lines.push(`يسوء الاتجاه إذا نزل تحت ${n(a.trend_down, 2)} هذا الشهر.`);
  lines.push(s.profit === 1 ? "إعلان ربع سيئ قد يقلب إشارة الأرباح." : "إعلان ربع جيد قد يحسن إشارة الأرباح.");
  lines.push("الجيد يحتاج نقطة فأكثر، والمحايد صفر، والضعيف سالب 1 أو 2، والسيئ أقل. وتغير السعر قد يحرك أكثر من إشارة.");
  return lines;
}

function risks(c, evidence) {
  const lines = [], row = evidence.levels[c.advice.level]["6"];
  if (c.advice.caution) lines.push(c.advice.caution);
  if (c.advice.signals.trend === -1) lines.push("السهم في اتجاه هابط الآن.");
  if (c.advice.signals.price === -1) lines.push(c.pe ? "السهم غالٍ مقارنة بتاريخه." : "الشركة خاسرة في آخر سنة.");
  if (has(c.verified)) lines.push(`${p(c.verified)} فقط من أرقامها الأساسية أكدها مصدران.`);
  if (c.advice.proven) lines.push(`في الحالات المشابهة ارتفع ${p(row.up)} من الأسهم بعد 6 أشهر، ومتوسط العائد ${p(row.mean, 1)}.`);
  const low = c.outlook.price.find((x) => x.months === 6)?.low;
  if (has(low)) lines.push(`السيناريو السلبي بعد 6 أشهر: ${n(low, 1)}. ونزل نحو ربع الحالات تحته.`);
  return lines;
}

function trust(c, evidence) {
  if (!c.advice.proven) return ["لم يثبت القرار على البنوك والتأمين: الحالات قليلة والنتيجة قد تكون صدفة. تعامل معه كتجربة."];
  const level = c.advice.level, row = evidence.levels[level]["6"], check = evidence.check["6"];
  return [
    `${p(chance(level, evidence))} من ${n(row.cases)} حالة مشابهة ${negative(level) ? "كانت أضعف من" : "تفوقت على"} السوق بعد 6 أشهر.`,
    `القياس على ${n(evidence.companies)} شركة. تفوقت القرارات الإيجابية على السلبية في ${n(check.dates_better)} من ${n(check.dates)} تاريخًا.`,
    "القياس تجريبي: السنوات المقاسة هابطة، ولا يشمل الشركات المشطوبة ولا الأخبار.",
  ];
}

export function questions(c, evidence, limits) {
  return [
    ["لماذا هذا القرار؟", reasons(c, limits)],
    ["ما الذي يغيّره؟", changes(c)],
    ["ما أكبر خطر؟", risks(c, evidence)],
    ["هل أثق في النسبة؟", trust(c, evidence)],
  ];
}

/* ---------- سجل قرارات المالك ---------- */

export const ACTIONS = { buy: "اشتريت", add: "زدت", hold: "انتظرت", trim: "خففت", exit: "خرجت" };
const SIDE = { buy: "buy", add: "buy", hold: "wait", trim: "stop", exit: "stop" };
const DAY = 86_400_000;
export const MIN_DAYS = 30, MIN_ENTRIES = 5;

// "لا تدخل" ثم الانتظار = موافقة
export const followed = (entry) => SIDE[entry.action] === entry.tone
  || (entry.action === "hold" && entry.tone === "stop" && !entry.inside);

export function habits(journal, prices, now) {
  const judged = journal.filter((e) => e.action !== "hold" && prices[e.symbol]
    && now - Date.parse(e.date) >= MIN_DAYS * DAY).map((e) => ({
    ...e, right: SIDE[e.action] === "buy" ? prices[e.symbol] > e.price : prices[e.symbol] < e.price }));
  const agreed = journal.filter(followed).length;
  const score = (rows) => ({ right: rows.filter((r) => r.right).length, total: rows.length });
  return {
    total: journal.length, agreed,
    withSystem: score(judged.filter(followed)), against: score(judged.filter((e) => !followed(e))),
    addedAtLoss: journal.filter((e) => e.action === "add" && e.gain < 0).length,
    heldPastLimit: journal.filter((e) => e.action === "hold" && e.inside && e.gain <= -e.limit).length,
    soldStrong: journal.filter((e) => SIDE[e.action] === "stop" && e.tone === "buy").length,
  };
}

export function habitLines(h) {
  const lines = [`سجلت ${n(h.total)} قرارًا، ووافقت النظام في ${n(h.agreed)}.`];
  if (h.total < MIN_ENTRIES) return [...lines, `أحتاج ${n(MIN_ENTRIES)} قرارات على الأقل قبل أن أصف أسلوبك.`];
  if (h.addedAtLoss) lines.push(`زدت وأنت خاسر ${n(h.addedAtLoss)} مرة. القياس لا يدعم ذلك: أغلب الأسهم لم تعد إلى سعر الشراء خلال سنة.`);
  if (h.heldPastLimit) lines.push(`انتظرت بعد حد خسارتك ${n(h.heldPastLimit)} مرة.`);
  if (h.soldStrong) lines.push(`بعت والإشارات جيدة ${n(h.soldStrong)} مرة.`);
  for (const [name, r] of [["حين وافقت النظام", h.withSystem], ["حين خالفته", h.against]]) {
    if (r.total) lines.push(`${name}: تحرك السعر لصالحك في ${n(r.right)} من ${n(r.total)} قرارًا مضى عليه شهر.`);
  }
  if (!h.withSystem.total && !h.against.total) lines.push("لم يمضِ شهر على أي شراء أو بيع بعد، فلا حكم على النتائج.");
  return lines;
}
