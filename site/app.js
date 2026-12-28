import { LIMITS, chance, entry, gainOf, holding, tranches } from "./advice.js";
import { ACTIONS, followed, habitLines, habits, questions } from "./explain.js";
import { companyFile, markName, save } from "./file.js";
import { PUBLISHABLE_KEY, SUPABASE_URL } from "./config.js";

const STORE = "stock-monitor-session";
const SCHEMA = 6;
const JOURNAL = "stock-monitor-journal";
const HOLDINGS = "stock-monitor-holdings";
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

// أعمدة النسخة اليومية ← صف لكل ربع، ومعه علامة كل رقم
const quarterRows = (c) => c.history.periods.map((period, i) => ({ period,
  marks: Object.fromEntries(Object.entries(c.history.items).map(([key, item]) => [key, item.marks[i]])),
  ...Object.fromEntries(Object.entries(c.history.items).map(([key, item]) => [key, item.values[i]])) }));

function priceDate() {
  const days = [...new Set(data.companies.map((c) => c.price_date).filter(Boolean))].sort();
  if (!days.length) return "الأسعار متأخرة وليست لحظية.";
  return `الأسعار بتاريخ ${days.length === 1 ? ltr(days[0]) : `${ltr(days[0])} إلى ${ltr(days.at(-1))}`}، وليست لحظية.`;
}

function freshness() {
  const made = new Date(data.generated_at);
  const text = made.toLocaleString("ar-SA-u-ca-gregory-nu-latn",
    { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Riyadh" });
  const old = Date.now() - made > STALE_HOURS * 3600_000;
  return h("p", { class: old ? "notice" : "muted small" },
    old ? `تنبيه: البيانات قديمة. آخر تحديث ${text}.` : `آخر تحديث ${text}. ${priceDate()}`);
}

const disclaimer = () => h("p", { class: "muted small" },
  "الدرجة تقيس الأرقام المالية فقط ولا يدخل فيها السعر. القرار توصية من أرقام، والتنفيذ لك وحدك.");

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

/* ---------- القرار والمحفظة ---------- */

// أسهم المالك تُحفظ في هذا الجهاز فقط، ولا تُرسل إلى أي خادم
function readHoldings() {
  const empty = { limit: 15, stocks: {} };
  try { return { ...empty, ...JSON.parse(localStorage.getItem(HOLDINGS)) }; } catch { return empty; }
}
const saveHoldings = (value) => {
  localStorage.setItem(HOLDINGS, JSON.stringify(value));
  navigator.storage?.persist?.().catch(() => {});   // حتى لا يحذفها المتصفح تلقائيًا
};

function readJournal() {
  try { const rows = JSON.parse(localStorage.getItem(JOURNAL)); return Array.isArray(rows) ? rows : []; } catch { return []; }
}
const saveJournal = (rows) => localStorage.setItem(JOURNAL, JSON.stringify(rows));

function askView(c) {
  const answer = h("div", { role: "status" });
  const list = questions(c, evidence(), data.confidence.score_limits);
  const buttons = list.map(([title, lines]) => h("button", { type: "button", "aria-pressed": "false", onclick: (event) => {
    buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === event.currentTarget)));
    answer.replaceChildren(h("ul", { class: "plain" }, lines.map((line) => h("li", {}, line)))); } }, title));
  buttons[0].click();
  return [h("h2", {}, "اسأل عن القرار"), h("div", { class: "tabs ask" }, ...buttons), answer];
}

function journalForm(c, current) {
  const done = h("p", { class: "muted small", role: "status" });
  const why = h("input", { type: "text", id: "why", maxlength: "200" });
  const save = (action) => {
    const now = current();
    saveJournal([...readJournal(), { ...now, action, symbol: c.symbol, price: c.price,
      date: new Date().toISOString(), why: why.value.trim() }]);
    why.value = "";
    done.textContent = `سُجل: ${ACTIONS[action]} بسعر ${num(c.price, 2)}. تجده في محفظتي.`;
  };
  return h("details", {}, h("summary", {}, "ماذا فعلت؟ سجّله ليتعلم الموقع أسلوبك"),
    h("label", { for: "why" }, "السبب (اختياري)"), h("div", {}, why),
    h("div", { class: "tabs ask" }, Object.entries(ACTIONS).map(([id, text]) => h("button", { type: "button", onclick: () => save(id) }, text))), done);
}

function habitsView() {
  const rows = readJournal(), prices = Object.fromEntries(data.companies.map((c) => [c.symbol, c.price]));
  const names = Object.fromEntries(data.companies.map((c) => [c.symbol, c.name]));
  if (!rows.length) return h("section", {}, h("h2", {}, "أسلوبي"), h("p", {}, "سجّل ما فعلته من صفحة أي شركة، وسأقارن قراراتك بالنظام وبما حدث بعدها."));
  return h("section", {}, h("h2", {}, "أسلوبي"),
    h("ul", { class: "plain" }, habitLines(habits(rows, prices, Date.now())).map((line) => h("li", {}, line))),
    h("details", {}, h("summary", {}, "كل قراراتي"), h("ul", { class: "plain" }, rows.map((e, i) => h("li", {},
      `${ltr(e.date.slice(0, 10))}: ${ACTIONS[e.action]} ${names[e.symbol] ?? e.symbol} بسعر ${num(e.price, 2)}. قال النظام: ${e.advice}${followed(e) ? "" : " (خالفته)"}.${e.why ? ` السبب: ${e.why}` : ""} `,
      h("button", { type: "button", onclick: () => { saveJournal(readJournal().filter((_, k) => k !== i)); render(); } }, "حذف"))).reverse())));
}

const proven = (c) => c.advice?.proven;
const evidence = () => data.confidence.advisor;

// أنواع أخبار قد تغير وضع الشركة. تنبيه للقراءة فقط: لا يُحكم آليًا أنها سلبية، ولا تغير القرار
const WATCH = ["نظامي", "رأس المال", "تصنيف ائتماني", "إدارة", "تمويل"];
function newsAlert(symbol) {
  const found = (data.news ?? []).filter((n) => n.symbol === symbol && WATCH.includes(n.event));
  return found.length ? h("p", { class: "notice" }, `خبر يحتاج انتباهك قبل التنفيذ (${found[0].event}، ${ltr(found[0].date)}): ${found[0].title}. القرار لا يحسب الأخبار.`) : null;
}

function badge(result) { return h("b", { class: `badge ${result.tone}` }, result.title); }

function chanceText(c) {
  const level = c.advice.level, value = chance(level, evidence());
  if (!proven(c)) return "بلا نسبة: لم يثبت القرار على البنوك والتأمين بعد. تعامل معه كتجربة.";
  if (level === "neutral") return `نسبة القرار ${num(value, 0, "%")}: لا أفضلية على السوق.`;
  return level === "weak" || level === "bad"
    ? `نسبة القرار ${num(value, 0, "%")}: كم مرة كان سهم بهذه الإشارات أضعف من السوق بعد 6 أشهر.`
    : `نسبة القرار ${num(value, 0, "%")}: كم مرة تفوق سهم بهذه الإشارات على السوق بعد 6 أشهر.`;
}

function field(label, id, props = {}) {
  const input = h("input", { id, type: "number", inputmode: "decimal", min: "0", step: "any", dir: "ltr", ...props });
  return [h("div", {}, h("label", { for: id }, label), input), input];
}

function adviceView(c) {
  if (!c.advice) return h("section", {}, h("h2", {}, "ماذا أفعل؟"), h("p", {}, "لا قرار: بيانات الدرجة أو السعر ناقصة."));
  const level = c.advice.level, store = readHoldings(), mine = store.stocks[c.symbol];
  const out = h("div", { role: "status" });
  const [budgetBox, budget] = field("كم المبلغ المخصص لهذا السهم؟ (اختياري)", "budget");
  const [costBox, cost] = field("متوسط سعر شرائك", "cost", { value: mine?.cost });
  const [sharesBox, shares] = field("عدد أسهمك", "shares", { value: mine?.shares });
  const outside = h("div", {}, budgetBox), inside = h("div", { class: "filters" }, costBox, sharesBox);
  const tabs = [["out", "لست داخلًا"], ["in", "أنا داخل"]].map(([id, text]) =>
    h("button", { type: "button", "aria-pressed": "false", onclick: () => pick(id) }, text));
  let mode = mine ? "in" : "out", current = null;
  const clear = h("button", { type: "button", onclick: () => {
    const now = readHoldings(); delete now.stocks[c.symbol]; saveHoldings(now);
    cost.value = shares.value = ""; draw(); } }, "احذف السهم من محفظتي");

  const form = journalForm(c, () => current);

  function draw() {
    let result, extra = [];
    clear.hidden = true;
    if (mode === "out") {
      result = entry(level);
      const money = Number(budget.value), part = result.tone === "buy" && money > 0 ? tranches(money, c.price) : null;
      if (part) extra.push(h("p", {}, `كل ثلث: ${num(part.shares)} سهم، نحو ${num(part.amount)} ريال.`));
      else if (money > 0 && result.tone === "buy") extra.push(h("p", {}, "المبلغ لا يكفي لثلاث دفعات."));
    } else {
      const paid = Number(cost.value), count = Number(shares.value), now = readHoldings();
      if (!(paid > 0)) { form.hidden = true; out.replaceChildren(h("p", {}, "اكتب سعر شرائك ليظهر القرار.")); return; }
      now.stocks[c.symbol] = { cost: paid, shares: count > 0 ? count : null };
      saveHoldings(now);
      clear.hidden = false;
      const gain = gainOf(c.price, paid);
      result = holding(level, gain, now.limit, evidence());
      extra.push(h("p", {}, `${gain >= 0 ? "ربحك" : "خسارتك"} الآن ${num(Math.abs(gain), 1, "%")}${
        count > 0 ? `، أي ${num(Math.abs((c.price - paid) * count))} ريال` : ""}. حد الخسارة ${num(now.limit, 0, "%")}، وتغيّره من صفحة محفظتي.`));
    }
    if (c.advice.caution && result.tone === "buy") extra.unshift(h("p", { class: "notice" }, c.advice.caution));
    const held = mode === "in";
    current = { advice: result.title, tone: result.tone, inside: held, limit: readHoldings().limit,
      gain: held ? gainOf(c.price, Number(cost.value)) : null };
    form.hidden = false;
    out.replaceChildren(h("p", { class: "decision" }, badge(result)), h("p", {}, result.plan), ...extra, ...[newsAlert(c.symbol)].filter(Boolean),
      h("p", { class: "muted small" }, chanceText(c)));
  }
  function pick(id) {
    mode = id;
    tabs[0].setAttribute("aria-pressed", String(id === "out"));
    tabs[1].setAttribute("aria-pressed", String(id === "in"));
    outside.hidden = id !== "out" || entry(level).tone !== "buy";
    inside.hidden = id !== "in";
    draw();
  }
  for (const input of [budget, cost, shares]) input.addEventListener("input", draw);
  pick(mode);

  const table = evidence().levels[level], price = Object.fromEntries(c.outlook.price.map((p) => [p.months, p]));
  return h("section", {}, h("h2", {}, "ماذا أفعل؟"), h("div", { class: "tabs" }, ...tabs), outside, inside, out, clear, form,
    ...askView(c),
    h("details", {}, h("summary", {}, "الخطة والأرقام حتى سنة"), h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["المدة", "السعر: سلبي", "متحفظ", "متفائل", ...(proven(c) ? ["تفوق على السوق", "ارتفع"] : [])].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, [3, 6, 12].map((m) => h("tr", {}, h("th", { scope: "row" }, m === 12 ? "سنة (ضعيف الثقة)" : `${m} أشهر`),
        ...["low", "mid", "high"].map((k) => h("td", { class: "num" }, num(price[m]?.[k], 1))),
        ...(proven(c) ? [h("td", { class: "num" }, num(table[m].beat, 0, "%")), h("td", { class: "num" }, num(table[m].up, 0, "%"))] : [])))))),
      h("p", { class: "muted small" }, "التفوق على السوق لا يعني الربح: في السنوات المقاسة ارتفع أقل من نصف الأسهم حتى مع أفضل الإشارات. شهر وشهران لم يُقاسا.")));
}

function portfolioView() {
  const store = readHoldings();
  const rows = data.companies.filter((c) => store.stocks[c.symbol]).map((c) => ({ c, ...store.stocks[c.symbol] }));
  const limit = h("select", { id: "limit", onchange: () => { saveHoldings({ ...readHoldings(), limit: Number(limit.value) }); render(); } },
    LIMITS.map((v) => h("option", { value: v, selected: v === store.limit }, `${v}%`)));
  const known = rows.filter((r) => r.shares && r.c.price);
  const value = known.reduce((sum, r) => sum + r.shares * r.c.price, 0);
  const paid = known.reduce((sum, r) => sum + r.shares * r.cost, 0);
  return [h("h1", {}, "محفظتي"), freshness(),
    h("section", {}, h("label", { for: "limit" }, "أكبر خسارة أتحملها في السهم الواحد: "), limit,
      h("p", { class: "muted small" }, "أسهمك محفوظة في هذا الجهاز فقط. لا تُرسل إلى أي مكان، ولا تظهر في جهاز آخر.")),
    rows.length ? h("section", {},
      value ? facts([["قيمة أسهمي", num(value)], [value >= paid ? "الربح" : "الخسارة", num(Math.abs(value - paid))],
        ["النسبة", num(100 * (value / paid - 1), 1, "%")]]) : null,
      h("ul", { class: "plain" }, rows.map((r) => {
        const gain = missing(r.c.price) ? null : gainOf(r.c.price, r.cost);
        return h("li", {}, h("a", { href: `#/company/${r.c.symbol}` }, r.c.name), " ",
          r.c.advice && gain !== null ? badge(holding(r.c.advice.level, gain, store.limit, evidence())) : "بلا قرار",
          h("div", { class: "muted small" }, `الشراء ${num(r.cost, 2)}، الآن ${num(r.c.price, 2)}، النتيجة ${num(gain, 1, "%")}${
            r.shares && value ? `، وزنه من أسهمي ${num(100 * r.shares * r.c.price / value, 0, "%")}` : ""}`), newsAlert(r.c.symbol));
      })))
      : h("section", {}, h("p", {}, "لم تضف أسهمًا بعد. افتح صفحة الشركة، واختر \"أنا داخل\"، واكتب سعر شرائك.")),
    habitsView(),
    h("p", { class: "muted small" }, "توصيات من أرقام. لا ينفذ الموقع أي عملية شراء أو بيع.")];
}

function opportunities() {
  const found = data.companies.filter((c) => c.advice?.level === "good")
    .sort((a, b) => (proven(b) && !b.advice.caution) - (proven(a) && !a.advice.caution)
      || b.advice.points - a.advice.points || b.score - a.score);
  return h("section", {}, h("h2", {}, "فرص الدخول الآن"),
    found.length ? h("ul", { class: "plain" }, found.map((c) => h("li", {},
      h("a", { href: `#/company/${c.symbol}` }, c.name), " ", badge(entry(c.advice.level)), " ",
      h("span", { class: "muted small" }, (proven(c) ? `النسبة ${num(chance(c.advice.level, evidence()), 0, "%")}` : "تجريبي، بلا نسبة")
        + (c.advice.caution ? "، وفيه تحذير" : "")))))
      : h("p", {}, "لا فرصة واضحة اليوم. الانتظار قرار أيضًا."),
    h("p", { class: "muted small" }, "النسبة: كم مرة تفوق سهم مشابه على السوق بعد 6 أشهر. ليست احتمال الربح."));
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
      h("td", {}, c.advice ? badge(entry(c.advice.level)) : "—"),
      h("td", { class: "wide" }, c.outlook.stance ? `${c.outlook.stance}${c.outlook.sure ? "، واثق" : ""}` : "—"),
      h("td", { class: "wide small" }, fairPlace(c)),
      h("td", { class: "num wide" }, num(c.verified, 0, "%")),
      h("td", { class: "wide small" }, c.note || ""))));
  };
  search.addEventListener("input", draw);
  model.addEventListener("change", draw);
  draw();
  const news = data.news === null ? [h("p", {}, "تعذرت قراءة الأخبار في آخر تحديث.")]
    : data.news.length ? [newsList(data.news)] : [h("p", { class: "muted" }, "لا توجد أحداث جوهرية.")];
  return [h("h1", {}, "ترتيب الشركات"), freshness(), opportunities(),
    h("div", { class: "filters" }, search, model),
    h("section", { class: "scroll" }, count, h("table", {},
      h("thead", {}, h("tr", {}, ...[["#"], ["الشركة"], ["الدرجة من 100"], ["السعر"], ["مكرر الربح", 1],
        ["لمن لم يدخل"], ["توقع الأرباح", 1], ["السعر والنطاق التقديري", 1], ["أرقام مؤكدة", 1], ["ملاحظة", 1]]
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
  const step = W / rows.length, width = Math.min(24, step * .65);
  // رقم آخر ربع فوق أعلى الأعمدة التي يمر عليها، حتى لا يقع فوق أحدها
  const nearTop = y(Math.max(0, ...values.slice(-Math.ceil(44 / step)).filter((v) => !missing(v))));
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
            y: v >= 0 ? nearTop - 6 : Math.min(y(v) + 14, H - B + 8), "text-anchor": "middle" }, num(v / unit)) : null,
          h("text", { x: last ? W : x + width / 2, y: H - 4, "text-anchor": last ? "end" : "middle" },
            (rows.length - 1 - i) % (rows.length > 10 ? 4 : 2) === 0 ? quarterName(r.period) : ""));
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
  const last = c.history.periods.slice(-4).reverse();
  return h("section", {}, h("h2", {}, "التوقع"),
    missing(o.profit_1) ? h("p", {}, "لا توقع للأرباح: أرباع أو أسعار ناقصة.")
      : [h("p", {}, "ربح الربع القادم: ", h("b", {}, `${o.stance}، ${num(o.profit_1, 0, "%")}`), ` ${o.sure
          ? `(توقع واثق: صدق ${num(data.confidence.profit.sure_right, 0, "%")} من أمثاله في الاختبار).` : "(ترجيح، وليس توقعًا واثقًا)."}`),
        missing(o.profit_2) ? null : h("p", {}, `والربع الذي بعده: ${num(o.profit_2, 0, "%")} (أضعف دقة).`)],
    o.quarters ? h("p", {}, `آخر 4 أرباع مقارنة بالسنة السابقة: ${o.quarters.map((q, i) =>
      `${last[i] ? `${quarterName(last[i])} ` : ""}${QUARTERS[q]}`).join("، ")}.`) : null,
    h("p", { class: "muted small" }, "النسبة هي احتمال أن يزيد الربح عن السنة السابقة. ليست احتمال ارتفاع السهم."),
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

function historyView(c) {
  const rows = quarterRows(c), annual = c.history.annual, wrong = (annual ?? []).filter((y) => !y.ok);
  if (!rows.length) return null;
  const million = (v) => num(missing(v) ? null : v / 1e6, 1);
  const cellOf = (q, key) => h("td", { class: "num" }, million(q[key]),
    missing(q[key]) ? null : h("span", { class: `source ${q.marks[key] ?? ""}` }, markName(q.marks[key])));
  return h("section", {}, h("h2", {}, `آخر ${rows.length} ربعًا`),
    h("div", { class: "charts" }, barChart("الإيرادات", rows, "revenue"), barChart("صافي الربح", rows, "net_income")),
    h("p", {}, !annual ? "تعذر فحص الأرباع القديمة في آخر تحديث." : !annual.length ? "لا سنة مكتملة لفحص الأرباع القديمة."
      : `مجموع الأرباع طابق الرقم السنوي في ${num(annual.length - wrong.length)} من ${num(annual.length)}.`),
    wrong.length ? h("ul", { class: "notice" }, wrong.map((y) => h("li", {},
      `${y.item}، السنة المنتهية ${ltr(y.year)}: مجموع الأرباع ${million(y.quarters)} مليون، والسنوي ${million(y.annual)} مليون. راجع الإفصاح قبل الاعتماد عليه.`))) : null,
    h("details", {}, h("summary", {}, "عرض الأرقام في جدول"), h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["الربع", "الإيرادات (مليون)", "صافي الربح (مليون)", "النقد التشغيلي (مليون)"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, [...rows].reverse().map((q) => h("tr", {}, h("td", { class: "num" }, quarterName(q.period)),
        cellOf(q, "revenue"), cellOf(q, "net_income"), cellOf(q, "operating_cash"))))))),
    h("p", {}, h("button", { id: "file", type: "button", onclick: () => save(`${c.symbol}-${data.generated_at.slice(0, 10)}.txt`, companyFile(c, data)) }, "ملف التحليل")),
    h("p", { class: "muted small" }, "ملف فيه أرباع الشركة ومصادرها وقرارها، ترفعه لمن يحللها. لا يحتوي محفظتك ولا قراراتك."));
}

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
    adviceView(c),
    h("section", {}, h("h2", {}, "الدرجة"), facts([["الدرجة", num(c.score)], ["الفرصة", num(c.opportunity)],
      ["المخاطر", num(c.risk)], ["أرقام مؤكدة", num(c.verified, 0, "%")]])),
    h("section", {}, h("h2", {}, "السعر والتقييم"),
      facts([[c.price_date ? `السعر في ${ltr(c.price_date)}` : "السعر", num(c.price, 2)], ["مكرر الربح", num(c.pe, 1)], ["القيمة الدفترية", num(c.pb, 2)],
        ["كان أرخص من اليوم في", missing(c.pe_percentile) ? num(null) : `${num(c.pe_percentile, 0, "%")} من تاريخه`]]),
      h("h2", {}, "نطاق القيمة التقديري"),
      c.fair && !missing(c.price) ? [h("p", {}, `السعر ${fairPlace(c)}. النقطة هي السعر، والخط القيمة الأساسية.`), fairChart(c),
        h("p", { class: "muted small" }, `إذا زاد العائد المطلوب 1% تتغير القيمة الذاتية ${num(c.fair.rate_effect, 0, "%")}، وإذا قل النمو 1% تتغير ${num(c.fair.growth_effect, 0, "%")}.`)]
        : h("p", {}, fairPlace(c)),
      h("p", { class: "muted small" }, "تقدير يعتمد على افتراضات، ولم يثبت أنه يتنبأ بالسعر.")),
    outlookView(c),
    historyView(c),
    c.sector_metrics.length ? h("section", {}, h("h2", {}, "مؤشرات القطاع"),
      facts(c.sector_metrics.map((m) => [m.title, num(m.value, 1, "%")])),
      h("p", { class: "muted small" }, "من مصدر واحد، إلا ما كُتب بجانبه (رسمي) فمن القوائم المالية. ولا تدخل في الدرجة.")) : null,
    h("section", {}, h("h2", {}, "أحداث آخر 14 يومًا"),
      data.news === null ? h("p", {}, "تعذرت قراءة الأخبار في آخر تحديث.")
        : news.length ? newsList(news) : h("p", { class: "muted" }, "لا توجد أحداث جوهرية.")),
    disclaimer(),
  ];
}

function confidenceView() {
  const k = data.confidence, s = k.signal, v = k.valuation, f = k.forward, a = k.advice_forward;
  const range = (r) => `${num(r.accuracy, 1, "%")}${missing(r.low) ? "" : ` (المجال ${num(r.low, 1)} إلى ${num(r.high, 1, "%")})`}`;
  const rows = [
    ["البيانات: اتفاق المصدرين", k.compared ? num(100 * k.agreed / k.compared, 0, "%") : "غير مقاس",
      `${k.agreed} من ${k.compared} رقمًا متوفرًا في المصدرين`],
    ["البيانات: أرقام مؤكدة", missing(k.verified) ? "غير مقاس" : num(k.verified, 0, "%"), "أكدها مصدران، أو القوائم الرسمية، في آخر 8 أرباع. الباقي أغلبه من مصدر واحد"],
    ...k.models.map((m) => [`النموذج: ${MODELS[m.model] ?? m.model}`, num(m.coverage, 0, "%"), m.missing.length ? `الناقص: ${m.missing.join("، ")}` : "البنود الأساسية متوفرة، وبعضها للعرض ولا يدخل في الدرجة"]),
    ["الدرجة", s ? range(s) : "غير مقاس", s ? `مرات تفوق الأعلى درجة بعد 3 أشهر، والصدفة 50%. ${
      s.low > 50 ? "أفضل من الصدفة في قياس تجريبي" : "لم يثبت أنها أفضل من الصدفة"}${
      k.out_of_sample ? `، على ${k.signal_companies} شركة لم تُضبط عليها` : ""}` : ""],
    ["توقع الأرباح الواثق", num(k.profit.sure_right, 0, "%"), `صدق في ${num(k.profit.sure_cases)} حالة لم يرها النموذج. يُعلن في نحو ربع الحالات فقط`],
    ["توقع الأرباح غير الواثق", k.profit.calibration.slice(1, -1).map((x) => `قيل ${num(x.said, 0, "%")} فحدث ${num(x.happened, 0, "%")}`).join("، "),
      "مقارنة ما قاله النظام بما تحقق"],
    ["نطاق السعر بعد 6 أشهر", num(k.outlook.price["6"].inside, 0, "%"), "وقعت داخل النطاق، والمطلوب 50%"],
    ["نطاق السعر بعد 12 شهرًا", num(k.outlook.price["12"].inside, 0, "%"), `ضعيف الثقة: ${num(k.outlook.price["12"].below, 0, "%")} تحت السلبي، والمطلوب 25%`],
    ["نطاق القيمة", v ? range(v) : "غير مقاس", v && v.low <= 50 ? "لم يثبت أنه يتنبأ بالسعر" : ""],
    ["الاختبار الفعلي", !f ? "لم يبدأ" : missing(f.accuracy) ? `${f.days} يوم مسجل` : range(f),
      f && missing(f.accuracy) ? "أول نتيجة بعد 90 يومًا من بدايته" : ""],
    ["قرار الدخول والتخفيف", `${num(k.advisor.levels.good["6"].beat, 0, "%")} للدخول`,
      `مرات التفوق على السوق بعد 6 أشهر، على ${k.advisor.companies} شركة. قياس تجريبي، ولم يثبت للبنوك والتأمين`],
    ["الاختبار الفعلي للقرارات", !a ? "لم يبدأ" : missing(a.accuracy) ? `${a.days} يوم مسجل` : range(a),
      a && missing(a.accuracy) ? "هل صدقت قرارات الموقع نفسها؟ أول نتيجة مبكرة بعد 90 يومًا من بدايته" : "مرات تفوق القرار الأفضل بعد 90 يومًا، والصدفة 50%"],
    ["الاختبار الفعلي لقرار الدخول", !a?.entry || missing(a.entry.beat) ? "لم تكتمل المدة" : `تفوق ${num(a.entry.beat, 0, "%")}`,
      !a?.entry || missing(a.entry.beat) ? "يقاس بعد 6 أشهر من كل قرار، وهي مدة النسبة المعروضة"
        : `من ${a.entry.cases} قرارًا في ${a.entry.dates} تاريخ بدء، وارتفع فعلًا ${num(a.entry.up, 0, "%")}. المقارنة بوسيط شركات الموقع`],
    ["ربح القرار نفسه", `ارتفع ${num(k.advisor.levels.good["6"].up, 0, "%")}`,
      "نسبة الأسهم التي ارتفعت فعلًا بعد 6 أشهر من قرار الدخول. السنوات المقاسة هابطة لأغلب الشركات"],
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
  const view = company ? companyView(company[1]) : path === "/confidence" ? confidenceView() : path === "/portfolio" ? portfolioView() : rankingView();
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
