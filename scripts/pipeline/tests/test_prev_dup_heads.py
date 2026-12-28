#!/usr/bin/env python3
"""전날 호 재탕 경고 경로 회귀 테스트.

2026-12-28호 두 실행이 validate.py의 NameError(heads 미정의)로 죽었다.
제목 중복 검증을 headline_collisions로 분리하면서 prev-dup 블록이 쓰던
heads 목록이 사라진 게 원인이다. prev가 있는 검증이 죽지 않고,
전날과 겹치는 헤드라인에 prev-dup 경고를 내는지 확인한다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validate

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


issue = {"briefing": [{"headline": "같은 제목"}],
         "analysis": [{"title": "다른 제목"}]}
prev = {"briefing": [{"headline": "같은 제목"}],
        "analysis": [{"title": "전날 제목"}]}
errors, warnings = validate.check_quality(issue, None, prev, None)
ok("prev-dup 경고", any(w.startswith("prev-dup") for w in warnings))

issue2 = {"briefing": [{"headline": "새 제목"}],
          "analysis": [{"title": "새 분석"}]}
errors2, warnings2 = validate.check_quality(issue2, None, prev, None)
ok("겹침 없으면 경고 없음",
   not any(w.startswith("prev-dup") for w in warnings2))

print(f"prev-dup heads: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
