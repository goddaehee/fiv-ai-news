#!/usr/bin/env python3
"""P61 회귀 테스트: "가능성이"가 "가능이"로 잘린 오타.

2026-12-25호에 "썼을 가능이 있다"류가 3곳 발행됐다. draft._text가
결정적으로 고치고, validate TYPO-001이 잔존을 잡는다. 발행본 전수에서
이 패턴은 결함 3건뿐이라 오탐 걱정이 없다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _text
from validate import _typo_findings

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


ok("가능이 있다 수리",
   _text("공격자가 AI 도구를 썼을 가능이 있다고 밝혔다")
   == "공격자가 AI 도구를 썼을 가능성이 있다고 밝혔다")
ok("가능이 있어 수리",
   _text("노출 범위가 늘어날 가능이 있어 최대치로 표현됐다")
   == "노출 범위가 늘어날 가능성이 있어 최대치로 표현됐다")
ok("가능성이 정상 유지",
   _text("가능성이 있다고 밝혔다") == "가능성이 있다고 밝혔다")
ok("가능하면 유지", _text("가능하면 확인한다") == "가능하면 확인한다")

issue = {"analysis": [{"id": "a1", "title": "제목", "bullets": [],
                       "body": ["유출됐을 가능이 있다고 전했습니다."],
                       "takeaway": "", "extra": "", "tags": []}]}
findings = _typo_findings(issue)
ok("TYPO 게이트 검출", any("가능이" in f["token"] for f in findings))

issue_ok = {"analysis": [{"id": "a1", "title": "제목", "bullets": [],
                          "body": ["유출됐을 가능성이 있다고 전했습니다."],
                          "takeaway": "", "extra": "", "tags": []}]}
ok("정상 문장 무검출", _typo_findings(issue_ok) == [])

print(f"P61 ganeungi: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
