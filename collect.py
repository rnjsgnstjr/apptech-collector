#!/usr/bin/env python3
"""Daily apptech collector.

Collects today's data from public sources and writes `apptech.json` with the
same schema the mini-app uses:
    {"updated": "YYYY-MM-DD HH:MM 갱신", "rewards": [...], "quiz": [...], "public": [...]}

- rewards: https://npaycoin.hkrinfo.pe.kr (Naver Pay point links)
- quiz:    https://appchicken.co.kr/{cashdoc,oquiz,cashwalk}
           (fallback: https://quizjungdab.com/quiz/{cashdoc,okcashbag,cashwalk}/)
- public:  https://yoochane.kr/surveys/ (no-follow public surveys/quiz events)

If a source fails or returns nothing, the existing section in apptech.json is
kept and the error is recorded in the run log / GITHUB_STEP_SUMMARY.
"""

import html
import json
import os
import re
import sys
import traceback
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "apptech.json"

UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

REWARDS_URL = "https://npaycoin.hkrinfo.pe.kr"
PUBLIC_URL = "https://yoochane.kr/surveys/"

# (key, app label, source url, fallback url, factor, limit)
QUIZ_SOURCES = [
    (
        "cashdoc",
        "캐시닥 · 타임스프레드 · 지니어트",
        "https://appchicken.co.kr/cashdoc",
        "https://quizjungdab.com/quiz/cashdoc/",
        0.7,
        8,
    ),
    (
        "oquiz",
        "OK캐쉬백 오퀴즈",
        "https://appchicken.co.kr/oquiz",
        "https://quizjungdab.com/quiz/okcashbag/",
        1.0,
        5,
    ),
    (
        "cashwalk",
        "캐시워크 돈버는퀴즈",
        "https://appchicken.co.kr/cashwalk",
        "https://quizjungdab.com/quiz/cashwalk/",
        0.7,
        4,
    ),
]

# A survey is "no-follow" when its caution/benefit text does not ask for an SNS
# follow / subscription / comment action.
FOLLOW_WORDS = (
    "팔로우",
    "이웃추가",
    "친구추가",
    "구독",
    "인스타그램 팔로우",
    "유튜브 구독",
    "친구 태그",
    "리그램",
    "댓글",
)
# Surveys limited to students/staff are not worth showing to the user.
EXCLUDE_WORDS = ("재학생", "교직원")
# SNS post URLs are not web forms the user can fill in directly.
SNS_URL_HOSTS = ("instagram.com", "facebook.com", "youtube.com", "twitter.com", "x.com")
PUBLIC_LIMIT = 8


def fetch(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ko-KR,ko;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def plain(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def get_attr(tag: str, name: str) -> str:
    m = re.search(rf'{name}\s*=\s*"([^"]*)"', tag)
    return html.unescape(m.group(1)) if m else ""


# --------------------------------------------------------------------------
# rewards: npaycoin.hkrinfo.pe.kr
# --------------------------------------------------------------------------

def clean_reward_name(name: str) -> str:
    # Drop the trailing/leading "12원" amount label, but keep "최대 12원".
    def repl(m):
        before = name[: m.start()].rstrip()
        if before.endswith("최대"):
            return m.group(0)
        return ""

    name = re.sub(r"\s*\d+\s*원", repl, name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def parse_npaycoin(page: str):
    sections = {}
    for sec_id in ("sec-timed", "sec-recurring", "sec-once"):
        m = re.search(
            rf'<section[^>]*id="{sec_id}"[^>]*>(.*?)</section>', page, re.S
        )
        if not m:
            continue
        coins = []
        for a in re.finditer(r"<a\b[^>]*class=\"coin\"[^>]*>", m.group(1)):
            tag = a.group(0)
            href = get_attr(tag, "href")
            slot = get_attr(tag, "data-slot") or "수시"
            hint = get_attr(tag, "data-hint")
            name = get_attr(tag, "data-name") or get_attr(tag, "title")
            amt_m = re.search(r"(\d+)", hint or name)
            if not href or not amt_m:
                continue
            amt = int(amt_m.group(1))
            title = clean_reward_name(name)
            if not title:
                continue
            coins.append(
                {
                    "title": f"[{slot}] {title}",
                    "amt": amt,
                    "unit": "원",
                    "source": "npaycoin",
                    "url": href,
                }
            )
        sections[sec_id] = coins

    timed = sections.get("sec-timed", [])
    others = sections.get("sec-recurring", []) + sections.get("sec-once", [])
    if not timed and not others:
        raise ValueError("no reward links found on npaycoin page")

    # de-duplicate by (title, amt); stable sort the non-timed items by amount desc
    seen = set()
    deduped = []
    for item in timed + others:
        key = (item["title"], item["amt"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)

    timed_len = len(timed)
    ordered = deduped[:timed_len] + sorted(
        deduped[timed_len:], key=lambda x: -x["amt"]
    )

    result = []
    for i, item in enumerate(ordered, 1):
        result.append(
            {
                "id": f"r{i}",
                "title": item["title"],
                "amt": item["amt"],
                "unit": item["unit"],
                "source": item["source"],
                "url": item["url"],
            }
        )
    return result


def collect_rewards():
    return parse_npaycoin(fetch(REWARDS_URL))


# --------------------------------------------------------------------------
# quiz: appchicken (primary) / quizjungdab (fallback)
# --------------------------------------------------------------------------

def parse_appchicken(page: str):
    items = []
    h3s = list(re.finditer(r"<h3\b([^>]*)>(.*?)</h3>(.*?)(?=<h[23]\b|\Z)", page, re.S))
    for m in h3s:
        attrs, _heading, body = m.group(1), m.group(2), m.group(3)
        if 'id="quiz-' not in attrs or "data-quiz-topic=" not in attrs:
            continue
        topic = get_attr(attrs, "data-quiz-topic").strip()
        answers = [plain(x) for x in re.findall(r"<strong[^>]*>(.*?)</strong>", body, re.S)]
        answers = [a for a in answers if a]
        if not topic or not answers:
            continue
        items.append({"quiz": topic, "answer": " / ".join(answers)})
    if not items:
        raise ValueError("no quiz items parsed from appchicken page")
    return items


def parse_quizjungdab(page: str):
    items = []
    for card in re.findall(r'<li class="qh-qcard".*?</li>', page, re.S):
        q_m = re.search(r'class="qh-qcard__q">(.*?)</p>', card, re.S)
        a_m = re.search(r'class="qh-qcard__a">(.*?)</span>', card, re.S)
        if not q_m or not a_m:
            continue
        question = plain(q_m.group(1))
        question = re.sub(r"^\[[^\]]*퀴즈\]\s*", "", question).strip()
        answer = plain(a_m.group(1))
        if question and answer:
            items.append({"quiz": question, "answer": answer})
    if not items:
        raise ValueError("no quiz items parsed from quizjungdab page")
    return items


def fetch_quiz_page(primary: str, fallback: str):
    errors = []
    try:
        return parse_appchicken(fetch(primary))
    except Exception as exc:  # try the fallback source
        errors.append(f"{primary}: {exc}")
    try:
        return parse_quizjungdab(fetch(fallback))
    except Exception as exc:
        errors.append(f"{fallback}: {exc}")
    raise ValueError("; ".join(errors))


def collect_quiz():
    result = []
    failures = []
    n = 0
    for _key, app, primary, fallback, factor, limit in QUIZ_SOURCES:
        try:
            items = fetch_quiz_page(primary, fallback)
        except Exception as exc:
            failures.append(f"{app}: {exc}")
            continue
        for item in items[:limit]:
            n += 1
            result.append(
                {
                    "id": f"q{n}",
                    "app": app,
                    "quiz": item["quiz"],
                    "answer": item["answer"],
                    "factor": factor,
                }
            )
    if not result:
        raise ValueError("; ".join(failures) or "no quiz items")
    return result, failures


# --------------------------------------------------------------------------
# public: yoochane.kr/surveys/
# --------------------------------------------------------------------------

def org_in_title(org: str, title: str) -> bool:
    tokens = re.findall(r"[0-9A-Za-z가-힣]{2,}", org)
    return any(tok in title for tok in tokens)


def parse_yoochane(page: str, today):
    items = []
    for m in re.finditer(r'<article class="hn-lp-item[^"]*"([^>]*)>(.*?)</article>', page, re.S):
        attrs, body = m.group(1), m.group(2)
        deadline = get_attr(attrs, "data-deadline")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", deadline):
            continue
        try:
            dl = datetime.strptime(deadline, "%Y-%m-%d").date()
        except ValueError:
            continue
        if dl < today:
            continue

        title_m = re.search(r'class="hn-lp-title"><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.S)
        if not title_m:
            continue
        url = html.unescape(title_m.group(1))
        title = plain(title_m.group(2))
        org_m = re.search(r'class="hn-lp-org">(.*?)</p>', body, re.S)
        org = re.sub(r"^주최\s*·\s*", "", plain(org_m.group(1))) if org_m else ""
        benefit_m = re.search(r'class="hn-lp-benefit">(.*?)</p>', body, re.S)
        prize = plain(benefit_m.group(1)) if benefit_m else ""
        prize = re.sub(r"^[^\w가-힣]+\s*", "", prize).strip()
        caution_m = re.search(r'class="hn-lp-caution">(.*?)</span>', body, re.S)
        caution = plain(caution_m.group(1)) if caution_m else ""

        haystack = f"{title} {caution} {prize}"
        if any(word in haystack for word in FOLLOW_WORDS):
            continue
        if any(word in caution for word in EXCLUDE_WORDS):
            continue
        if any(host in url for host in SNS_URL_HOSTS):
            continue

        if org and not org_in_title(org, title):
            title = f"{title} ({org})"

        if dl == today:
            due = f"{dl.month}/{dl.day} 오늘 마감"
        else:
            due = f"{dl.month}/{dl.day} 마감"

        items.append(
            {
                "title": title,
                "prize": prize,
                "due": due,
                "url": url,
                "_deadline": deadline,
            }
        )

    if not items:
        raise ValueError("no public surveys found on yoochane page")

    items.sort(key=lambda x: x["_deadline"])
    result = []
    for i, item in enumerate(items[:PUBLIC_LIMIT], 1):
        result.append(
            {
                "id": f"p{i}",
                "title": item["title"],
                "prize": item["prize"],
                "due": item["due"],
                "url": item["url"],
            }
        )
    return result


def collect_public():
    return parse_yoochane(fetch(PUBLIC_URL), datetime.now(KST).date())


# --------------------------------------------------------------------------
# merge & write
# --------------------------------------------------------------------------

def load_existing():
    if not OUT.exists():
        return {}
    try:
        data = json.loads(OUT.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as exc:
        print(f"[warn] existing apptech.json is unreadable: {exc}")
    return {}


def record_summary(text: str):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError:
            pass


def main() -> int:
    existing = load_existing()
    errors = {}
    new = {}

    # rewards
    try:
        new["rewards"] = collect_rewards()
        print(f"[rewards] {len(new['rewards'])} links")
    except Exception as exc:
        errors["rewards"] = str(exc)
        print(f"[rewards] FAILED: {exc}")
        traceback.print_exc()
        new["rewards"] = existing.get("rewards", [])

    # quiz
    try:
        new["quiz"], quiz_failures = collect_quiz()
        print(f"[quiz] {len(new['quiz'])} answers")
        if quiz_failures:
            errors["quiz_partial"] = " | ".join(quiz_failures)
            print(f"[quiz] partial failures: {errors['quiz_partial']}")
    except Exception as exc:
        errors["quiz"] = str(exc)
        print(f"[quiz] FAILED: {exc}")
        traceback.print_exc()
        new["quiz"] = existing.get("quiz", [])

    # public
    try:
        new["public"] = collect_public()
        print(f"[public] {len(new['public'])} surveys")
    except Exception as exc:
        errors["public"] = str(exc)
        print(f"[public] FAILED: {exc}")
        traceback.print_exc()
        new["public"] = existing.get("public", [])

    hard_failed = all(
        k in errors for k in ("rewards", "quiz", "public")
    )
    if hard_failed and not any(new.values()):
        print("[error] every source failed and no existing data to keep")
        record_summary("## Apptech collector: FAILED (all sources)\n" + json.dumps(errors, ensure_ascii=False, indent=1))
        return 1

    changed = any(
        json.dumps(new.get(k, []), ensure_ascii=False, sort_keys=True)
        != json.dumps(existing.get(k, []), ensure_ascii=False, sort_keys=True)
        for k in ("rewards", "quiz", "public")
    )

    if not changed:
        print("[status] no change")
        record_summary(
            f"## Apptech collector: no change ({datetime.now(KST):%Y-%m-%d %H:%M} KST)"
            + (f"\nErrors: `{json.dumps(errors, ensure_ascii=False)}`" if errors else "")
        )
        return 0

    now = datetime.now(KST)
    payload = {
        "updated": f"{now:%Y-%m-%d %H:%M} 갱신",
        "rewards": new["rewards"],
        "quiz": new["quiz"],
        "public": new["public"],
    }
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        f"[status] wrote apptech.json updated={payload['updated']} "
        f"rewards={len(payload['rewards'])} quiz={len(payload['quiz'])} public={len(payload['public'])}"
    )
    record_summary(
        f"## Apptech collector: updated {payload['updated']}\n"
        f"- rewards: {len(payload['rewards'])}\n"
        f"- quiz: {len(payload['quiz'])}\n"
        f"- public: {len(payload['public'])}"
        + (f"\nErrors: `{json.dumps(errors, ensure_ascii=False)}`" if errors else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
