#!/usr/bin/env python3
"""P64: 브리핑 단신 summary에 다른 분석 요약이 붙지 않는지 검증.

실측 (2026-12-30호): briefing 6번째 google-gemini-crypto-ban은
analysis 없는 단신인데, summary가 뒤 분석 ny-ag-bank-settlement의
첫 불릿("합의의 쟁점은 데이터 보안 조치의 실패였습니다.")으로
채워졌다. _fill_missing_summaries의 위치 폴백(analysis[i])이 단신이
맨 뒤가 아닐 때 다른 이야기의 analysis를 집은 것이다.

수정: 위치 폴백은 briefing id가 비어 있을 때만 쓴다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _fill_missing_summaries

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _analysis(aid, bullets):
    return {"id": aid, "title": aid, "bullets": bullets, "body": []}


# 12-30호 구조 재현: 단신이 중간(인덱스 1), 뒤 분석이 같은 인덱스에 있다.
_BRIEF = [
    {"id": "a-one", "headline": "첫 이야기", "summary": "이미 있는 요약입니다."},
    {"id": "b-short", "headline": "단신 이야기", "summary": ""},
    {"id": "c-three", "headline": "셋째 이야기", "summary": ""},
]
_ANAL = [
    _analysis("a-one", ["첫 이야기의 핵심 내용을 담은 불릿 문장입니다."]),
    _analysis("c-three", ["셋째 이야기의 핵심 내용을 담은 불릿 문장입니다."]),
]
_filled = _fill_missing_summaries(_BRIEF, _ANAL)
ok("중간 단신은 채우지 않음", _BRIEF[1]["summary"] == "")
ok("id 맞는 분석은 채움",
   _BRIEF[2]["summary"] == "셋째 이야기의 핵심 내용을 담은 불릿 문장입니다.")
ok("채운 개수 1", _filled == 1)

# id가 비어 있으면 위치 폴백 유지.
_BRIEF2 = [{"id": "", "headline": "제목만 있는 항목", "summary": ""}]
_ANAL2 = [_analysis("a-one", ["위치 폴백으로 채워 넣을 만큼 긴 불릿 문장입니다."])]
_filled2 = _fill_missing_summaries(_BRIEF2, _ANAL2)
ok("id 없으면 위치 폴백으로 채움",
   _BRIEF2[0]["summary"] == "위치 폴백으로 채워 넣을 만큼 긴 불릿 문장입니다.")
ok("위치 폴백 채운 개수 1", _filled2 == 1)

print(f"p64 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
