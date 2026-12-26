// القرار حسب وضع المالك. دوال صافية بلا شبكة: أرقام المحفظة لا تغادر الجهاز.
// النسب من advisor_table.json. تقسيم الشراء وحد الخسارة قواعد حذر، وليست نسبًا مقاسة.

export const LIMITS = [10, 15, 20];
export const SIGNALS = {
  score: ["قوة الشركة", "قوية", "متوسطة", "ضعيفة"],
  profit: ["الأرباح القادمة", "يُتوقع تحسنها", "غير واضحة", "يُتوقع تراجعها"],
  trend: ["اتجاه السهم", "صاعد", "مستقر", "هابط"],
  price: ["السعر مقارنة بأرباحها", "رخيص", "عادي", "غالٍ"],
};

export const signalText = (name, value) => value === null || value === undefined ? "ناقصة"
  : SIGNALS[name][value > 0 ? 1 : value < 0 ? 3 : 2];

const ENTRY = {
  strong: ["ادخل تدريجيًا", "buy", "قسّم مبلغك 3 أجزاء: ثلث الآن، وثلث بعد شهر إذا بقي القرار قويًا أو جيدًا، وثلث بعد إعلان الربع القادم إذا بقي كذلك."],
  good: ["ادخل بجزء صغير", "buy", "ثلث المبلغ فقط الآن. زد إذا صار القرار قويًا، أو بقي جيدًا بعد إعلان الربع القادم."],
  neutral: ["انتظر", "wait", "لا أفضلية واضحة. راقبه حتى يصير القرار جيدًا أو قويًا."],
  weak: ["لا تدخل الآن", "stop", "الإشارات السلبية أكثر. راجعه بعد إعلان الربع القادم."],
  bad: ["ابتعد", "stop", "أغلب الإشارات سلبية."],
};

// نسبة القرار: كم مرة صدق المستوى نفسه في السوق. للسلبي: كم مرة كان السهم أضعف من السوق
export function chance(level, evidence) {
  const beat = evidence?.levels?.[level]?.["6"]?.beat;
  if (beat === undefined) return null;
  return level === "weak" || level === "bad" ? 100 - beat : beat;
}

export function entry(level) {
  const [title, tone, plan] = ENTRY[level];
  return { title, tone, plan };
}

export function holding(level, gain, limit, evidence) {
  const bad = level === "weak" || level === "bad", up = level === "strong" || level === "good";
  const after = evidence.gain_10, loss = evidence.loss[limit];
  if (gain <= -limit) {
    const fact = `بعد خسارة ${limit}% عاد السهم إلى سعر الشراء خلال 6 أشهر في ${loss["6"].back_to_entry}% من الحالات، وخلال سنة في ${loss["12"].back_to_entry}%.`;
    return up ? { title: "خفف النصف ولا تزد", tone: "stop", plan: `وصلت حد خسارتك مع أن إشارات الشركة جيدة. ${fact}` }
      : { title: "اخرج", tone: "stop", plan: `وصلت حد خسارتك ولا إشارات تدعم البقاء. ${fact}` };
  }
  if (level === "bad") return { title: "اخرج", tone: "stop", plan: "أغلب الإشارات سلبية. اخرج دفعة واحدة، أو على دفعتين خلال شهر." };
  if (gain >= 10) {
    const facts = after[bad ? "bad" : "good"]["6"];
    if (bad) return { title: "خفف النصف وخذ ربحًا", tone: "stop", plan: `أسهم ربحت 10% وإشاراتها ضعيفة نزلت بعدها تحت سعر الشراء في ${facts.below_entry}% من الحالات خلال 6 أشهر.` };
    if (up) return { title: "احتفظ، ويمكنك الزيادة", tone: "buy", plan: `زد بثلث مركزك كحد أعلى. أسهم ربحت 10% وإشاراتها جيدة أعطت بعدها ${facts.mean}% في المتوسط خلال 6 أشهر، لكن ${facts.below_entry}% منها نزلت تحت سعر الشراء.` };
    return { title: "احتفظ ولا تزد", tone: "wait", plan: "أنت رابح والإشارات محايدة. خفف إذا صار القرار ضعيفًا." };
  }
  if (bad) return { title: "خفف النصف", tone: "stop", plan: "الإشارات السلبية أكثر. اخرج من الباقي إذا صار القرار سيئًا أو وصلت حد خسارتك." };
  if (gain < 0) return { title: "احتفظ ولا تزد", tone: "wait", plan: `لا تزد وأنت خاسر لتخفض متوسط السعر. حد الخروج عند ${limit}%.` };
  if (level === "strong") return { title: "احتفظ، ويمكنك الزيادة", tone: "buy", plan: "زد بثلث مركزك كحد أعلى، ثم انتظر إعلان الربع القادم." };
  return { title: "احتفظ ولا تزد", tone: "wait", plan: level === "good" ? "زد فقط إذا صار القرار قويًا." : "انتظر. خفف إذا صار القرار ضعيفًا." };
}

export const gainOf = (price, cost) => 100 * (price / cost - 1);

// ثلاث دفعات بأسهم كاملة. لا تُعرض إن لم يكفِ المبلغ لسهم في كل دفعة
export function tranches(budget, price) {
  const each = Math.floor(budget / 3 / price);
  return each >= 1 ? { shares: each, amount: each * price } : null;
}
