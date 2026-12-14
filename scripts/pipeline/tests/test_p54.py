#!/usr/bin/env python3
"""P54 회귀 테스트: 2026-12-13호 미발행 — NUMBERS-UNGROUNDED 오탐 3종.

두 실행 8 attempt에서 hard 수치 차단은 13건이었고 전부 오탐이었다
(진짜 환각 0건). 표기는 네 종류뿐이었다.

1. "1인당" (6건) — 단위 표현인데 NUM_RE가 "1인"을 수치로 뽑았다.
   전부 "1인당 배분 규모는 확인되지 않았다"류의 미확인 서술이었다.
   → normalize_num_text에서 "1인당" 마스킹. "11인당"은 실제 수량이라
   건드리지 않고, "1인" 단독도 여전히 수치로 본다.
2. "12일" (2건) — payload published_ko를 옮긴 "12월 12일 보도"인데
   허용 집합이 title+summary만 스캔해 발행일 숫자가 없었다.
   → 인용 아이템 발행일의 '일' 숫자를 허용 집합에 추가.
3. "50만" (4건) — 같은 APEXX 침해의 라이언에어 피해 50만 명을
   버진애틀랜틱·LOT 분석이 비교 인용. 같은 호 라이언에어 분석
   본문에 근거와 함께 실린 수치인데 인용 쪽 범위 밖이라 차단됐다.
   → 다른 analysis가 자기 근거로 밝힌 수치의 교차 인용 허용.
   호 어디에도 근거 없이 등장했거나 입력에만 있고 호가 밝히지 않은
   수치는 여전히 차단된다.

잔존: 홈 analysis 없이 extra에서만 교차 인용한 수치(12/13호
"12월 21일 나스닥 편입")는 여전히 차단된다 — 의도된 보수성이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import NUM_RE, normalize_num_text
from validate import (
    _issue_number_context,
    _numbers_grounded_detail,
    collect_structured_errors,
    url_core,
)

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, summary="", published="2026-12-12T05:16:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": summary, "published": published}


def _analysis(aid, body, urls, extra=None):
    a = {
        "id": aid,
        "title": aid,
        "bullets": [],
        "body": body,
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": u, "handle": "example.org"} for u in urls],
    }
    if extra:
        a["extra"] = extra
    return a


def _by_url(items):
    return {url_core(it["url"]): it for it in items}


def _detail(analysis, items):
    return _numbers_grounded_detail(analysis, _by_url(items))


# --- 1. 1인당 마스킹 -------------------------------------------------------
ok("1인당 마스킹", "1인" not in normalize_num_text("1인당 배분 규모"))
ok("11인당은 유지", "11인" in normalize_num_text("11인당 배분 규모"))
ok("1인 단독은 유지", "1인" in normalize_num_text("직원 1인이 맡았다"))
ok("마스킹 후 수치 추출 없음",
   NUM_RE.findall(normalize_num_text("1인당 배분되는 금액은 확인되지 않았습니다")) == [])

tom_items = [_it("CNBC", "Tom Brown to donate shares to nearly 20 million children",
                 "https://cnbc.example/tom",
                 "Anthropic co-founder Tom Brown plans to gift shares "
                 "benefiting nearly 20 million children over 15 years.")]
tom = _analysis("tom-brown-gift", [
    "약 2,000만 명의 어린이가 대상입니다. 1인당 배분되는 금액은 "
    "전달된 보도 요약에서는 확인되지 않았습니다.",
], ["https://cnbc.example/tom"])
d = _detail(tom, tom_items)
ok("1인당 본문 통과", d["grounded"] and d["bad"] == [])

tom_bad = _analysis("tom-brown-gift", [
    "약 2,000만 명의 어린이가 대상이며 직원 1인이 전담합니다.",
], ["https://cnbc.example/tom"])
d = _detail(tom_bad, tom_items)
ok("근거 없는 1인 단독은 여전히 차단",
   not d["grounded"] and [b["raw"] for b in d["bad"]] == ["1인"])

# --- 2. 발행일 '일' 숫자 허용 ----------------------------------------------
price_items = [_it("SCMP", "Hong Kong retailer Pricerite hit by data breach",
                   "https://scmp.example/price",
                   "Pricerite confirmed a breach affecting 1.3 million members.",
                   published="2026-12-12T17:59:00+09:00")]
price = _analysis("pricerite-breach", [
    "회원 약 130만 명에 이르는 데이터 유출 피해를 확인했다고 "
    "남중국조간이 12월 12일 보도했습니다.",
], ["https://scmp.example/price"])
d = _detail(price, price_items)
ok("발행일 12일 통과", d["grounded"] and d["bad"] == [])

price_bad = _analysis("pricerite-breach", [
    "회원 약 130만 명의 피해가 21일 동안 이어졌습니다.",
], ["https://scmp.example/price"])
d = _detail(price_bad, price_items)
ok("발행일 아닌 21일은 여전히 차단",
   not d["grounded"] and [b["raw"] for b in d["bad"]] == ["21일"])

# --- 3. 교차 분석 인용 ------------------------------------------------------
ryan_items = [_it("BleepingComputer",
                  "Ryanair data breach at payment provider impacts 500,000 passengers",
                  "https://bc.example/ryan",
                  "A breach at APEXX exposed approximately 500,000 passengers.")]
virgin_items = [_it("Digg", "Virgin Atlantic says APEXX breach affected customers",
                    "https://digg.example/virgin",
                    "Virgin Atlantic said about 100 customers were affected "
                    "in the APEXX breach.")]
ryan = _analysis("ryanair-breach", [
    "라이언에어는 결제 대행사 APEXX 침해로 약 50만 명의 승객 정보가 "
    "노출됐다고 밝혔습니다.",
], ["https://bc.example/ryan"])
virgin = _analysis("virgin-atlantic-apexx", [
    "버진애틀랜틱은 약 100명이 영향을 받았다고 밝혔습니다. "
    "라이언에어의 약 50만 명과 같은 사건에서 나온 숫자지만 분모가 다릅니다.",
], ["https://digg.example/virgin"])
items = ryan_items + virgin_items

# 단독 판정에서는 여전히 차단 (교차 허용은 호 단위 판정에서만)
d = _detail(virgin, items)
ok("단독 판정에서는 교차 수치 차단 유지", not d["grounded"])

issue = {"briefing": [], "analysis": [ryan, virgin]}
errs = collect_structured_errors(issue, _by_url(items))
ok("호 단위 판정에서 교차 인용 통과",
   not [e for e in errs if e["code"] == "NUMBERS-UNGROUNDED"])

# 홈 analysis가 근거 없이 밝힌 수치는 교차 허용 대상이 아니다
ryan_ungrounded = _analysis("ryanair-breach", [
    "라이언에어는 약 50만 명의 승객 정보가 노출됐다고 밝혔습니다.",
], ["https://digg.example/virgin"])  # 50만 근거 없는 출처만 인용
issue2 = {"briefing": [], "analysis": [ryan_ungrounded, virgin]}
errs2 = collect_structured_errors(issue2, _by_url(items))
bad2 = [e for e in errs2 if e["code"] == "NUMBERS-UNGROUNDED"]
ok("근거 없는 홈 수치의 교차 인용은 차단",
   any(e["analysis_id"] == "virgin-atlantic-apexx" for e in bad2))

# 입력에만 있고 호가 밝히지 않은 수치는 교차 허용 대상이 아니다
virgin_alone = _analysis("virgin-atlantic-apexx", [
    "버진애틀랜틱은 약 100명이 영향을 받았고, 다른 항공사에서는 "
    "약 50만 명이 노출됐습니다.",
], ["https://digg.example/virgin"])
issue3 = {"briefing": [], "analysis": [virgin_alone]}
errs3 = collect_structured_errors(issue3, _by_url(items))
ok("호가 밝히지 않은 입력 수치는 차단",
   any(e["code"] == "NUMBERS-UNGROUNDED" for e in errs3))

# 교차 허용 집합 자체 확인: 자기 수치는 자기 extra에 들어가지 않는다
ctx = _issue_number_context([ryan, virgin], _by_url(items))
ok("교차 집합에 홈 수치 포함", "mag:500000" in ctx[1][3])
ok("자기 수치는 자기 교차 집합 제외", "mag:500000" not in ctx[0][3])

print(f"p54 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
