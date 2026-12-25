"""يطبع عناوين عربية حقيقية من Google News لضبط قواعد التصنيف (قراءة فقط)."""

import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from saudi_news_adapter import HEADERS, TEST_COMPANIES  # noqa: E402

for company in TEST_COMPANIES:
    response = requests.get(
        "https://news.google.com/rss/search",
        params={"q": f"\"{company['name_ar']}\" (سهم OR أرباح OR تداول OR شركة) when:21d",
                "hl": "ar", "gl": "SA", "ceid": "SA:ar"},
        headers=HEADERS, timeout=20)
    items = ET.fromstring(response.content).findall(".//item") if response.ok else []
    print(f"@@N {company['symbol']} {company['name_ar']} HTTP {response.status_code} {len(items)}")
    for item in items[:25]:
        print("@@T", company["symbol"], item.findtext("pubDate")[5:16], item.findtext("title"))
    time.sleep(1.2)
