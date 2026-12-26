import { PUBLISHABLE_KEY, SUPABASE_URL } from "./config.js";

const STORE = "stock-monitor-session";
const SCHEMA = 2;
const MODELS = { standard: "عادي", bank: "بنك", insurance: "تأمين" };
const STALE_HOURS = 48;
const main = document.getElementById("main");
const top_ = document.getElementById("top");
let data = null;

// كل نص يمر عبر textContent: المحتوى الخارجي (الأخبار) لا يصبح HTML أبدًا
function h(tag, props = {}, ...children) {
  const svg = ["svg", "g", "rect", "line", "text", "circle", "title", "path"].includes(tag);
  const node = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag)
                   : document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined));
  return node;
}

const missing = (value) => value === null || value === undefined;
// عزل الاتجاه: حتى لا تنقلب التواريخ والنسب السالبة داخل النص العربي
const ltr = (text) => `\u2066${text}\u2069`;
const num = (value, digits = 0, suffix = "") => missing(value) ? "—"
  : ltr(value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + suffix);
const quarterName = (period) => ltr(`Q${Math.ceil(Number(period.slice(5, 7)) / 3)} ${period.slice(2, 4)}`);

/* ---------- الدخول ---------- */

const readSession = () => {
  try { return JSON.parse(localStorage.getItem(STORE)); } catch { return null; }
};
function saveSession(body) {
  localStorage.setItem(STORE, JSON.stringify({
    access: body.access_token, refresh: body.refresh_token,
    expires: Date.now() + body.expires_in * 1000 }));
}

async function auth(grant, body) {
  const response = await fetch(`${SUPABASE_URL}/auth/v1/token?grant_type=${grant}`, {
    method: "POST", body: JSON.stringify(body),
    headers: { apikey: PUBLISHABLE_KEY, "Content-Type": "application/json" } });
  if (response.status >= 500 || response.status === 429) throw new Error("server");
  if (!response.ok) return false;
  saveSession(await response.json());
  return true;
}

async function accessToken() {
  let session = readSession();
  if (!session) return null;
  if (session.expires - Date.now() < 60_000) {
    if (!await auth("refresh_token", { refresh_token: session.refresh })) {
      localStorage.removeItem(STORE);
      return null;
    }
    session = readSession();
  }
  return session.access;
}

async function logout() {
  const session = readSession();
  localStorage.removeItem(STORE);
  data = null;
  if (session) {
    // إلغاء الجلسة على الخادم أيضًا. فشله لا يمنع الخروج من هذا الجهاز
    fetch(`${SUPABASE_URL}/auth/v1/logout?scope=local`, {
      method: "POST", headers: { apikey: PUBLISHABLE_KEY, Authorization: `Bearer ${session.access}` },
    }).catch(() => {});
  }
  render();
}

function loginView() {
  const error = h("p", { class: "error", role: "alert" });
  const email = h("input", { id: "email", type: "email", autocomplete: "username", required: true, dir: "ltr" });
  const password = h("input", { id: "password", type: "password", autocomplete: "current-password", required: true, dir: "ltr" });
  const button = h("button", { class: "primary", type: "submit" }, "دخول");
  const submit = async (event) => {
    event.preventDefault();
    button.disabled = true;
    error.textContent = "";
    try {
      if (await auth("password", { email: email.value.trim(), password: password.value })) return start();
      error.textContent = "البريد أو كلمة المرور غير صحيحة.";
    } catch {
      error.textContent = "تعذر الاتصال. حاول بعد قليل.";
    }
    button.disabled = false;
  };
  return h("section", { class: "login" },
    h("h1", {}, "متابعة الأسهم السعودية"),
    h("p", { class: "muted" }, "موقع خاص. الدخول بحساب مفعّل."),
    h("form", { onsubmit: submit },
      h("label", { for: "email" }, "البريد"), email,
      h("label", { for: "password" }, "كلمة المرور"), password, button, error));
}

/* ---------- البيانات ---------- */

async function loadSnapshot(token) {
  const response = await fetch(
    `${SUPABASE_URL}/rest/v1/site_snapshots?select=payload&order=snapshot_date.desc&limit=1`,
    { headers: { apikey: PUBLISHABLE_KEY, Authorization: `Bearer ${token}` } });
  if (response.status === 401) { localStorage.removeItem(STORE); return "login"; }
  if (!response.ok) throw new Error("server");
  const rows = await response.json();
  return rows.length ? rows[0].payload : "empty";
}

const message = (title, text) => h("section", {}, h("h1", {}, title), h("p", {}, text));

async function start() {
  if (!SUPABASE_URL || !PUBLISHABLE_KEY) {
    main.replaceChildren(message("الموقع غير مهيأ", "لم تُضبط بيانات الاتصال بعد."));
    return;
  }
  try {
    const token = await accessToken();
    const result = token ? await loadSnapshot(token) : "login";
    if (result === "login") data = null;
    else if (result === "empty" || result.schema !== SCHEMA) {
      data = null;
      top_.hidden = false;
      main.replaceChildren(message("لا توجد بيانات لعرضها",
        result === "empty" ? "حسابك غير مفعّل لهذا الموقع، أو لم يُحفظ أول تحديث يومي بعد."
                           : "إصدار البيانات أحدث من الصفحة. أعد تحميلها."));
      return;
    } else data = result;
    render();
  } catch {
    main.replaceChildren(message("تعذر تحميل البيانات", "تحقق من الاتصال ثم أعد تحميل الصفحة."));
  }
}

/* ---------- الصفحات ---------- */

function freshness() {
  const made = new Date(data.generated_at);
  const text = made.toLocaleString("ar-SA-u-ca-gregory-nu-latn",
    { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Riyadh" });
  const old = Date.now() - made > STALE_HOURS * 3600_000;
  return h("p", { class: old ? "notice" : "muted small" },
    old ? `تنبيه: البيانات قديمة. آخر تحديث ${text}.` : `آخر تحديث ${text}. الأسعار متأخرة وليست لحظية.`);
}

const disclaimer = () => h("p", { class: "muted small" },
  "الدرجة تقيس الأرقام المالية فقط ولا يدخل فيها السعر. ليست توصية شراء أو بيع.");

function scoreBar(score) {
  if (missing(score)) return h("span", {}, "—");
  return h("div", { class: "score" }, h("b", {}, num(score)),
    h("div", { class: "track", "aria-hidden": "true" },
      h("svg", { viewBox: "0 0 100 8", preserveAspectRatio: "none" },
        h("rect", { class: "bar", x: 100 - score, y: 0, width: score, height: 8 }))));
}

function fairPlace(c) {
  if (!c.fair) return c.fair_reason ? `بلا نطاق: ${c.fair_reason}` : "—";
  if (missing(c.price)) return "—";
  return c.price < c.fair.low ? "أقل من النطاق" : c.price > c.fair.high ? "أعلى من النطاق" : "داخل النطاق";
}

function rankingView() {
  const body = h("tbody");
  const count = h("p", { class: "muted small", role: "status" });
  const search = h("input", { type: "search", placeholder: "ابحث باسم الشركة أو رمزها", "aria-label": "بحث" });
  const model = h("select", { "aria-label": "نوع الشركة" }, h("option", { value: "" }, "كل الأنواع"),
    [...new Set(data.companies.map((c) => c.model))].map((m) => h("option", { value: m }, MODELS[m] ?? m)));
  const ranks = new Map(data.companies.map((c, i) => [c.symbol, i + 1]));
  const draw = () => {
    const query = search.value.trim();
    const shown = data.companies.filter((c) => (!model.value || c.model === model.value)
      && (!query || c.name.includes(query) || c.symbol.includes(query)));
    count.textContent = `${shown.length} من ${data.companies.length} شركة`;
    body.replaceChildren(...shown.map((c) => h("tr", {},
      h("td", { class: "num" }, String(ranks.get(c.symbol))),
      h("td", {}, h("a", { href: `#/company/${c.symbol}` }, c.name), " ", h("span", { class: "muted small" }, c.symbol)),
      h("td", {}, scoreBar(c.score)),
      h("td", { class: "num" }, num(c.price, 2)),
      h("td", { class: "num wide" }, num(c.pe, 1)),
      h("td", {}, c.outlook.stance ?? "—"),
      h("td", { class: "wide small" }, fairPlace(c)),
      h("td", { class: "num wide" }, num(c.verified, 0, "%")),
      h("td", { class: "wide small" }, c.note || ""))));
  };
  search.addEventListener("input", draw);
  model.addEventListener("change", draw);
  draw();
  const news = data.news === null ? [h("p", {}, "تعذرت قراءة الأخبار في آخر تحديث.")]
    : data.news.length ? [newsList(data.news)] : [h("p", { class: "muted" }, "لا توجد أحداث جوهرية.")];
  return [h("h1", {}, "ترتيب الشركات"), freshness(),
    h("div", { class: "filters" }, search, model),
    h("section", { class: "scroll" }, count, h("table", {},
      h("thead", {}, h("tr", {}, ...[["#"], ["الشركة"], ["الدرجة من 100"], ["السعر"], ["مكرر الربح", 1],
        ["التوقع"], ["السعر والنطاق التقديري", 1], ["أرقام مؤكدة", 1], ["ملاحظة", 1]]
        .map(([t, wide]) => h("th", { scope: "col", class: wide ? "wide" : null }, t)))), body)),
    disclaimer(), h("section", {}, h("h2", {}, "أحداث آخر 14 يومًا"), ...news)];
}

function newsList(items) {
  return h("ul", { class: "plain" }, items.map((n) => h("li", {},
    h("span", { class: "muted small" }, `${ltr(n.date)} · ${n.company} · ${n.event}`), h("br"),
    n.url && n.url.startsWith("https://")
      ? h("a", { href: n.url, target: "_blank", rel: "noopener noreferrer" }, n.title) : n.title)));
}

function barChart(title, rows, key) {
  const W = 320, H = 170, T = 22, B = 26, unit = 1e6;
  const values = rows.map((r) => r[key]);
  if (values.every(missing)) return h("figure", {}, h("figcaption", {}, title), h("p", { class: "muted" }, "غير متوفر"));
  const known = values.filter((v) => !missing(v));
  const high = Math.max(0, ...known), low = Math.min(0, ...known), span = high - low || 1;
  const y = (v) => T + (H - T - B) * (high - v) / span;
  const step = W / rows.length, width = Math.min(24, step - 8);
  const tip = h("p", { class: "tip small muted", "aria-live": "polite" });
  const say = (r) => { tip.textContent = `${quarterName(r.period)}: ${num(missing(r[key]) ? null : r[key] / unit, 1)} مليون ريال`; };
  say(rows.at(-1));
  return h("figure", {}, h("figcaption", {}, `${title} (مليون ريال)`),
    h("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": title, direction: "ltr" },
      rows.map((r, i) => {
        const v = r[key], x = i * step + (step - width) / 2;
        const last = i === rows.length - 1;
        return h("g", { class: "col", tabindex: 0, role: "img",
            "aria-label": `${quarterName(r.period)}: ${num(missing(v) ? null : v / unit, 1)}`,
            onpointerenter: () => say(r), onfocus: () => say(r), onclick: () => say(r) },
          h("rect", { class: "hit", x: i * step + 1, y: 1, width: step - 2, height: H - 2 }),
          missing(v) ? null : h("path", { class: "bar", d: roundBar(x, y(0), width, y(v)) }),
          last && !missing(v) ? h("text", { class: "strong", x: Math.min(x + width / 2, W - 22),
            y: v >= 0 ? y(v) - 6 : Math.min(y(v) + 14, H - B + 8), "text-anchor": "middle" }, num(v / unit)) : null,
          h("text", { x: x + width / 2, y: H - 4, "text-anchor": "middle" },
            i % 2 === (rows.length - 1) % 2 ? quarterName(r.period) : ""));
      }),
      h("line", { class: "axis", x1: 0, x2: W, y1: y(0), y2: y(0) })), tip);
}

// الطرف البعيد عن الصفر فقط مستدير
function roundBar(x, zero, width, end) {
  const r = Math.min(4, Math.abs(zero - end)), s = end <= zero ? 1 : -1;
  return `M${x},${zero}V${end + s * r}Q${x},${end} ${x + r},${end}H${x + width - r}Q${x + width},${end} ${x + width},${end + s * r}V${zero}Z`;
}

const QUARTERS = { 1: "جيد", 0: "متساوٍ", "-1": "سيئ" };

function outlookView(c) {
  const o = c.outlook, check = data.confidence.outlook.price;
  const last = c.quarters.slice(-4).reverse();
  return h("section", {}, h("h2", {}, "التوقع"),
    o.quarters ? [h("p", {}, "التوقع: ", h("b", {}, o.stance ?? "غير متاح، النمط نادر"), ". ",
        missing(o.profit_1) ? "" : `تحسن ربح الربع القادم عن السنة السابقة: ${num(o.profit_1, 0, "%")}، والذي بعده: ${num(o.profit_2, 0, "%")}.`),
      h("p", {}, `آخر 4 أرباع مقارنة بالسنة السابقة: ${o.quarters.map((q, i) =>
        `${last[i] ? `${quarterName(last[i].period)} ` : ""}${QUARTERS[q]}`).join("، ")}.`),
      h("p", { class: "muted small" }, "النسبة هي عدد المرات التي تحسن فيها الربح بعد النمط نفسه في شركات أخرى. ليست احتمال ارتفاع السهم.")]
      : h("p", {}, "لا توقع للأرباح: أرباع ناقصة أو غير قابلة للمقارنة."),
    o.price.length ? [h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["المدة", "سلبي", "متحفظ", "متفائل"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, o.price.map((p) => h("tr", {},
        h("th", { scope: "row" }, `${p.months === 12 ? "12 شهرًا (ضعيف الثقة)" : `${p.months} أشهر`}`),
        ...[p.low, p.mid, p.high].map((v) => h("td", { class: "num" }, num(v, 1)))))))),
      h("p", { class: "muted small" }, `السعر الآن ${num(c.price, 2)}. النطاق من أداء شركات مشابهة شاملًا التوزيعات. بعد 6 أشهر وقع ${
        num(check["6"].inside, 0, "%")} من الحالات داخله، و${num(check["6"].above, 0, "%")} فوق المتفائل، و${num(check["6"].below, 0, "%")} تحت السلبي.`)] : null);
}

function fairChart(c) {
  const f = c.fair, W = 320, points = [f.low, f.high, f.base, c.price];
  const min = Math.min(...points), max = Math.max(...points), pad = (max - min) * .12 || 1;
  const x = (v) => 24 + (W - 48) * (v - min + pad) / (max - min + 2 * pad);
  const label = (v, y, text, cls) => h("text", { x: x(v), y, class: cls, "text-anchor": "middle" }, text);
  return h("figure", { class: "range" }, h("svg", { viewBox: `0 0 ${W} 84`, role: "img", direction: "ltr",
      "aria-label": `السعر ${num(c.price, 2)}، النطاق من ${num(f.low, 1)} إلى ${num(f.high, 1)}، الأساسي ${num(f.base, 1)}` },
    label(c.price, 14, num(c.price, 2), "strong"),
    h("rect", { class: "band", x: x(f.low), y: 32, width: x(f.high) - x(f.low), height: 14, rx: 4 }),
    h("line", { class: "base", x1: x(f.base), x2: x(f.base), y1: 28, y2: 50 }),
    h("circle", { class: "mark", cx: x(c.price), cy: 39, r: 7 }),
    label(f.low, 66, num(f.low, 1)), label(f.high, 66, num(f.high, 1)), label(f.base, 80, num(f.base, 1))));
}

const facts = (items) => h("dl", { class: "facts" },
  items.map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value))));

function companyView(symbol) {
  const c = data.companies.find((item) => item.symbol === symbol);
  if (!c) return [message("الشركة غير موجودة", "ارجع إلى الترتيب واختر شركة.")];
  const news = (data.news ?? []).filter((n) => n.symbol === symbol);
  return [
    h("p", {}, h("a", { href: "#/" }, "كل الشركات")),
    h("h1", {}, `${c.name} (${c.symbol})`),
    h("p", { class: "muted small" }, `النموذج: ${MODELS[c.model] ?? c.model}. القوائم حتى ${c.period ? ltr(c.period) : "—"}.`),
    c.note ? h("p", { class: "notice" }, c.note) : null,
    freshness(),
    h("section", {}, h("h2", {}, "الدرجة"), facts([["الدرجة", num(c.score)], ["الفرصة", num(c.opportunity)],
      ["المخاطر", num(c.risk)], ["أرقام أكدها مصدران", num(c.verified, 0, "%")]])),
    h("section", {}, h("h2", {}, "السعر والتقييم"),
      facts([["السعر", num(c.price, 2)], ["مكرر الربح", num(c.pe, 1)], ["القيمة الدفترية", num(c.pb, 2)],
        ["أغلى من تاريخها", num(c.pe_percentile, 0, "%")]]),
      h("h2", {}, "نطاق القيمة التقديري"),
      c.fair && !missing(c.price) ? [h("p", {}, `السعر ${fairPlace(c)}. النقطة هي السعر، والخط القيمة الأساسية.`), fairChart(c),
        h("p", { class: "muted small" }, `إذا زاد العائد المطلوب 1% تتغير القيمة الذاتية ${num(c.fair.rate_effect, 0, "%")}، وإذا قل النمو 1% تتغير ${num(c.fair.growth_effect, 0, "%")}.`)]
        : h("p", {}, fairPlace(c)),
      h("p", { class: "muted small" }, "تقدير يعتمد على افتراضات، ولم يثبت أنه يتنبأ بالسعر.")),
    outlookView(c),
    c.quarters.length ? h("section", {}, h("h2", {}, "آخر الأرباع"),
      h("div", { class: "charts" }, barChart("الإيرادات", c.quarters, "revenue"), barChart("صافي الربح", c.quarters, "net_income")),
      h("details", {}, h("summary", {}, "عرض الأرقام في جدول"), h("div", { class: "scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, ["الربع", "الإيرادات (مليون)", "صافي الربح (مليون)"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, c.quarters.map((q) => h("tr", {}, h("td", {}, quarterName(q.period)),
          h("td", { class: "num" }, num(missing(q.revenue) ? null : q.revenue / 1e6, 1)),
          h("td", { class: "num" }, num(missing(q.net_income) ? null : q.net_income / 1e6, 1))))))))) : null,
    c.sector_metrics.length ? h("section", {}, h("h2", {}, "مؤشرات القطاع"),
      facts(c.sector_metrics.map((m) => [m.title, num(m.value, 1, "%")])),
      h("p", { class: "muted small" }, "من مصدر واحد، ولا تدخل في الدرجة.")) : null,
    h("section", {}, h("h2", {}, "أحداث آخر 14 يومًا"),
      data.news === null ? h("p", {}, "تعذرت قراءة الأخبار في آخر تحديث.")
        : news.length ? newsList(news) : h("p", { class: "muted" }, "لا توجد أحداث جوهرية.")),
    disclaimer(),
  ];
}

function confidenceView() {
  const k = data.confidence, s = k.signal, v = k.valuation, f = k.forward;
  const range = (r) => `${num(r.accuracy, 1, "%")}${missing(r.low) ? "" : ` (المجال ${num(r.low, 1)} إلى ${num(r.high, 1, "%")})`}`;
  const rows = [
    ["البيانات: اتفاق المصدرين", k.compared ? num(100 * k.agreed / k.compared, 0, "%") : "غير مقاس",
      `${k.agreed} من ${k.compared} رقمًا متوفرًا في المصدرين`],
    ["البيانات: أرقام مؤكدة", missing(k.verified) ? "غير مقاس" : num(k.verified, 0, "%"), "أكدها مصدران. الباقي أغلبه من مصدر واحد"],
    ...k.models.map((m) => [`النموذج: ${MODELS[m.model] ?? m.model}`, num(m.coverage, 0, "%"), `الناقص: ${m.missing.join("، ")}`]),
    ["الدرجة", s ? range(s) : "غير مقاس", s ? `مرات تفوق الأعلى درجة بعد 3 أشهر، والصدفة 50%. ${
      s.low > 50 ? "أفضل من الصدفة في قياس تجريبي" : "لم يثبت أنها أفضل من الصدفة"}${
      k.out_of_sample ? `، على ${k.signal_companies} شركة لم تُضبط عليها` : ""}` : ""],
    ["توقع ربح الربع القادم", k.outlook.profit["1"].calibration.map((x) => `قيل ${num(x.said, 0, "%")} فحدث ${num(x.happened, 0, "%")}`).join("، "),
      "مقارنة ما قاله النظام بما تحقق"],
    ["نطاق السعر بعد 6 أشهر", num(k.outlook.price["6"].inside, 0, "%"), "وقعت داخل النطاق، والمطلوب 50%"],
    ["نطاق السعر بعد 12 شهرًا", num(k.outlook.price["12"].inside, 0, "%"), `ضعيف الثقة: ${num(k.outlook.price["12"].below, 0, "%")} تحت السلبي، والمطلوب 25%`],
    ["نطاق القيمة", v ? range(v) : "غير مقاس", v && v.low <= 50 ? "لم يثبت أنه يتنبأ بالسعر" : ""],
    ["الاختبار الفعلي", !f ? "لم يبدأ" : missing(f.accuracy) ? `${f.days} يوم مسجل` : range(f),
      f && missing(f.accuracy) ? "أول نتيجة بعد 90 يومًا من بدايته" : ""],
    ["التوصية", "غير معتمدة", "النظام لا يصدر توصية شراء أو بيع"],
  ];
  return [h("h1", {}, "نسب الثقة"), freshness(),
    h("p", {}, "كل مستوى مستقل. صحة البيانات لا تعني صحة التوقع."),
    h("section", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["المستوى", "النتيجة", "المعنى"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, rows.map(([a, b, c]) => h("tr", {}, h("th", { scope: "row" }, a), h("td", {}, h("b", {}, b)), h("td", { class: "small" }, c))))))];
}

function render(focus = false) {
  top_.hidden = !data;
  if (!data) { main.replaceChildren(loginView()); return; }
  const path = location.hash.replace(/^#/, "") || "/";
  const company = path.match(/^\/company\/(\d{4})$/);
  const view = company ? companyView(company[1]) : path === "/confidence" ? confidenceView() : rankingView();
  main.replaceChildren(...view.filter(Boolean));
  for (const link of document.querySelectorAll("header nav a")) {
    if (link.getAttribute("href") === `#${path}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (focus) { main.focus({ preventScroll: true }); scrollTo(0, 0); }
}

document.getElementById("logout").addEventListener("click", logout);
addEventListener("hashchange", () => { if (data) render(true); });
start();
