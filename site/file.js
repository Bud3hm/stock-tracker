// ملف التحليل: نص يُرفع لمن يحلل الشركة. من بيانات السوق فقط، ولا يقرأ المحفظة أو سجل القرارات.
const MARKS = { c: "مؤكد", s: "مصدر واحد", d: "مختلف عليه" };
const NAMES = { revenue: "الإيرادات", net_income: "صافي الربح", operating_cash: "التدفق النقدي التشغيلي",
  operating_income: "الربح التشغيلي", assets: "الأصول", equity: "حقوق الملكية", debt: "الديون" };
const ENTRY = { good: "ادخل تدريجيًا", neutral: "انتظر", weak: "لا تدخل الآن", bad: "ابتعد" };
const has = (v) => v !== null && v !== undefined;
const show = (v, suffix = "") => has(v) ? `${v}${suffix}` : "غير متوفر";
const million = (v) => has(v) ? (v / 1e6).toFixed(1) : "غير متوفر";

export const markName = (mark) => MARKS[mark] ?? "غير مفحوص";

export function companyFile(c, data) {
  const k = data.confidence, o = c.outlook, a = c.advice, q = c.history, keys = Object.keys(q.items);
  const row = (cells) => `| ${cells.join(" | ")} |`;
  const odds = a && a.proven ? `${k.advisor.levels[a.level]["6"].beat}% تفوق على السوق بعد 6 أشهر (ليست احتمال ربح)` : "بلا نسبة (تجريبي)";
  return [
    `# ملف تحليل: ${c.name} (${c.symbol})`, "",
    `- آخر تحديث: ${data.generated_at}`,
    `- السعر: ${show(c.price)} ريال، بتاريخ ${show(c.price_date)}. متأخر وليس لحظيًا`,
    `- النموذج: ${c.model}. القوائم حتى ${show(c.period)}`,
    `- الدرجة: ${show(c.score)} من 100 (أداء مالي فقط، لا تتضمن السعر)`,
    `- مكرر الربح: ${show(c.pe)}، القيمة الدفترية: ${show(c.pb)}`,
    `- نطاق القيمة: ${c.fair ? `${c.fair.low} إلى ${c.fair.high}، الأساسي ${c.fair.base} (تقدير لم يثبت أنه يتنبأ بالسعر)` : `غير متوفر: ${c.fair_reason ?? "لم يُحسب"}`}`,
    `- احتمال زيادة ربح الربع القادم: ${show(o.profit_1, "%")}${has(o.profit_1) ? (o.sure ? " (واثق)" : " (ترجيح)") : ""}`,
    `- القرار لمن لم يدخل: ${a ? `${ENTRY[a.level]}، ${a.points} من 4، ${odds}` : "غير متوفر"}`,
    ...(a?.caution ? [`- تحذير: ${a.caution}`] : []), "",
    "## الأرباع (مليون ريال)", "",
    row(["الربع", ...keys.map((key) => NAMES[key])]), row(["---", ...keys.map(() => "---")]),
    ...q.periods.map((p, i) => row([p, ...keys.map((key) => {
      const v = q.items[key].values[i];
      return has(v) ? `${million(v)} (${markName(q.items[key].marks[i])})` : "غير متوفر";
    })])), "",
    "مؤكد: مصدران متفقان ضمن 1%، أو وُجد الرقم في القوائم الرسمية. مختلف عليه: لا تعتمد عليه دون الإفصاح.", "",
    "## مجموع الأرباع مقابل السنة في Yahoo (مليون ريال)", "",
    ...(!q.annual ? ["تعذر الفحص."] : !q.annual.length ? ["لا سنة مكتملة للمقارنة."] : [
      row(["السنة المنتهية", "البند", "مجموع الأرباع", "السنوي", "النتيجة"]), row(["---", "---", "---", "---", "---"]),
      ...q.annual.map((y) => row([y.year, y.item, million(y.quarters), million(y.annual),
        y.ok ? "متطابق" : `مختلف ${show(y.gap, "%")}`]))]), "",
    ...(c.sector_metrics.length ? ["## مؤشرات القطاع (مصدر واحد)", "", ...c.sector_metrics.map((m) => `- ${m.title}: ${show(m.value, "%")}`), ""] : []),
  ].join("\n");
}

export function save(name, text) {
  // العلامة الأولى حتى تفتح العربية صحيحة في كل البرامج
  const url = URL.createObjectURL(new Blob(["\uFEFF", text], { type: "text/plain;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
