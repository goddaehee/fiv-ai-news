#!/usr/bin/env python3
"""결정적 수정 묶음 1단계 회귀 테스트.

배경: 패널 3석이 BODY-TOTAL 반복 실패를 진단했고, 작고 확실한 결정적
수정 다섯 가지를 한 묶음으로 넣는다. 게이트 기준(600자)은 바꾸지 않는다.

1. KEYNUMS-LINK 구멍: _repair_keynums가 의미 규칙만 보고 남은 항목이
   3개 이상이면 그대로 돌려줘, 본문에 없는 수치가 validate에서 hard로
   터졌다. 남은 항목도 validate와 같은 canon 판정으로 대조해 끊긴
   항목을 버리고 본문 수치로 다시 채운다.
2. BODY-TOTAL 피드백: 현재 길이·목표 680자까지 부족분·문장 수 단위
   처방·문단별 길이를 싣는다.
3. 프롬프트: 불릿 45~70자 완전한 문장, 본문 750자 목표·650자 미만
   미달, 예시 본문 750~800자.
4. 불릿 병합(merge_bullets=True)은 80자 미만 불릿을 새 문단이
   아니라 마지막 문단 끝에 붙여 BODY-LENGTH hard를 만들지 않는다.
   (P56: 병합 시점은 normalize가 아니라 본문 수리 뒤 최후 수단으로
   옮겨졌다 — test_p56 참조.)
5. 브리핑 요약 결정적 폴백: LLM 수리 뒤에도 비어 있으면 해당
   analysis의 bullets·본문 문장으로 채우고, headline 복제(DUP-001)는
   거른다.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import (
    PROMPT,
    _fill_missing_summaries,
    _repair_keynums,
    normalize,
    render_feedback,
    thicken_body,
)
from validate import collect_structured_errors, keynums_link_findings

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _analysis(aid, title, body, bullets=None):
    return {
        "id": aid,
        "title": title,
        "bullets": bullets or [],
        "body": body,
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": "https://example.org/a", "handle": "example.org",
                     "kind": "news"}],
    }


# --- 1. KEYNUMS-LINK 구멍 ---------------------------------------------------
_BODY = [
    "이용자는 30,000명으로 늘었고 매출은 800억 달러를 넘었습니다. "
    "회사는 다음 분기에도 같은 속도를 유지하겠다고 밝혔습니다.",
    "응답 속도는 2배 빨라졌고 가격은 30% 내렸습니다. "
    "다만 외부 독립 측정은 아직 공개되지 않았습니다.",
]
_ANALYSES = [_analysis("a-one", "이용자 증가와 매출 확대", _BODY)]

# 표면 쌍: 본문 30,000명 ↔ 키넘 3만, 본문 800억 달러 ↔ 키넘 $80B.
# 환산 표기는 연결로 인정돼 그대로 남아야 한다.
_kept = _repair_keynums(
    [{"val": "3만", "lab": "이용자 수", "sub": "회사 발표"},
     {"val": "$80B", "lab": "매출 규모", "sub": "회사 발표"},
     {"val": "2배", "lab": "응답 속도", "sub": "회사 발표"}],
    _ANALYSES)
ok("키넘 표면 쌍: 3만↔30,000명 연결 인정", any(k["val"] == "3만" for k in _kept))
ok("키넘 표면 쌍: $80B↔800억 연결 인정", any(k["val"] == "$80B" for k in _kept))
ok("키넘 표면 쌍: 연결된 3개는 그대로 유지", len(_kept) == 3)

# 역방향 표면 쌍: 본문 3만·800억 ↔ 키넘 30,000명·$80B.
_ANALYSES2 = [_analysis("a-two", "이용자 증가와 매출 확대", [
    "이용자는 3만 명으로 늘었고 매출은 800억을 넘었습니다. "
    "회사는 다음 분기에도 같은 속도를 유지하겠다고 밝혔습니다.",
    "응답 속도는 2배 빨라졌습니다. 다만 외부 독립 측정은 아직 없습니다.",
])]
_kept2 = _repair_keynums(
    [{"val": "30,000명", "lab": "이용자 수", "sub": "회사 발표"},
     {"val": "$80B", "lab": "매출 규모", "sub": "회사 발표"},
     {"val": "2배", "lab": "응답 속도", "sub": "회사 발표"}],
    _ANALYSES2)
ok("키넘 표면 쌍 역방향: 30,000명↔3만 연결 인정",
   any(k["val"] == "30,000명" for k in _kept2) and len(_kept2) == 3)

# 끊긴 항목: 3개 이상이어도 버리고 본문 수치로 다시 채운다.
_fixed = _repair_keynums(
    [{"val": "77%", "lab": "없는 수치", "sub": "회사 발표"},
     {"val": "13개", "lab": "없는 개수", "sub": "회사 발표"},
     {"val": "2배", "lab": "응답 속도", "sub": "회사 발표"}],
    _ANALYSES)
ok("키넘 끊김: 본문에 없는 항목 제거",
   all(k["val"] not in ("77%", "13개") for k in _fixed))
ok("키넘 끊김: 기본 충원은 분석당 하나 (발행처 표기 보호)",
   len(_fixed) == 2)
_fixed3 = _repair_keynums(
    [{"val": "77%", "lab": "없는 수치", "sub": "회사 발표"},
     {"val": "13개", "lab": "없는 개수", "sub": "회사 발표"},
     {"val": "2배", "lab": "응답 속도", "sub": "회사 발표"}],
    _ANALYSES, max_per_analysis=3)
ok("키넘 끊김: 수리 경로는 같은 분석 수치로 3개까지 충원",
   len(_fixed3) >= 3)
ok("키넘 끊김: 수리 뒤 KEYNUMS-LINK 없음",
   keynums_link_findings({"keynums": _fixed3, "analysis": _ANALYSES}) == [])

# --- 2. BODY-TOTAL 피드백 ---------------------------------------------------
_issue_bt = {
    "briefing": [{"id": "a-one", "headline": "제목", "summary": "요약 문장입니다."}],
    "analysis": [_analysis("a-one", "제목", ["가" * 200 + "입니다.",
                                             "나" * 180 + "입니다.",
                                             "다" * 130 + "입니다."])],
    "keynums": [],
}
_errs = [e for e in collect_structured_errors(_issue_bt, None)
         if e.get("code") == "BODY-TOTAL"]
ok("BODY-TOTAL sidecar: 문단별 길이 포함",
   bool(_errs) and _errs[0].get("paragraph_lengths") == [204, 184, 134])
with tempfile.TemporaryDirectory() as _td:
    _side = Path(_td) / "x.attempt1.json"
    _side.write_text(json.dumps({"errors": _errs}, ensure_ascii=False),
                     encoding="utf-8")
    _fb = render_feedback(_side)
ok("BODY-TOTAL 피드백: 현재 길이·부족분·목표 명시",
   "524자" in _fb and "목표 680자까지 156자" in _fb)
ok("BODY-TOTAL 피드백: 문장 수 단위 처방",
   "완전한 문장 2개(약 170자)를 둘째·셋째 문단에 나눠" in _fb)
ok("BODY-TOTAL 피드백: 문단별 길이 표시", "204/184/134자" in _fb)
ok("BODY-TOTAL 피드백: 리터럴 \\n 없음", "\\n" not in _fb)

# --- 3. 프롬프트 -------------------------------------------------------------
ok("프롬프트: 불릿 45~70자 완전한 문장 규칙",
   "bullets 3(각각 완전한 문장 45~70자, 본문 문장과 겹치지 않게)" in PROMPT)
ok("프롬프트: 본문 750자 목표·650자 미만 미달",
   "본문 합계 750자 목표·650자 미만이면 미달" in PROMPT)
_m = re.search(r'body: "(.*?)"\ntakeaway:', PROMPT, re.S)
_paras = _m.group(1).replace("\\n\\n", "\n\n").split("\n\n")
_ex_len = len(" ".join(_paras))
ok("프롬프트: 예시 본문 750~800자", 750 <= _ex_len <= 800)
ok("프롬프트: 예시 수치 유지 (2배·30%)",
   "2배" in _m.group(1) and "30%" in _m.group(1))

# --- 4. 불릿 병합 조기 허용 + BODY-LENGTH 가드 --------------------------------
_SHORT_BODY = ["가" * 190 + "입니다.", "나" * 190 + "입니다.",
               "다" * 160 + "입니다."]  # 합계 549자
_BULLETS = ["공모가는 주당 83달러로 책정됐습니다.",
            "첫 거래일 주가는 마감까지 17% 올랐습니다."]
_m1 = thicken_body(list(_SHORT_BODY), list(_BULLETS))
ok("불릿 병합: 1차 attempt(기본값)는 병합하지 않음",
   sum(len(p) for p in _m1) == sum(len(p) for p in _SHORT_BODY))
_m2 = thicken_body(list(_SHORT_BODY), list(_BULLETS), merge_bullets=True)
ok("불릿 병합: merge_bullets=True면 병합해 600자 도달",
   sum(len(p) for p in _m2) >= 600)
ok("불릿 병합: 짧은 불릿은 새 문단이 아니라 마지막 문단 끝",
   len(_m2) == 3 and _m2[-1].endswith(_BULLETS[1]))
ok("불릿 병합: 80자 미만 문단을 만들지 않음 (BODY-LENGTH 가드)",
   all(len(p) >= 80 for p in _m2))

_LONG_BULLET = ("회사는 이번 공개를 개발자 대상 행사에서 발표했으며 적용 대상은 "
                "API 이용자 전체라고 밝혔고 문서도 같은 날 함께 열렸으며 기존 이용자 안내도 같이 공개됐습니다.")
ok("불릿 병합 픽스처: 긴 불릿은 80자 이상", len(_LONG_BULLET) >= 80)
_m3 = thicken_body(list(_SHORT_BODY), [_LONG_BULLET], merge_bullets=True)
ok("불릿 병합: 80자 이상 불릿은 새 문단으로",
   len(_m3) == 4 and _m3[-1] == _LONG_BULLET)

_FRAG_BODY = ["가" * 190 + "입니다.", "조각 문단 전망"]
_m4 = thicken_body(list(_FRAG_BODY), [_BULLETS[0]], merge_bullets=True)
ok("불릿 병합: 마지막 문단이 조각이면 짧은 불릿을 붙이지 않음",
   _m4 == _FRAG_BODY)

# normalize 경유: P56부터 attempt와 무관하게 병합하지 않는다.
_ISSUE = {
    "briefing": [{"id": "a-one", "headline": "상장 첫날",
                  "summary": "상장 첫날 주가가 올랐습니다."}],
    "analysis": [_analysis("a-one", "상장 첫날", list(_SHORT_BODY),
                           bullets=list(_BULLETS))],
}
_n1 = normalize(json.loads(json.dumps(_ISSUE)), None, attempt=1)
_n2 = normalize(json.loads(json.dumps(_ISSUE)), None, attempt=2)
ok("불릿 병합: normalize attempt=1은 병합 없음",
   sum(len(p) for p in _n1["analysis"][0]["body"]) < 600)
ok("불릿 병합: normalize attempt=2도 병합 없음 (P56)",
   sum(len(p) for p in _n2["analysis"][0]["body"]) < 600)

# --- 5. 브리핑 요약 결정적 폴백 ------------------------------------------------
_BRIEF = [{"id": "a-one", "headline": "앤스로픽 상장 첫날 주가 상승",
           "summary": ""},
          {"id": "b-two", "headline": "단신 제목", "summary": ""}]
_ANAL = [_analysis(
    "a-one", "앤스로픽 상장 첫날 주가 상승",
    ["공모가는 주당 83달러로 책정됐고 첫 거래일 마감까지 주가가 올랐습니다. "
     "상장 계획 공개는 약 한 달 앞선 발표를 따른 것입니다."],
    bullets=["앤스로픽 상장 첫날 주가 상승",
             "첫 거래일 주가는 공모가보다 높은 가격에 마감했습니다."])]
_filled = _fill_missing_summaries(_BRIEF, _ANAL)
ok("요약 폴백: analysis 있는 항목은 채움", _filled == 1)
ok("요약 폴백: headline 복제 불릿은 건너뜀",
   _BRIEF[0]["summary"] == "첫 거래일 주가는 공모가보다 높은 가격에 마감했습니다.")
ok("요약 폴백: analysis 없는 단신은 비워 둠", _BRIEF[1]["summary"] == "")

# normalize fail-soft 경로에서도 폴백이 닿는다.
_ISSUE2 = {
    "briefing": [{"id": "a-one", "headline": "앤스로픽 상장 첫날 주가 상승",
                  "summary": ""}],
    "analysis": [dict(_ANAL[0])],
}
_n3 = normalize(_ISSUE2, None, allow_missing_summary=True)
ok("요약 폴백: normalize allow_missing 경로에서 채움",
   _n3["briefing"][0]["summary"]
   == "첫 거래일 주가는 공모가보다 높은 가격에 마감했습니다.")

print(f"det_bundle1 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
