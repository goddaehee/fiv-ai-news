#!/usr/bin/env python3
"""P45 회귀 테스트: 본문 수리(_repair_short_bodies) 거절 사유 로그.

배경 (실측, 2026-11-29호 run 46211373751): attempt 3에서 수리가 4/5만
고쳤는데, korea-post-breach 1건이 어느 가드에서 걸렸는지 "4/5 fixed"
집계만 남아 알 수 없었다. 거절 사유를 분석별로 로그에 남긴다.
사유: no-candidate | too-many-paras | not-longer | short-para |
incomplete-sentence | new-number.
"""

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _repair_short_bodies

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _para(seed: str, n: int = 150) -> str:
    """완결 문장(~150자) 문단 하나. 숫자를 넣지 않는다."""
    base = (f"{seed} 배경과 맥락을 충분히 설명하는 긴 문장으로 채웁니다. "
            "비교 대상과 한계, 앞으로 확인할 지표를 구체적으로 적어 첫 문단의 "
            "판단을 뒷받침하고, 후속 보도에서 달라질 수 있는 조건까지 함께 밝혀 둡니다. ")
    while len(base) < n:
        base += "배경 설명과 비교, 해석으로 분량을 채웁니다. "
    return base.strip()[:n].rstrip() + "입니다."


def _analysis(aid: str):
    return {
        "id": aid,
        "title": f"{aid} 이야기",
        "body": [_para("원본 첫 문단"), _para("원본 둘째 문단")],
        "bullets": ["원본 불릿입니다."],
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": "https://example.com/a"}],
    }


IDS = ["a-ok", "a-nonumber", "a-short", "a-missing", "a-frag",
       "a-incomplete", "a-many"]
issue = {"analysis": [_analysis(i) for i in IDS]}
snap = {"items": [{"url": "https://example.com/a", "summary": "요약"}]}

orig_len = {a["id"]: len(" ".join(a["body"])) for a in issue["analysis"]}

bodies = {
    # 채택: 3문단, 더 김, 완결, 숫자 없음.
    "a-ok": [_para("수리 첫 문단"), _para("수리 둘째 문단"), _para("수리 셋째 문단")],
    # 신규 수치: 원본에 없는 100명 포함.
    "a-nonumber": [_para("수리 첫 문단"), _para("수리 둘째 문단"),
                   _para("수리 셋째 문단") + " 100명이 영향을 받았습니다."],
    # 더 짧음: 원본보다 짧은 후보.
    "a-short": [_para("짧은 후보", 100)],
    # a-missing: 응답에 없음.
    # 조각 문단: 5자 문단 하나 (thicken 병합 범위 밖이라 남는다).
    "a-frag": [_para("수리 첫 문단"), _para("수리 둘째 문단"), "짧습니다."],
    # 미완결 문장: 종결 부호·다/요 없이 끝남.
    "a-incomplete": [_para("수리 첫 문단"),
                     _para("수리 둘째 문단") + " 후속 발표를 기다리는 중"],
    # 문단 7개.
    "a-many": [_para(f"문단 {i}", 100) for i in range(7)],
}


def _chat(user: str) -> str:
    return json.dumps({"bodies": bodies}, ensure_ascii=False)


buf = io.StringIO()
with redirect_stdout(buf):
    fixed = _repair_short_bodies(issue, snap, _chat)
log = buf.getvalue()

ok("P45: 1건만 채택", fixed == 1)
ok("P45: a-ok 채택됨",
   len(" ".join(next(a for a in issue["analysis"]
                     if a["id"] == "a-ok")["body"])) > orig_len["a-ok"])
ok("P45: a-nonumber 원본 유지",
   len(" ".join(next(a for a in issue["analysis"]
                     if a["id"] == "a-nonumber")["body"])) == orig_len["a-nonumber"])
for aid, reason in [
        ("a-nonumber", "new-number"),
        ("a-short", "not-longer"),
        ("a-missing", "no-candidate"),
        ("a-frag", "short-para"),
        ("a-incomplete", "incomplete-sentence"),
        ("a-many", "too-many-paras")]:
    ok(f"P45: {aid} → {reason}",
       f"body repair skip {aid}: {reason}" in log)
ok("P45: 집계 라인 유지", "body repair: 1/7 fixed" in log)

print(f"test_p45: PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
