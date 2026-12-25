"""
مستويات الثقة الخمسة، كل مستوى من دليله وحده ولا ينتقل إلى غيره.

لا يوجد متوسط يجمعها: بيانات مؤكدة 100% لا تجعل التوقع صحيحًا.
None = غير مقاس، ويُعرض كذلك.
"""

import json
import random
from collections import namedtuple
from pathlib import Path

from statement_reconciler import CORE_ITEMS, close

EVIDENCE_FILE = Path(__file__).with_name("score_evidence.json")
QUARTERS = 8

# ما يحتاجه محلل القطاع عادة. قائمة تقديرية تُراجع، وليست قياسًا إحصائيًا.
MODEL_NEEDS = {
    "standard": {
        "النمو": True, "الهوامش": True, "التدفق النقدي": True, "الديون": True,
        "السيولة": True, "رأس المال العامل": True,
        "مؤشرات التشغيل (كميات وأسعار وطاقة)": False, "خصوصية القطاع": False,
    },
    "bank": {
        "الربحية": True, "النمو": True, "حقوق الملكية إلى الأصول": True,
        "هامش التمويل": True, "التكلفة إلى الدخل": True, "القروض المتعثرة": False,
        "القروض والودائع": True, "كفاية رأس المال": False,
    },
    "insurance": {
        "الربحية": True, "النمو": True, "حقوق الملكية إلى الأصول": True,
        "التدفق النقدي": True, "نسبة المطالبات": True, "نسبة المصاريف": False,
        "هامش الملاءة": False, "الاحتياطيات الفنية": True,
    },
}

DataTrust = namedtuple("DataTrust", "verified latest_verified latest_period compared agreed missing")


def is_verified(row):
    """مصدران متفقان، أو إفصاح مُدخل يؤيده أحدهما. المصدر الوحيد لا يكفي."""

    a, b = row.get("yahoo_value"), row.get("stockanalysis_value")
    if row["status"] == "confirmed":
        return True
    if row["status"] == "official":
        value = float(row["value"])
        return any(x is not None and close(value, float(x)) for x in (a, b))
    return False


def quarter_labels(latest, count):
    year, month = int(latest[:4]), int(latest[5:7])
    labels = []
    for _ in range(count):
        labels.append(f"{year}-{month:02d}")
        month -= 3
        if month <= 0:
            year, month = year - 1, month + 12
    return labels


def data_confidence(checks, model):
    """نسبة الأرقام الأساسية المؤكدة من مصدرين في آخر 8 أرباع. الناقص يُحسب ضدها."""

    core = CORE_ITEMS.get(model, CORE_ITEMS["standard"])
    rows = {
        (str(row["period_end"])[:7], row["item"]): row
        for row in checks
        if row["period_type"] == "3M" and row["item"] in core and row["value"] is not None
    }
    if not rows:
        return None

    latest = max(label for label, _ in rows)
    wanted = [(label, item) for label in quarter_labels(latest, QUARTERS) for item in core]
    newest = [key for key in wanted if key[0] == latest]

    def share(keys):
        return 100 * sum(k in rows and is_verified(rows[k]) for k in keys) / len(keys)

    # حيث يوجد المصدران معًا: كم مرة تطابقا؟ يفصل "مصدر وحيد" عن "خلاف"
    both = [
        close(float(rows[k]["yahoo_value"]), float(rows[k]["stockanalysis_value"]))
        for k in wanted if k in rows
        and rows[k].get("yahoo_value") is not None
        and rows[k].get("stockanalysis_value") is not None]

    return DataTrust(
        share(wanted), share(newest), latest,
        len(both), sum(both),
        sum(k not in rows for k in wanted))


def model_coverage(model):
    needs = MODEL_NEEDS.get(model)
    return None if needs is None else 100 * sum(needs.values()) / len(needs)


def missing_needs(model):
    return [name for name, present in MODEL_NEEDS.get(model, {}).items() if not present]


# ============================================================
# صواب الترتيب: هل تفوقت الشركة الأعلى درجة؟ (50% = صدفة)
# ============================================================

def count_pairs(group, weights=None):
    """group: {شركة: (درجة، عائد)} لتاريخ واحد. يعيد (الصواب، الكل)."""

    items = [(name, *pair) for name, pair in group.items()]
    good = total = 0
    for i, (name, score, gain) in enumerate(items):
        for other, other_score, other_gain in items[i + 1:]:
            if score == other_score or gain == other_gain:
                continue
            weight = weights[name] * weights[other] if weights else 1
            total += weight
            good += weight * ((score > other_score) == (gain > other_gain))
    return good, total


def pair_accuracy(groups, samples=600, seed=7):
    """(النسبة، الحد الأدنى، الحد الأعلى) بمجال 95% يعيد سحب التواريخ والشركات معًا."""

    def rate(chosen, weights=None):
        pairs = [count_pairs(group, weights) for group in chosen]
        total = sum(t for _, t in pairs)
        return 100 * sum(g for g, _ in pairs) / total if total else None

    point = rate(groups)
    if point is None or len(groups) < 4:
        return point, None, None

    names = sorted({name for group in groups for name in group})
    draw, rates = random.Random(seed), []
    for _ in range(samples):
        weights = dict.fromkeys(names, 0)
        for name in draw.choices(names, k=len(names)):
            weights[name] += 1
        value = rate(draw.choices(groups, k=len(groups)), weights)
        if value is not None:
            rates.append(value)
    rates.sort()
    return point, rates[int(.025 * len(rates))], rates[int(.975 * len(rates))]


def load_evidence(path=EVIDENCE_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
