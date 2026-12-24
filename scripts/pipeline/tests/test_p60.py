#!/usr/bin/env python3
"""P60 회귀 테스트: 게이트 실패의 결정적 부분 구제.

2026-12-22호는 근거 없는 수치 1~2건(NUMBERS-UNGROUNDED)과 중복
게이트(DUP-001/002) 때문에 attempt 3개가 전부 죽었다. P60는 게이트를
낮추지 않고 나쁜 문장만 걷어낸다. 패널 4석(2026-12-23) 공통 조건을
고정한다: analysis 단위 트랜잭션(상한·첫 문장·지시어 연쇄·takeaway
비움·depth 연쇄 시 되돌림), 교차 인용 고정점, 수치 구제 뒤 DUP 충전,
멱등, 깨끗한 호 무변경.
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import NUM_RE, _salvage_gate_failures, normalize, normalize_num_text
from validate import _numbers_grounded, url_core

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


URL_A = "https://example-news.test/a"
URL_B = "https://example-news.test/b"


def _snap():
    return {"date": "2026-12-22", "items": [
        {"source": "테스트뉴스", "kind": "news", "title": "매출 발표",
         "url": URL_A,
         "summary": "회사 매출이 100억 달러를 기록했고 전년보다 20% "
                    "늘었다는 발표가 나왔다. 피해 규모는 50만 명으로 "
                    "집계됐다는 설명도 함께 나왔다.",
         "published": "2026-12-22T05:00:00+09:00"},
        {"source": "테스트뉴스", "kind": "news", "title": "경쟁사 동향",
         "url": URL_B,
         "summary": "경쟁사 매출이 80억 달러를 기록했고 전년보다 10% "
                    "늘었다는 발표가 나왔다.",
         "published": "2026-12-22T05:00:00+09:00"},
    ]}


def _analysis(aid="a1", url=URL_A, body=None, bullets=None,
              takeaway=None, extra=""):
    return {
        "id": aid,
        "title": f"{aid} 제목",
        "bullets": bullets if bullets is not None else [
            "매출 100억 달러 발표가 나왔다는 소식이다.",
            "성장률 20%라는 수치가 함께 공개됐다.",
        ],
        "body": body if body is not None else [
            "회사는 이번 분기 매출이 100억 달러라고 발표했다. "
            "성장률은 전년보다 20% 높았다고 설명했다.",
            "다만 아직 검증되지 않은 부분이 있어 주의가 필요하다는 "
            "지적도 나온다. 시장에서는 이번 발표가 업계 구도에 "
            "영향을 줄 수 있다는 평가가 이어지고 있다.",
        ],
        "extra": extra,
        "takeaway": takeaway if takeaway is not None else (
            "이번 발표는 업계 경쟁 구도가 달라진 신호로 읽힌다. "
            "다음 분기 실적에서 같은 흐름이 이어지는지 보면 됩니다."),
        "tags": ["테스트"],
        "sources": [{"name": "테스트뉴스", "url": url}],
    }


def _issue(analyses, briefing=None, tips=None):
    return {
        "date": "2026-12-22",
        "briefing": briefing if briefing is not None else [
            {"id": a["id"], "headline": f"{a['id']} 헤드라인 발표",
             "summary": "매출 발표의 핵심 내용을 짧게 정리한 요약이다."}
            for a in analyses],
        "analysis": analyses,
        "tips": tips if tips is not None else [
            {"title": "공식 발표 확인", "body": "수치는 회사 발표문에서 "
             "다시 확인하면 됩니다.", "via": "테스트뉴스"},
            {"title": "다음 일정 보기", "body": "다음 분기 실적 발표 "
             "일정을 달력에 적어 두면 됩니다.", "via": "테스트뉴스"},
        ],
        "keynums": [],
    }


def _by_core(snap):
    return {url_core(it["url"]): it for it in snap["items"]}


BAD_SENT = "점유율은 7%까지 올랐다는 추정도 함께 나왔다."

# 1. 나쁜 수치 문장만 제거되고 근거 수치는 남는다
snap = _snap()
a = _analysis()
a["body"][1] = a["body"][1].replace(
    "시장에서는", BAD_SENT + " 시장에서는")
issue = _issue([a])
grounded_before, bad_before = _numbers_grounded(a, _by_core(snap))
ok("구제 전 NUMBERS 차단", not grounded_before and bad_before)
report = _salvage_gate_failures(issue, snap)
grounded_after, _ = _numbers_grounded(a, _by_core(snap))
ok("구제 후 수치 근거 통과", grounded_after)
ok("나쁜 문장 제거됨", "7%" not in " ".join(a["body"]))
ok("근거 수치 유지", "100억" in " ".join(a["body"])
   and "20%" in " ".join(a["body"]))
ok("제거 기록 남음", any(r.get("field") == "body" for r in report))

# 2. 멱등: 두 번 돌려도 같다
once = copy.deepcopy(issue)
_salvage_gate_failures(issue, snap)
ok("멱등", issue == once)

# 3. 깨끗한 호는 무변경
clean = _issue([_analysis()])
before = copy.deepcopy(clean)
rep = _salvage_gate_failures(clean, snap)
ok("깨끗한 호 무변경", clean == before and rep == [])

# 4. 첫 문장이 나쁘면 되돌린다
a = _analysis()
a["body"][0] = BAD_SENT + " " + a["body"][0]
issue = _issue([a])
before = copy.deepcopy(issue)
rep = _salvage_gate_failures(issue, snap)
ok("첫 문장 보호 롤백", issue == before
   and any(r.get("reason") == "first-sentence" for r in rep))

# 5. 제거 뒤 지시어로 시작하면 되돌린다
a = _analysis()
a["body"][1] = (BAD_SENT + " 이는 업계 전체의 흐름과도 맞닿아 있다는 "
                "평가가 나온다. 다만 아직 검증되지 않은 부분이 있다.")
issue = _issue([a])
before = copy.deepcopy(issue)
rep = _salvage_gate_failures(issue, snap)
ok("지시어 연쇄 롤백", issue == before
   and any(r.get("reason") == "orphan-follow" for r in rep))

# 6. 제거 상한(2문장) 초과면 되돌린다
a = _analysis()
a["body"][1] = (BAD_SENT + " 가입자는 5900만 명을 넘었다는 주장도 있다. "
                "평점은 5점을 받았다는 소개도 붙었다. 다만 아직 "
                "검증되지 않은 부분이 있어 주의가 필요하다.")
issue = _issue([a])
before = copy.deepcopy(issue)
rep = _salvage_gate_failures(issue, snap)
ok("상한 초과 롤백", issue == before
   and any(r.get("reason") in ("cap-count", "cap-ratio", "cap-distinct")
           for r in rep))

# 7. takeaway가 비거나 60자 규칙을 깨게 되면 되돌린다
a = _analysis(takeaway="점유율 7%라는 숫자가 업계 경쟁 구도가 달라진 "
                       "신호로 읽힌다는 평가가 이어지고 있다. "
                       "다음 실적을 보면 됩니다.")
issue = _issue([a])
before = copy.deepcopy(issue)
rep = _salvage_gate_failures(issue, snap)
ok("takeaway 비움 롤백", issue == before
   and any(r.get("reason") == "takeaway-empty" for r in rep))

# 8. 불릿 최소 개수(2개)를 깨면 되돌린다
a = _analysis(bullets=["점유율 7%까지 올랐다는 추정이다.",
                       "성장률 20%라는 수치가 함께 공개됐다."])
issue = _issue([a])
before = copy.deepcopy(issue)
rep = _salvage_gate_failures(issue, snap)
ok("불릿 최소 롤백", issue == before
   and any(r.get("reason") == "bullets-min" for r in rep))

# 9. 교차 인용 고정점: A의 근거 문장이 나쁜 수치와 함께 빠지면
#    그 수치를 인용한 B의 문장도 연쇄로 빠진다
a = _analysis("a1", URL_A)
a["body"][1] = ("피해 규모는 50만 명으로 집계됐고 점유율은 7%까지 "
                "올랐다는 설명이 나왔다. 다만 아직 검증되지 않은 "
                "부분이 있어 주의가 필요하다는 지적도 나온다. "
                "시장에서는 이번 발표가 업계 구도에 영향을 줄 수 "
                "있다는 평가가 이어지고 있다.")
b = _analysis("b1", URL_B,
              bullets=["매출 80억 달러 발표가 나왔다는 소식이다.",
                       "성장률 10%라는 수치가 함께 공개됐다."],
              body=[
                  "경쟁사는 이번 분기 매출이 80억 달러라고 발표했다. "
                  "성장률은 전년보다 10% 높았다고 설명했다.",
                  "앞서 집계된 피해 규모 50만 명과 비교하면 규모 "
                  "차이가 크다는 분석이 나온다. 다만 아직 검증되지 "
                  "않은 부분이 있어 주의가 필요하다는 지적도 나온다. "
                  "시장에서는 이번 발표가 업계 구도에 영향을 줄 수 "
                  "있다는 평가가 이어지고 있다.",
              ])
issue = _issue([a, b])
_salvage_gate_failures(issue, snap)
ok("고정점: A 나쁜 문장 제거", "7%" not in " ".join(a["body"]))
ok("고정점: B 연쇄 제거", "50만" not in " ".join(b["body"]))

# 10. DUP-001: 중복 summary를 깨끗한 문장으로 재충전한다
a = _analysis()
headline = "매출 100억 달러 발표와 성장률 공개 소식"
issue = _issue([a], briefing=[{"id": "a1", "headline": headline,
                               "summary": headline}])
_salvage_gate_failures(issue, snap)
ok("DUP-001 재충전", issue["briefing"][0]["summary"] != headline
   and issue["briefing"][0]["summary"])

# 11. DUP-001 충전 후보에 나쁜 수치가 있으면 그 문장은 쓰지 않는다
a = _analysis(bullets=["점유율 7%까지 올랐다는 추정이 함께 나왔다.",
                       "성장률 20%라는 수치가 공개됐다는 소식이다.",
                       "매출 규모가 업계 예상을 웃돌았다는 평가다."])
issue = _issue([a], briefing=[{"id": "a1", "headline": headline,
                               "summary": headline}])
_salvage_gate_failures(issue, snap)
ok("DUP-001 나쁜 수치 미유입",
   "7%" not in issue["briefing"][0]["summary"])

# 12. DUP-002: tip이 2개면 중복을 빼고, 1개면 그대로 둔다
dup_tip = {"title": "공식 발표문에서 수치를 다시 확인하면 됩니다",
           "body": "공식 발표문에서 수치를 다시 확인하면 됩니다",
           "via": "테스트뉴스"}
good_tip = {"title": "다음 일정 보기",
            "body": "다음 분기 실적 발표 일정을 달력에 적어 두면 됩니다.",
            "via": "테스트뉴스"}
issue = _issue([_analysis()], tips=[dup_tip, good_tip])
_salvage_gate_failures(issue, snap)
ok("DUP-002 중복 tip 제거", issue["tips"] == [good_tip])
issue = _issue([_analysis()], tips=[dict(dup_tip)])
_salvage_gate_failures(issue, snap)
ok("DUP-002 tip 1개는 유지", len(issue["tips"]) == 1)

# 13. headline 키 별칭(heading) 정규화
raw = {
    "briefing": [{"id": "a1", "headline": "매출 발표 소식",
                  "summary": "매출 발표의 핵심을 정리한 요약이다."}],
    "analysis": [{"id": "a1", "heading": "매출 발표와 성장률",
                  "bullets": ["매출 발표가 나왔다.", "성장률이 공개됐다."],
                  "body": ["회사는 매출이 늘었다고 발표했다. "
                           "성장률도 함께 공개됐다는 설명이다."],
                  "takeaway": "업계 구도가 달라진 신호로 읽힌다. "
                              "다음 실적을 보면 됩니다.",
                  "tags": [], "sources": []}],
    "tips": [], "keynums": [],
}
norm = normalize(raw, None)
ok("heading 별칭 제목 채택",
   "매출 발표와 성장률" in norm["analysis"][0]["title"])

# 14. 기존 제품군의 후속 세대를 뜻하는 표현만 제외하고 점수는 검증한다
ok("5점대 마스킹",
   not NUM_RE.search(normalize_num_text("기존 5점대 제품군의 뒤를 잇는다")))
ok("4.5점 유지",
   bool(NUM_RE.search(normalize_num_text("평점 4.5점을 받았다"))))


# 점수 구간은 제품 버전과 달리 출처의 수치와 대조한다.
for label, claim, source, expected in [
    ("만족도 무근거", "고객 만족도는 4점대다.", "조사를 마쳤다.", False),
    ("버전은 만족도 근거가 아님", "고객 만족도는 5점대다.", "Claude Opus 5.6 출시", False),
    ("구간으로 정확한 점수를 뒷받침하지 않음", "만족도는 4점이다.", "고객 만족도는 4점대다.", False),
    ("수량으로 점수 구간을 뒷받침하지 않음", "만족도는 4점대다.", "4개 제품을 비교했다.", False),
    ("원문 점수 구간 유지", "고객 만족도는 4점대다.", "조사 결과 만족도는 4점대였다.", True),
    ("평점별 제품군은 버전 아님", "평점 4점대 제품군이 인기를 끌었다.", "제품군 비교", False),
    ("기존 제품군이어도 평점은 검증", "기존 4점대 제품군은 평점이 낮았다.", "제품군 비교", False),
    ("평점 기준의 후속 제품군", "평점 기준 기존 4점대 제품군의 뒤를 잇는다.", "제품군 비교", False),
    ("기존 제품군 표현 유지", "기존 5점대 제품군의 뒤를 잇는다.", "Claude Opus 5.6 출시", True),
]:
    snap = _snap()
    snap["items"][0]["summary"] = source
    article = _analysis(body=[claim], bullets=[], takeaway="조사 결과다.")
    result, _ = _numbers_grounded(article, _by_core(snap))
    ok(label, result == expected)

print(f"P60 salvage: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
