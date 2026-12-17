#!/usr/bin/env python3
"""P56 회귀 테스트: 불릿 병합은 본문 수리 뒤 최후 수단으로.

배경 (2026-12-17 품질 루프 실측):
- 2026-12-17호 분석 5건 전부 본문 끝에 불릿 문장이 그대로 반복돼
  발행됐다 (직전 13개 호에서는 0건). 독자는 같은 문장을 요약 불릿과
  본문 끝에서 두 번 읽는다.
- 원인: attempt>=2 normalize의 불릿 병합(P27·결정적 수정 묶음 1단계)이
  LLM 본문 수리(_repair_short_bodies, 발동 문턱 620자)보다 먼저 돌아
  600자를 채웠다. 병합 후 620자 이상이면 수리 자체가 발동하지 않아
  (states-ai-lawsuit 633자·anthropic-17b 624자) 중복이 최종본에 남고,
  수리가 붙은 분석도 병합된 불릿이 본문에 그대로 남았다.
- 수정: normalize에서는 병합하지 않는다. 불릿 병합은 최종 attempt와
  최고 attempt 선택(_repair_existing_issue)에서 본문 수리를 먼저 돌린
  뒤, 그래도 600자 미만일 때만 최후 수단으로 적용한다. 발행 구제
  경로는 그대로 유지되고, 수리가 성공하면 중복이 생기지 않는다.
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import draft
from draft import _merge_bullets_last_resort, _repair_existing_issue, normalize

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


# 합계 549자 본문 + 완결 문장 불릿 2개 (병합하면 600자 도달)
_SHORT_BODY = ["가" * 190 + "입니다.", "나" * 190 + "입니다.",
               "다" * 160 + "입니다."]
_BULLETS = ["공모가는 주당 83달러로 책정됐습니다.",
            "첫 거래일 주가는 마감까지 17% 올랐습니다."]


def _issue() -> dict:
    return {
        "briefing": [{"id": "a-one", "headline": "상장 첫날",
                      "summary": "상장 첫날 주가가 올랐습니다."}],
        "analysis": [{
            "id": "a-one", "title": "상장 첫날", "bullets": list(_BULLETS),
            "body": list(_SHORT_BODY),
            "takeaway": "상장 첫날 흐름을 확인하면 됩니다. 다음 공시를 보면 됩니다.",
            "tags": ["상장"], "sources": [],
        }],
        "keynums": [],
    }


def _body_total(issue: dict) -> int:
    return sum(len(p) for p in issue["analysis"][0]["body"])


def _has_bullet_dup(issue: dict) -> bool:
    body = " ".join(issue["analysis"][0]["body"])
    return any(b in body for b in _BULLETS)


# --- 1. normalize는 attempt와 무관하게 병합하지 않는다 ---------------------
for attempt in (1, 2, 3):
    n = normalize(_issue(), None, attempt=attempt,
                  final_attempt=attempt >= 3)
    ok(f"normalize attempt={attempt}: 불릿 병합 없음 (본문 {_body_total(n)}자)",
       _body_total(n) < 600 and not _has_bullet_dup(n))

# --- 2. 최후 수단 병합은 600자 미만일 때만 구제한다 -----------------------
issue = _issue()
changed = _merge_bullets_last_resort(issue)
ok("최후 수단: 600자 미만이면 병합으로 구제",
   changed == 1 and _body_total(issue) >= 600)

issue = _issue()
issue["analysis"][0]["body"] = ["가" * 640 + "입니다."]
changed = _merge_bullets_last_resort(issue)
ok("최후 수단: 이미 600자 이상이면 건드리지 않음",
   changed == 0 and not _has_bullet_dup(issue))

# --- 3. 선택 단계: 본문 수리가 성공하면 중복이 생기지 않는다 --------------
_orig_repair = draft._repair_short_bodies


def _repair_succeeds(issue, snap, chat_fn, report_out=None, max_rounds=2):
    # LLM 수리가 덧붙이기 문장으로 700자까지 채운 상황을 흉내 낸다.
    issue["analysis"][0]["body"].append("라" * 160 + "입니다.")
    return 1


def _repair_fails(issue, snap, chat_fn, report_out=None, max_rounds=2):
    return 0


try:
    draft._repair_short_bodies = _repair_succeeds
    issue = _issue()
    _repair_existing_issue(issue, {}, chat_fn=lambda user: "{}")
    ok("선택 단계: 수리 성공 시 불릿 중복 없음",
       _body_total(issue) >= 600 and not _has_bullet_dup(issue))

    draft._repair_short_bodies = _repair_fails
    issue = _issue()
    _repair_existing_issue(issue, {}, chat_fn=lambda user: "{}")
    ok("선택 단계: 수리 실패 시 병합으로 구제 (발행 경로 유지)",
       _body_total(issue) >= 600 and _has_bullet_dup(issue))

    issue = _issue()
    _repair_existing_issue(issue, {}, chat_fn=None)
    ok("선택 단계: LLM 없을 때도 병합으로 구제",
       _body_total(issue) >= 600 and _has_bullet_dup(issue))
finally:
    draft._repair_short_bodies = _orig_repair

print(f"test_p56: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
