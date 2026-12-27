"""
مطابقة ربع واحد مع القوائم المالية الرسمية (PDF كما ينشرها موقع أرقام). لا يكتب في القاعدة.
--record يحفظ المطابق في third_source_checks.csv ليُحتسب مؤكدًا في الموقع.

python tools/check_official.py 2026-09 values.log مجلد_فارغ_خارج_المستودع [--record]

values.log: سجل tools/check_sources.py (أسطر @@VALUE). يحتاج pdftotext وpdftoppm وtesseract.
"غير موجود" تعني أن الرقم لم يُعثر عليه بجوار اسم بنده، وليست إثبات خطأ: افتح الملف قبل الحكم.
"""

import csv
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

PAGE = "https://www.argaam.com/ar/company/financial-pdf/3/{year}"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; research-client)"}
HOSTS = ("https://argaamplus.s3.amazonaws.com/", "https://data.argaam.com/")
COLUMN = {"03": 0, "06": 1, "09": 2, "12": 4}      # الربع الرابع: القوائم السنوية
LABELS = {
    "TotalRevenue": r"revenue|sales",
    "NetIncome": r"shareholder|equity holder|owners|parent|net (profit|income|loss)|(profit|loss|income).{0,30}period",
    "OperatingCashFlow": r"operating activit|cash.*operating",
    "GrossProfit": r"gross (profit|income|margin)",
    "OperatingIncome": r"operating (profit|income|loss)|from (main |continuing )?operations|operations",
    "TotalAssets": r"total ?assets",
    "StockholdersEquity": r"equity|shareholders",
}
BALANCE = ("TotalAssets", "StockholdersEquity")
RECORD = Path(__file__).resolve().parent.parent / "third_source_checks.csv"
FIRST_PAGES, FEW_WORDS = 12, 120


def stored_values(log):
    values = {}
    pattern = re.compile(r"@@VALUE (\d{4})\.SR (3M|12M) (\S+) (\d{4}-\d{2})-\d{2} .*-> (\S+) (\S+) (\S+)")
    for match in pattern.finditer(log):
        symbol, period, item, end, value = match.groups()[:5]
        if value != "None":
            values[(symbol, period, item, end)] = float(value)
    return values


def expected(values, symbol, item, quarter):
    """القيمة كما تظهر في القوائم: النقد تراكمي من أول السنة، والربع الرابع سنوي."""
    year, month = quarter.split("-")
    if month == "12" and item not in BALANCE:
        return values.get((symbol, "12M", item, quarter))
    if item != "OperatingCashFlow":
        return values.get((symbol, "3M", item, quarter))
    parts = [values.get((symbol, "3M", item, f"{year}-{m:02d}")) for m in range(3, int(month) + 1, 3)]
    return None if None in parts else sum(parts)


def pdf_links(html):
    """{رمز: [روابط كل عمود]}. رابط من موقع آخر يُتجاهل."""
    symbols = {company: symbol for company, symbol in
               re.findall(r'companyid/(\d+)">\s*(\d{4})\s*-', html)}
    links = {}
    for row in re.findall(r"(?s)<tr\b.*?</tr>", html):
        company = re.search(r'companyid/(\d+)"', row)
        if company and company[1] in symbols:
            links[symbols[company[1]]] = [
                [u for u in re.findall(r'https://[^"\s]+?\.pdf', cell) if u.startswith(HOSTS)]
                for cell in re.findall(r"(?s)<td\b.*?</td>", row)[1:]]
    return links


def read_pdf(path):
    """نص الملف، ومعه قراءة ضوئية للصفحات المصورة من أوله حيث القوائم."""
    def run(*command):
        return subprocess.run(command, capture_output=True, text=True, errors="replace").stdout

    lines = run("pdftotext", "-layout", str(path), "-").split("\n")
    for page in range(1, FIRST_PAGES + 1):
        text = run("pdftotext", "-f", str(page), "-l", str(page), str(path), "-")
        if len(text.split()) >= FEW_WORDS:
            continue
        image = path.with_name(f"{path.stem}_{page}")
        run("pdftoppm", "-f", str(page), "-l", str(page), "-r", "170", "-gray",
            "-singlefile", "-png", str(path), str(image))
        picture = Path(f"{image}.png")
        if picture.exists():
            lines += run("tesseract", str(picture), "-", "--psm", "6").split("\n")
            picture.unlink()
    return lines


def numbers(line):
    line = re.sub(r"(?<=\d) ?[,.] ?(?=\d{3}(?!\d))", ",", line)
    return [float(n.replace(",", "")) for n in
            re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", line)]


def is_listed(value, item, lines):
    """هل يظهر الرقم (بالريال أو الألف أو المليون) في سطر بنده أو السطر المجاور؟"""
    # مصدرنا الثاني يقرّب إلى المليون، ومجموع أرباع النقد يراكم التقريب
    rounded = value % 1e6 == 0 or item == "OperatingCashFlow"
    allowed = min(0.005 * abs(value),
                  max((1.8e6 if item == "OperatingCashFlow" else 0.6e6) if rounded else 2e4,
                      1e-4 * abs(value)))
    for index, line in enumerate(lines):
        if re.search(LABELS[item], " ".join(lines[max(0, index - 1):index + 2]), re.I):
            if any(abs(n * unit - abs(value)) <= allowed
                   for n in numbers(line) for unit in (1, 1e3, 1e6)):
                return True
    return False


def record(results, values, quarter):
    """يضيف المطابق إلى third_source_checks.csv. الربع الرابع لا يُضاف: القوائم السنوية لا تعرضه وحده."""
    with open(RECORD, encoding="utf-8", newline="") as handle:
        rows = {(r["symbol"], r["period"], r["item"]): r for r in csv.DictReader(handle)}
    year, month = quarter.split("-")
    before = f"{year}-{int(month) - 3:02d}"
    added = 0
    for symbol, url, result in results:
        for item, state in (result.items() if isinstance(result, dict) else ()):
            if state != "مطابق" or month == "12" and item not in BALANCE:
                continue
            # تراكمي مطابق يؤكد الربع فقط إن كان ما قبله مؤكدًا
            if item == "OperatingCashFlow" and month != "03" and (symbol, before, item) not in rows:
                continue
            key = (symbol, quarter, item)
            added += key not in rows
            rows[key] = {"symbol": symbol, "period": quarter, "item": item, "kind": "official",
                         "value": f"{values[(symbol, '3M', item, quarter)]:.0f}", "url": url}
    with open(RECORD, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["symbol", "period", "item", "value", "kind", "url"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows[key] for key in sorted(rows))
    print(f"أُضيف {added} رقمًا مؤكدًا إلى {RECORD.name}")


def check(symbol, url, values, quarter, folder):
    path = folder / f"{symbol}.pdf"
    if not path.exists():
        response = requests.get(url, headers=HEADERS, timeout=60)
        response.raise_for_status()
        if not response.content.startswith(b"%PDF"):
            return "الرابط لم يُعد ملف PDF"
        path.write_bytes(response.content)
    lines = read_pdf(path)
    result = {}
    for item in LABELS:
        value = expected(values, symbol, item, quarter)
        result[item] = ("ناقص عندنا" if value is None else
                        "مطابق" if is_listed(value, item, lines) else
                        f"غير موجود ({value / 1e6:,.2f} مليون)")
    return result


def main(quarter, log, folder, save=False):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    year, month = quarter.split("-")
    values = stored_values(Path(log).read_text(encoding="utf-8", errors="replace"))
    page = requests.get(PAGE.format(year=year), headers=HEADERS, timeout=60)
    page.raise_for_status()
    # الصفحة تعرض أحدث سنة ولو طُلبت غيرها، فلا تُقرأ سنة مكان أخرى
    if f"financial-pdf/3/{year}" not in page.text:
        sys.exit(f"صفحة أرقام لا تعرض سنة {year}")
    links = pdf_links(page.text)

    def job(symbol):
        cells = links.get(symbol, [])
        # الملف الثاني في الخانة هو النسخة الإنجليزية
        found = cells[COLUMN[month]] if len(cells) > COLUMN[month] else []
        if not found:
            return symbol, None, "لا يوجد ملف بعد"
        try:
            return symbol, found[-1], check(symbol, found[-1], values, quarter, folder)
        except Exception as error:
            return symbol, found[-1], f"تعذر: {error}"

    symbols = sorted({key[0] for key in values})
    started = time.time()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(job, symbols))
    for symbol, url, result in results:
        print(f"{symbol} | {result if isinstance(result, str) else ' | '.join(f'{k}: {v}' for k, v in result.items())} | {url}")
    for item in LABELS:
        states = [r[item] for _, _, r in results if isinstance(r, dict)]
        print(f"## {item}: {states.count('مطابق')}/{len(symbols)}")
    print(f"{time.time() - started:.0f} ثانية")
    if save:
        record(results, values, quarter)


if __name__ == "__main__":
    options = [a for a in sys.argv[1:] if a != "--record"]
    if len(options) != 3:
        sys.exit(__doc__)
    main(*options, save="--record" in sys.argv)
