"""يكتب site/config.js، ويرفض أي مفتاح غير مفتاح publishable العام."""

import json
import os
import re
import sys


def config(url, key):
    # النسخ من المتصفح يضيف مسافة أو / في الآخر
    url, key = (url or "").strip().removesuffix("/"), (key or "").strip()
    if not re.fullmatch(r"https://[a-z0-9]+\.supabase\.co", url):
        raise ValueError("SITE_SUPABASE_URL غير صالح")
    # المفاتيح القديمة (eyJ) تُرفض كلها: anon وservice_role متشابهان شكلًا
    if not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
        raise ValueError("SITE_PUBLISHABLE_KEY يجب أن يبدأ بـ sb_publishable_")
    return (f"export const SUPABASE_URL = {json.dumps(url)};\n"
            f"export const PUBLISHABLE_KEY = {json.dumps(key)};\n")


if __name__ == "__main__":
    text = config(os.environ.get("SITE_URL"), os.environ.get("SITE_KEY"))
    with open(sys.argv[1], "w", encoding="utf-8") as file:
        file.write(text)
