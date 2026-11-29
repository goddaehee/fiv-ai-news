#!/usr/bin/env python3
"""P43 회귀 테스트: 만 단위 내림 수치의 NUMBERS-UNGROUNDED 오탐 차단.

배경 (실측, 2026-11-29호 run 46211373751): korea-post-breach 이야기의
출처 요약에 "at least 113,855 customers"·"at least 113,000 customers"이
실제로 있는데, LLM이 "11만 명 이상"으로 내림해 쓰자 NUMBERS-UNGROUNDED로
차단됐다. attempt 2의 sidecar hard 게이트는 이것 하나였으나, keynums
1개(3개 미만) 스키마 오류도 함께 실패시키고 있었다 — sidecar에 안
보이는 오류라, 그쪽은 P44에서 따로 고친다. attempt 3은 새로 4개 hard
게이트를 만들어 발행이 3일째 멈췄다.
→ 입력 스캔에서만 입력 정수 10,000 이상마다 만 단위 내림값
(mag:(V//10000)*10000)을 허용 집합에 더한다 (P41과 같은 입력 전용
보강 방식). "11만 3,855명"은 normalize 합성으로 이미 통과하고, 단독
"11만"만 새로 연결된다. 출력 추출은 불변.
픽스처 문장은 실측 아티팩트 요약을 축약한 것이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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


def _it(source, title, url, summary=""):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": summary, "published": "2026-11-29T09:00:00+09:00"}


def _by_url(items):
    out = {}
    for it in items:
        out.setdefault(url_core(it["url"]), it)
    return out


def _analysis(aid, url, bullets, body):
    return {"id": aid, "title": "t", "bullets": bullets, "body": body,
            "takeaway": "판단입니다. 다음 행동을 하면 됩니다.", "extra": "",
            "sources": [{"url": url}]}


KH_URL = "https://www.koreaherald.com/article/10599913"
KH = _it(
    "The Korea Herald",
    "Korea Post confirms data breach affecting at least 113,000 customers",
    KH_URL,
    "Korea Post confirms data breach affecting at least 113,000 customers",
)
BI_URL = "https://beinsure.com/korea-post-cyberattack-exposes-personal-data/"
BI = _it(
    "Beinsure",
    "Korea Post cyberattack exposes personal data of at least 113,855 customers",
    BI_URL,
    "Korea Post cyberattack exposes personal data of at least 113,855 customers",
)

# ---------- 1. 실측 케이스: 113,855명 → "11만 명 이상" 근거 인정 ----------
a = _analysis(
    "korea-post-breach", KH_URL,
    ["최소 11만 3,855명 고객 정보 영향"],
    ["한국 우정사업본부가 사이버 공격을 받아 고객 개인정보가 노출됐다고 "
     "밝혔습니다. 이번 침해로 적어도 11만 3,855명의 고객 정보가 노출된 "
     "것으로 전해졌습니다. 해외 매체도 이 사건을 보도하며 11만 명 이상이라는 "
     "규모를 확인했습니다."],
)
d = _numbers_grounded_detail(a, _by_url([KH, BI]))
ok("113,855명 → '11만 명 이상' grounded", d["grounded"] and not d["bad"])

# ---------- 2. 정확한 합성 표기는 그대로 통과 (회귀 방지) ----------
a2 = _analysis(
    "korea-post-breach", KH_URL,
    ["최소 11만 3,855명 고객 정보 영향"],
    ["이번 침해로 적어도 11만 3,855명의 고객 정보가 노출됐습니다."],
)
d2 = _numbers_grounded_detail(a2, _by_url([KH, BI]))
ok("'11만 3,855명' 정확한 합성 표기 통과", d2["grounded"] and not d2["bad"])

# ---------- 3. 음성 대조: 다른 만 단위 내림은 여전히 차단 ----------
a3 = _analysis(
    "korea-post-breach", KH_URL,
    ["최소 11만 3,855명 고객 정보 영향"],
    ["이번 침해로 적어도 12만 명의 고객 정보가 노출됐습니다."],
)
d3 = _numbers_grounded_detail(a3, _by_url([KH, BI]))
ok("근거 없는 '12만'은 여전히 차단",
   not d3["grounded"] and any(b["raw"] == "12만" for b in d3["bad"]))

# ---------- 4. 음성 대조: 10,000 미만 입력만으로는 내림이 생기지 않는다 ----------
SM_URL = "https://example.com/small-breach"
sm = _it("Example", "Small breach affects 3,855 users", SM_URL,
         "A small breach affects 3,855 users, the operator said.")
a4 = _analysis("small-breach", SM_URL,
               ["3,855명 영향"],
               ["이번 침해로 11만 명의 정보가 노출됐습니다."])
d4 = _numbers_grounded_detail(a4, _by_url([sm]))
ok("입력 3,855명만으로는 '11만'이 근거가 되지 않는다",
   not d4["grounded"] and any(b["raw"] == "11만" for b in d4["bad"]))

# ---------- 5. 경계: 딱 10,000이면 "1만"이 근거가 된다 ----------
TEN_URL = "https://example.com/ten-thousand"
ten = _it("Example", "Event draws 10,000 visitors", TEN_URL,
          "The event drew 10,000 visitors on the first day.")
a5 = _analysis("ten-thousand", TEN_URL,
               ["1만 명 방문"],
               ["첫날 1만 명이 방문했습니다."])
d5 = _numbers_grounded_detail(a5, _by_url([ten]))
ok("입력 10,000명 → '1만 명' grounded", d5["grounded"] and not d5["bad"])

# ---------- 6. 경계: 9,999이면 "1만"이 근거가 되지 않는다 ----------
NINE_URL = "https://example.com/nine-thousand"
nine = _it("Example", "Event draws 9,999 visitors", NINE_URL,
           "The event drew 9,999 visitors on the first day.")
a6 = _analysis("nine-thousand", NINE_URL,
               ["1만 명 방문"],
               ["첫날 1만 명이 방문했습니다."])
d6 = _numbers_grounded_detail(a6, _by_url([nine]))
ok("입력 9,999명으로는 '1만'이 근거가 되지 않는다",
   not d6["grounded"] and any(b["raw"] == "1만" for b in d6["bad"]))

print(f"test_p43: PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
