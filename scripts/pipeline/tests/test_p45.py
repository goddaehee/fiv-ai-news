#!/usr/bin/env python3
"""P45 회귀 테스트: 본문 수리 거절 사유 로그 (2단계 덧붙이기 개편 반영).

덧붙이기 수리는 후보 전체를 버리지 않는다. 조각·중복·허용 밖 수치
문장만 빼고 나머지는 살리므로, 거절 사유는 전부 버려졌을 때만
대표 사유로 남고, 일부만 버려진 경우는 rounds의 dropped에 남는다.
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


def _analysis(aid: str):
    return {
        "id": aid,
        "title": f"{aid} 이야기",
        "body": [
            "첫 문단은 사건의 경위를 시간 순서대로 정리합니다. 기관은 "
            "공지를 통해 확인된 범위만 밝혔고, 나머지는 조사 중이라고 "
            "설명했습니다. 이용자 안내도 같은 공지에 함께 실렸습니다.",
            "둘째 문단은 업계 반응을 다룹니다. 비슷한 구조를 가진 다른 "
            "기관들도 자체 점검에 나섰고, 전문가들은 후속 발표를 지켜봐야 "
            "한다고 말합니다. 규모는 아직 확정되지 않았습니다.",
        ],
        "bullets": ["원본 불릿입니다."],
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": "https://example.com/a"}],
    }


IDS = ["a-ok", "a-partial", "a-nonumber", "a-missing", "a-frag", "a-dup"]
issue = {"analysis": [_analysis(i) for i in IDS]}
snap = {"items": [{"url": "https://example.com/a", "summary": "요약"}]}
orig = {a["id"]: list(a["body"]) for a in issue["analysis"]}

additions = {
    # 채택: 완결 문장 2개, 숫자 없음.
    "a-ok": [
        "배경에는 오래된 시스템 교체가 늦어진 사정이 있습니다. 담당 "
        "부서는 교체 일정을 앞당기겠다고 밝혔습니다.",
        "비교 사례를 보면 공지 속도가 신뢰 회복의 갈림길이었습니다. "
        "이번에도 후속 공지의 구체성이 관건으로 꼽힙니다.",
    ],
    # 부분 salvage: 허용 밖 수치 문장만 빠지고 나머지는 산다.
    "a-partial": [
        "후속 조치로는 비밀번호 재설정 안내가 먼저 나갔습니다. "
        "100만 명이 영향을 받았습니다. 기관은 개별 통지도 병행합니다.",
    ],
    # 전부 허용 밖 수치: new-number로 거절.
    "a-nonumber": ["100만 명이 영향을 받았습니다. 200만 건이 확인됐습니다."],
    # a-missing: 응답에 없음.
    # 전부 조각 문장: incomplete-sentence로 거절.
    "a-frag": ["후속 조치와 업계 전반의 파장은 당분간 이어질 전망"],
    # 기존 본문 문장 반복: duplicate-only로 거절.
    "a-dup": ["첫 문단은 사건의 경위를 시간 순서대로 정리합니다."],
}


def _chat(user: str) -> str:
    return json.dumps({"additions": additions}, ensure_ascii=False)


buf = io.StringIO()
rep: list = []
with redirect_stdout(buf):
    fixed = _repair_short_bodies(issue, snap, _chat, report_out=rep,
                                 max_rounds=1)
log = buf.getvalue()
by_id = {a["id"]: a for a in issue["analysis"]}
rep_by_id = {e["id"]: e for e in rep}

ok("P45: 채택 2건 (a-ok, a-partial)", fixed == 2)
ok("P45: a-ok 본문이 길어짐",
   len(" ".join(by_id["a-ok"]["body"])) > len(" ".join(orig["a-ok"])))
ok("P45: a-partial은 수치 문장만 빠지고 채택",
   "100만 명" not in " ".join(by_id["a-partial"]["body"])
   and "비밀번호 재설정" in " ".join(by_id["a-partial"]["body"]))
ok("P45: a-partial dropped에 new-number 기록",
   rep_by_id["a-partial"]["rounds"][0]["dropped"].get("new-number") == 1)
for aid in ["a-nonumber", "a-missing", "a-frag", "a-dup"]:
    ok(f"P45: {aid} 원본 유지", by_id[aid]["body"] == orig[aid])
for aid, reason in [
        ("a-nonumber", "new-number"),
        ("a-missing", "no-candidate"),
        ("a-frag", "incomplete-sentence"),
        ("a-dup", "duplicate-only")]:
    ok(f"P45: {aid} → {reason}",
       f"body repair skip {aid}: {reason}" in log)
ok("P45: 집계 라인 유지", "body repair: 2/6 fixed" in log)

print(f"test_p45: PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
