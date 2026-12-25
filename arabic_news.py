"""
أخبار الشركات بالعربية من Google News: أحداث جوهرية فقط، وتُحفظ في company_news.

الدقة قبل الكثرة: خبر ناقص أهون من خبر خاطئ أو قديم.
NEWS_TEST_MODE=true يطبع دون حفظ.
"""

import hashlib
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests
from supabase import create_client

from common import finish_run

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

TEST_MODE = os.environ.get("NEWS_TEST_MODE", "false").strip().lower() == "true"
RSS_URL = "https://news.google.com/rss/search"
SOURCE_NAME = "google_news_ar"
LOOKBACK_DAYS = 21
SAME_EVENT_DAYS = 3
# يوجّه البحث للأخبار المالية؛ التصفية الصارمة تتم في classify
CONTEXT = "(سهم OR أرباح OR تداول OR شركة OR عقد OR ريال)"

# مصادر تاريخها موثوق، والأعلى أولًا عند تكرار الحدث.
# "صحيفة مال" مستبعدة عمدًا: Google يعيد أرشيفها القديم (حتى 2016) بتاريخ جديد.
PUBLISHERS = [
    "Argaam", "العربية", "الشرق بلومبرغ", "الاقتصادية", "CNBC عربية",
    "الشرق الأوسط", "مباشر", "CNN الاقتصادية", "Forbes Middle East", "TradingView",
]

# (عبارة البحث، نمط الاسم). الأسماء التي هي كلمات عادية (علم، مهارة، نقي...)
# لا تُقبل إلا بين علامتي تنصيص أو باسم الشركة الكامل أو في صدر العنوان بفعل واضح.
VERBS = r"(?:توقع|تفوز|تعلن|تستحوذ|تؤمن|تفتتح|تبدا|تحصل|توصي|تقر|توزع|تربح|تحقق|تسجل)"


def quoted(name):
    return rf"[\"«“]{name}[\"»”]"


COMPANIES = {
    "2283.SR": ("المطاحن الأولى", r"المطاحن الاولي"),
    "1831.SR": ("مهارة", rf"{quoted('مهاره')}|مهاره للموارد|^مهاره:|^مهاره {VERBS}"),
    "4002.SR": ("المواساة", r"المواساه"),
    "1150.SR": ("مصرف الإنماء", rf"مصرف الانماء|{quoted('الانماء')}"),
    "2222.SR": ("أرامكو", r"ارامكو(?! السعوديه لزيوت)"),
    "1211.SR": ("معادن", rf"{quoted('معادن')}|^معادن {VERBS}|شركه معادن(?! نادره)"),
    "1320.SR": ("أنابيب السعودية", r"انابيب السعوديه|السعوديه لانابيب الصلب"),
    "4030.SR": ("البحري", rf"{quoted('البحري')}|^البحري {VERBS}|^البحري تعتزم"),
    "4011.SR": ("لازوردي", r"لازوردي"),
    "1810.SR": ("سيرا", rf"مجموعه سيرا|سيرا القابضه|{quoted('سيرا')}|^سيرا {VERBS}"),
    "4210.SR": ("الأبحاث والإعلام", r"الابحاث والاعلام"),
    "4190.SR": ("جرير", r"(?<!بن )جرير"),
    "4163.SR": ("الدواء", rf"الدواء للخدمات|صيدليات الدواء|{quoted('الدواء')}"),
    "2282.SR": ("نقي", rf"نقي للمياه|{quoted('نقي')}|^نقي {VERBS}"),
    "4015.SR": ("جمجوم فارما", rf"جمجوم فارما|{quoted('جمجوم')}"),
    "1111.SR": ("مجموعة تداول السعودية", r"مجموعه تداول"),
    "8010.SR": ("التعاونية", rf"{quoted('التعاونيه')}|التعاونيه للتامين|تصنيف التعاونيه|^التعاونيه {VERBS}"),
    "7203.SR": ("علم", rf"شركه علم|{quoted('علم')}|^علم {VERBS}"),
    "7010.SR": ("stc", r"(?<!by )(?<!\w)stc(?! (?:البحرين|الكويت|pay))|الاتصالات السعوديه"),
    "2082.SR": ("أكوا باور", r"اكوا"),
    "4250.SR": ("جبل عمر", r"جبل عمر"),
}

# شركات أخرى تحمل الاسم نفسه
OTHER_COMPANIES = {
    "1810.SR": r"سيرا للتعليم|جنيه|البورصه",
    "2222.SR": r"لوبريف",
}

NOISE = (
    r"(?:^|: ?)سهم |سعر سهم|التحليل|توقعات|بم علقت|التقديرات|المساهمين \||حركه السعر|حديث السوق"
    r"|توصيتها|قيمته العادله|صفق(?:ه|ات|تين|تان) خاص|\| مباشر|معلومات مباشر|مؤشر|تاسي|؟|^هل |^افضل |^اكبر "
    r"|باستثناء|للسوق السعودي|الاسهم|اسهم الدواء|التصويت الالكتروني|متوسط"
)

# (النوع، الأهمية، النمط، هل يلزم أن تكون الشركة فاعل الخبر)
EVENTS = [
    ("acquisition_merger", 88, r"تستحوذ|استحواذ|اندماج|دمج ", True),
    ("capital_action", 84, r"زياده راس ?(?:ال)?مال|تخفيض راس ?(?:ال)?مال|اسهم (?:منحه|مجانيه)|منح اسهم|حقوق اولويه|تجزئه", False),
    ("credit_rating", 74, r"تصنيف.*(?:موديز|فيتش|ستاندرد|عند)|(?:موديز|فيتش|ستاندرد).*تصنيف", False),
    ("contract_award", 80, r"عقدا?(?!\w)|اتفاقيه توريد|تفوز ب|ترسيه", True),
    ("dividend", 76, r"توزيع(?:ات)? (?:ارباح|نقدي)|توزع ارباح|ارباح نقديه", False),
    ("financing_debt", 74, r"تمويل|قرض|صكوك|سندات|الاغلاق المالي", True),
    ("financial_results", 78, r"^(?!.*تتوقع).*(?:ارباح|خسائر|ايرادات|صافي ربح).*(?:ربع|النصف|السنوي|الفصلي|مليون|مليار)|نمو الايرادات|النتائج السنويه", False),
    ("legal_regulatory", 80, r"غرامه|دعوي|مخالف|حكم قضائي|ايقاف سهم", False),
    ("operational_event", 76, r"توقف|حريق|تعليق الانتاج|استئناف", True),
    ("expansion", 72, r"تفتتح|افتتاح|تشغيل|يبدا استقبال|تبدا استقبال|مصنع جديد|توسع", True),
    ("management_change", 66, r"استقال|تعيين|يعين|رئيسا (?:تنفيذيا|لمجلس)|اعضاء مجلس الاداره", False),
]


def normalize(text):
    """توحيد الهمزات والتاء المربوطة، وحذف التشكيل ورموز الاتجاه."""

    text = re.sub(r"[\u064b-\u0652\u0640\u200e\u200f\u202a-\u202e]", "", text or "")
    text = text.translate(str.maketrans("أإآىة", "ااايه"))
    return re.sub(r"\s+", " ", text).strip().lower()


def split_publisher(title, publisher):
    suffix = f" - {publisher}"
    return title[:-len(suffix)].strip() if publisher and title.endswith(suffix) else title.strip()


def is_subject(text, match):
    """الشركة فاعل الخبر: في صدر العنوان، أو طرف "مع" في عقد."""

    before = text[:match.start()].strip(" \"«“")
    return before in ("", "شركه", "مجموعه")


def classify(symbol, title, today=None):
    """(النوع، الأهمية) أو None. title بدون اسم الناشر."""

    text = normalize(title)
    match = re.search(COMPANIES[symbol][1], text)
    if (
        not match
        or re.search(NOISE, text)
        or re.search(OTHER_COMPANIES.get(symbol, r"$^"), text)
    ):
        return None

    # عنوان يذكر سنة أقدم من العام الماضي: خبر معاد نشره
    year = (today or datetime.now(timezone.utc)).year
    years = [int(y) for y in re.findall(r"(?<!\d)(20[0-4]\d)(?!\d)", text)]
    if years and max(years) < year - 1:
        return None

    for event_type, importance, pattern, needs_subject in EVENTS:
        if not re.search(pattern, text):
            continue
        if needs_subject and not is_subject(text, match):
            # عقد يوقعه طرف آخر "مع" الشركة. أرامكو غالبًا هي المانحة، فلا يُحسب لها.
            with_company = text[:match.start()].rstrip(" \"«“").endswith(" مع")
            if event_type != "contract_award" or not with_company or symbol == "2222.SR":
                continue
        if event_type == "contract_award" and "تمنح" in text and is_subject(text, match):
            continue
        return event_type, importance + (6 if "مليار" in text else 0)
    return None


def fetch(symbol):
    for attempt in range(3):
        response = requests.get(
            RSS_URL,
            params={"q": f"\"{COMPANIES[symbol][0]}\" {CONTEXT} when:{LOOKBACK_DAYS}d",
                    "hl": "ar", "gl": "SA", "ceid": "SA:ar"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        if response.status_code == 200:
            break
        time.sleep(3 * (attempt + 1))
    response.raise_for_status()
    return parse(response.content)


def parse(xml):
    items = []
    for node in ET.fromstring(xml).findall(".//item"):
        publisher = (node.findtext("source") or "").strip()
        try:
            published = parsedate_to_datetime(node.findtext("pubDate"))
        except (TypeError, ValueError):
            continue
        items.append({
            "title": split_publisher(node.findtext("title") or "", publisher),
            "publisher": publisher,
            "url": node.findtext("link"),
            "published": published,
        })
    return items


def publisher_rank(publisher):
    for rank, name in enumerate(PUBLISHERS):
        if normalize(name) in normalize(publisher):
            return rank
    return None


def select_events(symbol, items, now):
    """أحداث مقبولة، وحدث واحد لكل نوع خلال أيام متقاربة من أوثق ناشر."""

    accepted = []
    for item in items:
        rank = publisher_rank(item["publisher"])
        if rank is None or not timedelta(0) <= now - item["published"] <= timedelta(LOOKBACK_DAYS):
            continue
        event = classify(symbol, item["title"], now)
        if event:
            accepted.append({**item, "rank": rank, "event_type": event[0], "importance": event[1]})

    chosen = []
    for item in sorted(accepted, key=lambda i: (i["rank"], i["published"])):
        if not any(
            other["event_type"] == item["event_type"]
            and abs(other["published"] - item["published"]) <= timedelta(SAME_EVENT_DAYS)
            for other in chosen
        ):
            chosen.append(item)
    return sorted(chosen, key=lambda i: i["published"], reverse=True)


def save(stock_id, events):
    if TEST_MODE or not events:
        return
    supabase.table("company_news").upsert(
        [
            {
                "stock_id": stock_id,
                "published_at": event["published"].isoformat(),
                "title": event["title"][:500],
                "source_name": SOURCE_NAME,
                "source_url": event["url"],
                "external_id": hashlib.sha256(normalize(event["title"]).encode()).hexdigest(),
                "event_type": event["event_type"],
                "importance_score": event["importance"],
                "ai_processed": False,
                "raw_data": {"publisher": event["publisher"]},
            }
            for event in events
        ],
        on_conflict="stock_id,source_name,external_id",
    ).execute()


def run_arabic_news():
    stocks = (
        supabase.table("stocks").select("id,symbol")
        .eq("is_active", True).order("id").execute().data or []
    )
    now = datetime.now(timezone.utc)
    results = []
    for stock in stocks:
        symbol = stock["symbol"]
        try:
            if symbol not in COMPANIES:
                print(f"::warning::{symbol}: أضف اسم الشركة في arabic_news.COMPANIES", flush=True)
                status = "skipped"
            else:
                items = fetch(symbol)
                events = select_events(symbol, items, now)
                save(stock["id"], events)
                status = "success"
                print(f"📰 {symbol} | عناوين={len(items)} | أحداث={len(events)}", flush=True)
                for event in events:
                    print(
                        f"   {event['published']:%Y-%m-%d} | {event['event_type']} | "
                        f"{event['title']} | {event['publisher']}", flush=True)
        except Exception as error:
            status = "error"
            print(f"🔴 {symbol} | {type(error).__name__}: {error}", flush=True)
        results.append({"symbol": symbol, "status": status})
        time.sleep(1)
    print("🔒 تجربة: لم يُحفظ شيء" if TEST_MODE else "💾 حُفظت الأحداث في company_news", flush=True)
    finish_run("arabic_news", results)
    return results


if __name__ == "__main__":
    run_arabic_news()
