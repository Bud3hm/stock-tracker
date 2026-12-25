"""PreToolUse (Bash): يطلب موافقة المالك قبل أي أمر يصل إلى الإنتاج.

الإنتاج = فرع main (يشغله الجدول اليومي) + قاعدة Supabase + تشغيل الـ workflows.
حاجز ضد الخطأ، وليس حدًا أمنيًا: صيغة ملتوية للأمر قد تتجاوزه.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PROD_BRANCHES = {"main", "master"}
VALUE_FLAGS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
BODY_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")


def current_branch(cwd):
    try:
        return subprocess.run(["git", "branch", "--show-current"], cwd=cwd or None,
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def split(command):
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    part = []
    for token in lexer:
        if token and set(token) <= set(";&|()"):
            yield part
            part = []
        else:
            part.append(token)
    yield part


def check_push(args, branch):
    if any(a in ("--all", "--mirror", "--delete", "-d", "--prune") or a.startswith("--force")
           or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a) for a in args):
        return "دفع شامل أو قسري أو حذف فرع"
    positional, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in VALUE_FLAGS:
            skip = True
        elif not a.startswith("-") and not re.match(r"\d*[<>]", a):
            positional.append(a)
    refs = positional[1:] or ["HEAD"]
    for ref in refs:
        target = ref.lstrip("+").split(":")[-1].removeprefix("refs/heads/")
        if target in ("HEAD", "@"):
            target = branch
        if ref.startswith(("+", ":")) or target in PROD_BRANCHES:
            return f"الدفع إلى {target or 'فرع محذوف'} نشر للإنتاج أو تغيير لا يُسترجع بسهولة"
    return None


def check_gh(args):
    joined = " ".join(args)
    if re.match(r"(workflow (run|enable|disable)|run rerun|pr merge|repo (edit|delete)|secret|variable set)", joined):
        return "أمر gh يغيّر الإنتاج أو إعدادات المستودع"
    if args[:1] != ["api"]:
        return None
    method = re.search(r"(?:-X|--method)[ =]?(\w+)", joined)
    writes = (method.group(1).upper() in WRITE_METHODS if method
              else any(a == f or a.startswith(f + "=") or (len(f) == 2 and a.startswith(f))
                       for a in args[1:] for f in BODY_FLAGS))
    return "طلب كتابة عبر gh api (دمج أو تشغيل workflow أو إعدادات)" if writes else None


def check(command, cwd, depth=0):
    if "SUPABASE_SECRET_KEY" in command and "pytest" not in command:
        return "الأمر يستخدم مفتاح قاعدة الإنتاج"
    if re.search(r"\b(curl|wget)\b.*\.supabase\.co", command, re.S):
        return "طلب مباشر إلى قاعدة Supabase"
    branch = current_branch(cwd)
    try:
        parts = list(split(command))
    except ValueError:
        if re.search(r"\bgit\b[^\n]*\bpush\b|\bgh\b[^\n]*\b(dispatches|merge|workflow run)\b", command):
            return "تعذر تحليل أمر فيه push أو تشغيل"
        return None
    for part in parts:
        names = [Path(t).name for t in part]
        if "git" in names:
            rest = part[names.index("git") + 1:]
            if rest[:1] in (["checkout"], ["switch"]) and rest[-1] in PROD_BRANCHES:
                branch = rest[-1]
            if "push" in rest and not {"commit", "log", "grep", "stash"} & set(rest[:rest.index("push")]):
                reason = check_push(rest[rest.index("push") + 1:], branch)
                if reason:
                    return reason
        if "gh" in names:
            reason = check_gh(part[names.index("gh") + 1:])
            if reason:
                return reason
        if os.environ.get("SUPABASE_SECRET_KEY") and any(re.fullmatch(r"python[\d.]*", n) for n in names):
            root = Path(__file__).resolve().parents[2]
            if any(n.endswith(".py") and (root / n).exists() for n in names):
                return "تشغيل محرك على قاعدة الإنتاج"
        if depth < 3 and {"bash", "sh", "zsh", "eval"} & set(names):
            for token in part:
                if " " in token:
                    reason = check(token, cwd, depth + 1)
                    if reason:
                        return reason
    return None


def main():
    data = json.load(sys.stdin)
    reason = check(data["tool_input"].get("command") or "", data.get("cwd"))
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"يحتاج موافقة المالك: {reason}",
        }}, ensure_ascii=False))


if __name__ == "__main__":
    main()
