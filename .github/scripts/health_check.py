#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주간 헬스체크 — 사이트 3곳 · 블로그 6곳 · 유튜브 RSS 4개 · AdSense 스니펫/ads.txt.

261221_04 A안(공개 저장소 Actions 점검)으로 등록된 결정적 점검 스크립트.
네트워크만 읽고 아무것도 바꾸지 않는다. 결과는 reports/health-check.md 로 쓰고,
실패(FAIL)가 있으면 종료 코드와 GITHUB_OUTPUT의 failed 값을 통해 이슈 등록 단계에 알린다.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.strftime("%Y-%m-%d")
UA = "Mozilla/5.0 (compatible; ChomibinineHealthCheck/1.0; +https://chomibinine.github.io/)"
TIMEOUT = 25
ADSENSE_PUB = "9954282181306694"  # ca-pub-9954282181306694 (ads.txt: pub-9954282181306694)

# (key, 표시 이름, URL, AdSense 기대 여부)
SITES = [
    ("hub", "초미비니 허브", "https://chomibinine.github.io/", False),
    ("knowledge-root", "KnowledgeRoot (지식뿌리)", "https://knowledge-root.vercel.app/", True),
    ("destinyroot", "DestinyRoot (운명뿌리)", "https://destinyroot.vercel.app/", True),
]

# (key, 표시 이름, 홈 URL, 피드 URL, 종류)
BLOGS = [
    ("oesinteolgi", "외신털기 (Google)", "https://oesinteolgi.blogspot.com/",
     "https://oesinteolgi.blogspot.com/feeds/posts/default?alt=json&max-results=1", "blogger"),
    ("asinayotv-blog", "아시나요티비 (Google)", "https://asinayotv.blogspot.com/",
     "https://asinayotv.blogspot.com/feeds/posts/default?alt=json&max-results=1", "blogger"),
    ("destinyroot-blog", "DestinyRoot (Google)", "https://destinyroot.blogspot.com/",
     "https://destinyroot.blogspot.com/feeds/posts/default?alt=json&max-results=1", "blogger"),
    ("destinote", "운명노트 (Google)", "https://destinote.blogspot.com/",
     "https://destinote.blogspot.com/feeds/posts/default?alt=json&max-results=1", "blogger"),
    ("beyondtheexam", "시험엔 안 나오는데 (Google)", "https://beyondtheexam.blogspot.com/",
     "https://beyondtheexam.blogspot.com/feeds/posts/default?alt=json&max-results=1", "blogger"),
    ("naver-asinayotv", "네이버 블로그 asinayotv (AI 비서회의)", "https://blog.naver.com/asinayotv",
     "https://rss.blog.naver.com/asinayotv.xml", "naver"),
]

# (key, 표시 이름, 핸들, channel_id)
YOUTUBE = [
    ("yt-asinayotv", "아시나요TV", "@asinayotv", "UCk9OVDFX_SPVTSLvJ5Xe9Hw"),
    ("yt-joahaeenglish", "좋아해영어", "@JoahaeEnglish", "UCGAL_53QRA7QqEEKZUY5-zA"),
    ("yt-aibiseohoeui", "AI 비서회의", "@aibiseohoeui", "UCuPfS1f7lP-L242S4NJTRMw"),
    ("yt-destinyroot", "운명뿌리", "", "UCSoH_jSqgHNzClPuSGT3vjg"),
]


def _fetch_once(url, timeout=TIMEOUT):
    """(status, text, error) 반환. HTTP 오류도 status와 본문을 돌려준다."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko,en;q=0.8",
        "Accept-Encoding": "identity",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw.decode("utf-8", errors="replace"), None
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
            return e.code, raw.decode("utf-8", errors="replace"), None
        except Exception as e2:  # noqa: BLE001
            return e.code, "", str(e2)
    except Exception as e:  # noqa: BLE001
        return None, "", str(e)


def fetch(url, timeout=TIMEOUT, retries=0, backoff=(4, 10)):
    """HTTP 429/503(일시 제한)만 지정한 횟수만큼 쉬었다가 다시 요청한다."""
    status, text, err = _fetch_once(url, timeout)
    for i in range(retries):
        if status not in (429, 503):
            break
        time.sleep(backoff[min(i, len(backoff) - 1)])
        status, text, err = _fetch_once(url, timeout)
    return status, text, err


def extract_title(html):
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip()[:120]


def days_ago(iso_text):
    """ISO8601/RFC822 문자열 → (표시용 날짜, 지난 일수) 또는 (원문, None)."""
    if not iso_text:
        return "", None
    dt = None
    try:
        s = iso_text.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    except Exception:  # noqa: BLE001
        try:
            dt = parsedate_to_datetime(iso_text)
        except Exception:  # noqa: BLE001
            return iso_text[:40], None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    dt_kst = dt.astimezone(KST)
    delta = (NOW - dt_kst).days
    return dt_kst.strftime("%Y-%m-%d %H:%M KST"), delta


results = []  # {"group","name","status","detail"}
FAIL = 0
WARN = 0


def add(group, name, status, detail):
    global FAIL, WARN
    if status == "FAIL":
        FAIL += 1
    elif status == "WARN":
        WARN += 1
    results.append({"group": group, "name": name, "status": status, "detail": detail})


# ---------- 1. 사이트 3곳 + ads.txt ----------
for key, name, url, adsense_expected in SITES:
    status, html, err = fetch(url, retries=1, backoff=(4,))
    if status != 200:
        add("사이트", name, "FAIL", f"HTTP {status if status is not None else 'ERR'} · {url} · {err or 'no response'}")
        continue
    title = extract_title(html)
    detail = f"HTTP 200 · 제목: {title or '(없음)'}"
    if not title:
        add("사이트", name, "WARN", detail + " · <title> 없음")
    else:
        add("사이트", name, "PASS", detail)

    # AdSense 스니펫
    has_pub = f"ca-pub-{ADSENSE_PUB}" in html
    has_ads = "adsbygoogle" in html
    if adsense_expected:
        if has_pub and has_ads:
            add("AdSense 스니펫", name, "PASS", f"ca-pub-{ADSENSE_PUB} · adsbygoogle 확인")
        elif has_pub or has_ads:
            add("AdSense 스니펫", name, "FAIL", f"일부만 존재(pub={has_pub}, adsbygoogle={has_ads}) · {url}")
        else:
            add("AdSense 스니펫", name, "FAIL", f"ca-pub-{ADSENSE_PUB}/adsbygoogle 없음 · {url}")
    else:
        add("AdSense 스니펫", name, "INFO", f"AdSense 미연결 사이트(pub={has_pub}, adsbygoogle={has_ads}) — 판정 제외")

    # ads.txt
    at_status, at_text, at_err = fetch(url.rstrip("/") + "/ads.txt")
    at_body = at_text.strip()
    if adsense_expected:
        if at_status == 200 and f"pub-{ADSENSE_PUB}" in at_body and "DIRECT" in at_body.upper():
            add("ads.txt", name, "PASS", f"HTTP 200 · {at_body.splitlines()[0][:100]}")
        elif at_status == 200:
            add("ads.txt", name, "FAIL", f"HTTP 200 이지만 pub-{ADSENSE_PUB} DIRECT 항목 없음(본문 {len(at_body)}B)")
        else:
            add("ads.txt", name, "FAIL", f"HTTP {at_status if at_status is not None else 'ERR'} · {at_err or ''}")
    else:
        if at_status == 200 and at_body:
            add("ads.txt", name, "INFO", f"HTTP 200 · {len(at_body)}B")
        elif at_status == 200:
            add("ads.txt", name, "WARN", "HTTP 200 이지만 0바이트(비어 있음) — AdSense 미연결 사이트")
        else:
            add("ads.txt", name, "INFO", f"HTTP {at_status if at_status is not None else 'ERR'} · 없음(AdSense 미연결 사이트)")

# ---------- 2. 블로그 6곳(구글 5 + 네이버 1) ----------
for bi, (key, name, home, feed_url, kind) in enumerate(BLOGS):
    # Blogger 는 짧은 간격의 연속 요청에 HTTP 429(일시 제한)를 주므로 2.5초 간격 + 429 시 재시도
    if bi > 0:
        time.sleep(2.5)
    status, html, err = fetch(home, retries=2, backoff=(5, 12))
    page_title = ""
    if status == 200:
        page_title = extract_title(html)
        add("블로그", name, "PASS", f"HTTP 200 · 제목: {page_title or '(없음)'}")
        if kind == "blogger":
            has_pub = f"ca-pub-{ADSENSE_PUB}" in html
            add("AdSense 스니펫", name, "PASS" if has_pub else "FAIL",
                (f"ca-pub-{ADSENSE_PUB} 확인" if has_pub else f"ca-pub-{ADSENSE_PUB} 없음 · {home}"))
    elif status in (429, 503):
        # 일시적 요청 제한 — 실패 티켓 대상이 아니다. 피드로 제목·최신 글을 확인한다.
        add("블로그", name, "WARN", f"HTTP {status} 일시 제한(재시도 2회 후) · {home} — 피드 기준으로 확인")
        if kind == "blogger":
            add("AdSense 스니펫", name, "WARN", f"홈페이지 HTTP {status} 로 스니펫 미확인 — 다음 주 점검에서 재확인")
    else:
        add("블로그", name, "FAIL", f"HTTP {status if status is not None else 'ERR'} · {home} · {err or 'no response'}")

    # 최신 글(피드)
    fs, body, ferr = fetch(feed_url, retries=1, backoff=(4,))
    latest_title, latest_date, latest_days, feed_title = "", "", None, ""
    if fs != 200 or not body.strip():
        add("최신 글", name, "FAIL", f"피드 HTTP {fs if fs is not None else 'ERR'} · {feed_url} · {ferr or ''}")
        continue
    try:
        if kind == "blogger":
            data = json.loads(body)
            feed_title = (data.get("feed", {}).get("title", {}).get("$t", "") or "").strip()
            entry = (data.get("feed", {}).get("entry") or [{}])[0]
            latest_title = entry.get("title", {}).get("$t", "")
            published = entry.get("published", {}).get("$t", "")
        else:  # naver RSS
            root = ET.fromstring(body)
            feed_title = (root.findtext("./channel/title") or "").strip()
            item = root.find("./channel/item")
            if item is not None:
                latest_title = (item.findtext("title") or "").strip()
                published = (item.findtext("pubDate") or "").strip()
            else:
                published = ""
    except Exception as e:  # noqa: BLE001
        add("최신 글", name, "FAIL", f"피드 파싱 실패 · {feed_url} · {str(e)[:120]}")
        continue

    if not latest_title:
        add("최신 글", name, "FAIL", f"피드에 글이 없음 · {feed_url}")
        continue
    latest_date, latest_days = days_ago(published)
    detail = f"최신 글: {latest_title[:70]} ({latest_date}" + (f" · {latest_days}일 전" if latest_days is not None else "") + ")"
    if feed_title and not page_title:
        detail = f"피드 제목: {feed_title} · " + detail
    if latest_days is not None and latest_days > 14:
        add("최신 글", name, "WARN", detail + " — 14일 넘게 새 글이 없음")
    else:
        add("최신 글", name, "PASS", detail)

# ---------- 3. 유튜브 채널 RSS 4개 ----------
for yi, (key, name, handle, channel_id) in enumerate(YOUTUBE):
    # 유튜브도 GitHub Actions 러너 IP에 HTTP 503(일시 제한)을 간헐적으로 준다 → 간격 + 재시도, 최종 429/503은 WARN
    if yi > 0:
        time.sleep(1.5)
    feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    status, body, err = fetch(feed_url, retries=3, backoff=(3, 8, 15))
    if status in (429, 503):
        add("유튜브 RSS", name, "WARN", f"HTTP {status} 일시 제한(재시도 3회 후) · {feed_url} — 다음 주 점검에서 재확인")
        continue
    if status != 200 or not body.strip():
        add("유튜브 RSS", name, "FAIL", f"HTTP {status if status is not None else 'ERR'} · {feed_url} · {err or ''}")
        continue
    try:
        root = ET.fromstring(body)
        ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        feed_title = (root.findtext("./atom:title", default="", namespaces=ns) or "").strip()
        entries = root.findall("./atom:entry", ns)
        if entries:
            e0 = entries[0]
            v_title = (e0.findtext("./atom:title", default="", namespaces=ns) or "").strip()
            published = (e0.findtext("./atom:published", default="", namespaces=ns) or "").strip()
            date_text, days = days_ago(published)
            detail = f"{handle or channel_id} · 채널명: {feed_title} · 최신: {v_title[:60]} ({date_text}" + (
                f" · {days}일 전" if days is not None else "") + ")"
            if days is not None and days > 30:
                add("유튜브 RSS", name, "WARN", detail + " — 30일 넘게 새 영상이 없음")
            else:
                add("유튜브 RSS", name, "PASS", detail)
        else:
            add("유튜브 RSS", name, "WARN", f"{handle or channel_id} · 채널명: {feed_title} · 공개 영상 항목 없음")
    except Exception as e:  # noqa: BLE001
        add("유튜브 RSS", name, "FAIL", f"RSS 파싱 실패 · {feed_url} · {str(e)[:120]}")

# ---------- 4. 보고서 ----------
lines = []
lines.append(f"# 주간 헬스체크 보고서 — {TODAY}")
lines.append("")
lines.append(f"- 실행: {NOW.strftime('%Y-%m-%d %H:%M KST')} · `chomibinine/chomibinine.github.io` Actions (261221_04 A안)")
lines.append("- 대상: 사이트 3곳 · Google 블로그 5곳 + 네이버 블로그 1곳 · 유튜브 채널 RSS 4개 · AdSense 스니펫/ads.txt")
lines.append(f"- 결과: **PASS {sum(1 for r in results if r['status'] == 'PASS')} · WARN {WARN} · FAIL {FAIL}**")
lines.append("")
lines.append("| 구분 | 대상 | 판정 | 내용 |")
lines.append("|---|---|---|---|")
for r in results:
    detail = r["detail"].replace("|", "\\|").replace("\n", " ")
    lines.append(f"| {r['group']} | {r['name']} | {r['status']} | {detail} |")
lines.append("")
if FAIL:
    lines.append("## ❌ 실패(FAIL) 항목 — 운영 티켓 대상")
    for r in results:
        if r["status"] == "FAIL":
            lines.append(f"- **{r['group']} · {r['name']}**: {r['detail']}")
    lines.append("")
else:
    lines.append("실패(FAIL) 항목 없음. ✅")
    lines.append("")
lines.append("---")
lines.append("점검 규칙: Drive `00_비서회의실`이 정본(SSOT)이며, 이 보고서는 점검 결과 스냅샷입니다. "
             "실패 항목은 운영 티켓 Issue로 등록됩니다(Issue는 운영 티켓 전용).")
lines.append("")

report = "\n".join(lines)
os.makedirs("reports", exist_ok=True)
with open("reports/health-check.md", "w", encoding="utf-8") as f:
    f.write(report)

summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
if summary_path:
    with open(summary_path, "a", encoding="utf-8") as f:
        f.write(report)

out_path = os.environ.get("GITHUB_OUTPUT")
if out_path:
    with open(out_path, "a", encoding="utf-8") as f:
        f.write(f"date={TODAY}\n")
        f.write(f"failed={FAIL}\n")
        f.write(f"warned={WARN}\n")

print(report)
sys.exit(0)
