#!/usr/bin/env python3
"""P59 회귀 테스트: 2026-12-22·23호 미발행 — 단일 수치 차단 3종.

12-14~12-21 연속 8일 발행 뒤 12-22호가 두 실행 모두, 12-23호가
첫 실행에서 validate에 막혔다. 12-23호 세 attempt의 hard 게이트는
전부 NUMBERS-UNGROUNDED 수치 1개씩이었다.

1. "7,500만" (attempt 3) — 인용 출처 제목이 "AT&T to invest $75 mn
   in cybersecurity..."인데 NUM_RE가 "$75"까지만 잡아 mag:75가 됐고,
   정확한 환산 7,500만(mag:75000000)이 미근거로 차단됐다.
   mn/mln(백만)·bn/bln(십억) 약어를 입력 스캔에서만 규모로 연결한다.
2. "21일" (attempt 2) — 출처 요약 "Apple on Monday released...",
   발행일 2026-12-22(화). LLM이 "12월 21일 월요일"로 옮긴 것은
   정확한 변환인데 요일명에는 숫자가 없어 차단됐다.
   요일명을 발행일 기준 가장 최근 해당 요일의 '일' 숫자로 연결한다.
   미래 요일(next/by Monday 등)은 연결하지 않는다.
3. "400만" (attempt 1) — extra(그 밖에)에 인용 출처에 없는
   Guitar Center 유출 소식을 수치와 함께 썼다. extra는 프롬프트상
   sources에 있는 소식만 쓰는 칸이라, 최고 attempt 수리 단계에서
   미근거 수치가 든 extra는 통째로 비운다. 본문·불릿·시사점의
   수치는 건드리지 않는다 (핵심 수치를 지우면 이야기가 무너진다).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _repair_existing_issue
from validate import _numbers_grounded_detail, url_core

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, summary="", published="2026-12-22T11:39:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": summary, "published": published}


def _analysis(aid, body, urls, extra=None, bullets=None):
    a = {
        "id": aid,
        "title": aid,
        "bullets": bullets or [],
        "body": body,
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": u, "handle": "example.org"} for u in urls],
    }
    if extra is not None:
        a["extra"] = extra
    return a


def _detail(analysis, items):
    return _numbers_grounded_detail(
        analysis, {url_core(it["url"]): it for it in items})


# --- 1. mn/mln/bn/bln 규모 약어 -------------------------------------------
att_items = [_it(
    "Beinsure",
    "AT&T to invest $75 mn in cybersecurity to settle FCC data breach "
    "investigation",
    "https://beinsure.example/att",
    "AT&T to invest $75 mn in cybersecurity to settle FCC data breach "
    "investigation")]
att = _analysis("att-fcc-settlement", [
    "합의의 골자는 벌금 대신 7,500만 달러 규모의 사이버보안 투자를 "
    "진행하는 것으로 알려졌습니다.",
], ["https://beinsure.example/att"])
d = _detail(att, att_items)
ok("$75 mn -> 7,500만 통과", d["grounded"] and d["bad"] == [])

hmrc_items = [_it(
    "Beinsure",
    "HMRC data breach investigation reveals theft of 8.5 mn people's "
    "personal data",
    "https://beinsure.example/hmrc",
    "HMRC data breach investigation reveals theft of 8.5 mn people's "
    "personal data")]
hmrc = _analysis("hmrc-breach", [
    "개인정보 약 850만 건이 도난당한 것으로 알려졌습니다.",
], ["https://beinsure.example/hmrc"])
d = _detail(hmrc, hmrc_items)
ok("8.5 mn -> 850만 통과", d["grounded"] and d["bad"] == [])

bn_items = [_it(
    "Example", "Chipmaker plans $2.5 bn factory expansion",
    "https://example.org/bn", "The chipmaker plans a $2.5 bn expansion.")]
bn = _analysis("chip-factory", [
    "공장 확장에 25억 달러를 투입할 계획입니다.",
], ["https://example.org/bn"])
d = _detail(bn, bn_items)
ok("$2.5 bn -> 25억 통과", d["grounded"] and d["bad"] == [])

att_bad = _analysis("att-fcc-settlement", [
    "합의 규모는 9,000만 달러로 알려졌습니다.",
], ["https://beinsure.example/att"])
d = _detail(att_bad, att_items)
ok("다른 규모 9,000만은 여전히 차단",
   not d["grounded"] and [b["raw"] for b in d["bad"]] == ["9000만"])

# --- 2. 요일명 -> 가장 최근 해당 요일의 날짜 -------------------------------
apple_items = [_it(
    "The Hacker News",
    "Apple Patches iPhone Zero-Day Vulnerability Suspected of "
    "Exploitation in Targeted Attacks",
    "https://thehackernews.example/apple",
    "Apple on Monday released a new version of iOS and iPadOS to "
    "address a security flaw.",
    published="2026-12-22T11:39:00+09:00")]  # 2026-12-22는 화요일
apple = _analysis("apple-zeroday", [
    "애플이 12월 21일 월요일 iOS와 iPadOS 새 버전을 내놨습니다.",
], ["https://thehackernews.example/apple"])
d = _detail(apple, apple_items)
ok("on Monday(발행 화요일) -> 21일 통과", d["grounded"] and d["bad"] == [])

apple_bad = _analysis("apple-zeroday", [
    "애플이 12월 20일 일요일 새 버전을 내놨습니다.",
], ["https://thehackernews.example/apple"])
d = _detail(apple_bad, apple_items)
ok("요일과 다른 20일은 여전히 차단",
   not d["grounded"] and [b["raw"] for b in d["bad"]] == ["20일"])

future_items = [_it(
    "Example", "Patch deadline set for carriers",
    "https://example.org/deadline",
    "Carriers must apply the patch by Monday, the regulator said.",
    published="2026-12-22T11:39:00+09:00")]
future = _analysis("patch-deadline", [
    "통신사는 21일까지 패치를 적용해야 합니다.",
], ["https://example.org/deadline"])
d = _detail(future, future_items)
ok("미래 요일 by Monday는 연결하지 않음",
   not d["grounded"] and [b["raw"] for b in d["bad"]] == ["21일"])

# --- 3. 수리 단계에서 미근거 수치 든 extra 비우기 ---------------------------
snap = {"date": "2026-12-23", "items": att_items}
issue = {
    "date": "2026-12-23",
    "briefing": [],
    "keynums": [],
    "analysis": [_analysis(
        "att-fcc-settlement",
        ["합의의 골자는 벌금 대신 7,500만 달러 규모의 사이버보안 "
         "투자를 진행하는 것으로 알려졌습니다. " * 8],
        ["https://beinsure.example/att"],
        extra="그 밖에: 같은 security 소식으로 Guitar Center가 "
              "400만 명이 넘는 고객 정보 유출을 공시했다고 "
              "SC Media가 전했습니다.",
        bullets=["투자 규모는 7,500만 달러로 알려졌습니다."],
    )],
}
applied = _repair_existing_issue(issue, snap, None)
ok("미근거 수치 든 extra 비움",
   issue["analysis"][0]["extra"] == ""
   and applied.get("extra_dropped") == ["att-fcc-settlement"])
ok("본문·불릿 수치는 그대로",
   "7,500만" in issue["analysis"][0]["body"][0]
   and "7,500만" in issue["analysis"][0]["bullets"][0])

issue2 = {
    "date": "2026-12-23",
    "briefing": [],
    "keynums": [],
    "analysis": [_analysis(
        "att-fcc-settlement",
        ["합의의 골자는 벌금 대신 7,500만 달러 규모의 사이버보안 "
         "투자를 진행하는 것으로 알려졌습니다. " * 8],
        ["https://beinsure.example/att"],
        extra="그 밖에: 투자 규모 7,500만 달러는 벌금이 아니라 "
              "보안 개선 조건 형태로 알려졌습니다.",
    )],
}
applied2 = _repair_existing_issue(issue2, snap, None)
ok("근거 있는 extra는 유지",
   "7,500만" in issue2["analysis"][0]["extra"]
   and applied2.get("extra_dropped") == [])

print(f"test_p59: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
