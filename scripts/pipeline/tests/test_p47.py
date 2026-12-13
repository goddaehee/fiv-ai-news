#!/usr/bin/env python3
"""P47 회귀 테스트: 본문 수리가 600자를 실제로 넘기게 (발행 신뢰성 건 2).

배경 (2026-11-29 run 46211373751 실측): P38 수리가 돌았고 4/5를
'고쳤'지만, 채택 기준이 "더 길어짐"이라 3개가 561~592자에서 멈췄다.
문턱(600자)에 못 닿은 수리는 반쪽짜리다.

대응: ① 요청·프롬프트에 목표(700자)와 부족분을 명시하고, ② 1회전
뒤에도 미달이 남으면 현재 본문 기준으로 최대 2회전까지 반복한다.
③ 가드(신규 수치 금지·문단 80자·완결 문장)는 회전마다 그대로 적용
하고, 분석별 도달 여부는 report·로그·sidecar에 남긴다. 호출 자체가
실패하면 반복하지 않는다.

픽스처는 가짜 LLM 기준이다 — 실제 GLM의 가드 통과율은 다음 발행
실행에서 실측해야 한다.
"""

import copy
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import (_body_total, _repair_short_bodies,
                   _write_body_repair_sidecar)
from validate import collect_structured_errors, url_core

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


FIX = Path(__file__).resolve().parent / "fixtures"
ISSUE = json.loads((FIX / "2026-11-28-attempt3.issue.json").read_text(encoding="utf-8"))
SNAP = json.loads((FIX / "2026-11-28.collected.json").read_text(encoding="utf-8"))
BY_URL = {}
for _it in SNAP["items"]:
    if _it.get("url"):
        BY_URL.setdefault(url_core(str(_it["url"])), _it)


def _fresh():
    return copy.deepcopy(ISSUE)


# --- 본선: 1회전이 561~592 구간에 멈추고 2회전이 문턱을 넘는 경로 -------------
# 11/29 실측 패턴의 재현이다. 1회전 가짜 LLM은 시사점 첫 문장만 이어
# 붙여(채택은 되지만) 570~594자에 멈추고, 2회전이 시사점+브리핑 요약
# 문단을 덧붙여 전원 600을 넘긴다.
_brief = {b["id"]: b for b in ISSUE["briefing"]}
_calls = {"n": 0, "reqs": []}


def _two_stage_chat(user):
    _calls["n"] += 1
    req = json.loads(user)
    _calls["reqs"].append(req)
    additions = {}
    for r in req["analyses"]:
        a = next(x for x in ISSUE["analysis"] if x["id"] == r["id"])
        if _calls["n"] == 1:
            first = a["takeaway"].split(". ")[0].rstrip(".") + "."
            additions[r["id"]] = [first]
        else:
            additions[r["id"]] = [(a["takeaway"] + " "
                                   + _brief[a["id"]]["summary"]).strip()]
    return json.dumps({"additions": additions}, ensure_ascii=False)


_iss = _fresh()
_rep: list = []
_fixed = _repair_short_bodies(_iss, SNAP, _two_stage_chat, report_out=_rep)
ok("수리 호출은 정확히 2회", _calls["n"] == 2)
ok("채택 6건 (중복 없는 분석 수)", _fixed == 6)
ok("전 분석 도달(reached)", all(e["reached"] for e in _rep))
ok("1회전에서 문턱 아래(560~599)에 멈춘 사례가 있다",
   any(len(e["rounds"]) == 2 and 560 <= e["rounds"][0]["after"] <= 599
       for e in _rep))
ok("2회전에서 채택돼 문턱을 넘었다",
   any(len(e["rounds"]) == 2 and e["rounds"][1]["result"] == "adopted"
       and e["after"] >= 600 for e in _rep))
_errs = collect_structured_errors(_iss, BY_URL)
ok("수리 후 BODY-TOTAL 0건",
   not [e for e in _errs if e["code"] == "BODY-TOTAL"])

# --- 요청 페이로드: 목표·부족분이 명시된다 ------------------------------------
_r0 = _calls["reqs"][0]["analyses"][0]
_a0 = next(x for x in ISSUE["analysis"] if x["id"] == _r0["id"])
ok("요청에 target=700 명시", _r0.get("target") == 700)
ok("요청 deficit은 목표 기준 부족분",
   _r0.get("deficit") == 700 - _body_total(_a0))
ok("요청에 number_mentions가 실린다", "number_mentions" in _r0)

# --- 끝까지 안 늘면 정확히 2회전에서 멈춘다 ------------------------------------
def _para(seed: str, n: int = 150) -> str:
    base = (f"{seed} 배경과 맥락을 충분히 설명하는 긴 문장으로 채웁니다. "
            "비교 대상과 한계, 앞으로 확인할 지표를 구체적으로 적어 첫 문단의 "
            "판단을 뒷받침하고, 후속 보도에서 달라질 수 있는 조건까지 함께 밝혀 둡니다. ")
    while len(base) < n:
        base += "배경 설명과 비교, 해석으로 분량을 채웁니다. "
    return base.strip()[:n].rstrip() + "입니다."


_syn = {"analysis": [{
    "id": "a-stuck", "title": "a-stuck 이야기",
    "body": [_para("원본 첫 문단"), _para("원본 둘째 문단")],
    "bullets": ["원본 불릿입니다."], "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
    "sources": [{"url": "https://example.com/a"}]}]}
_syn_snap = {"items": [{"url": "https://example.com/a", "summary": "요약"}]}
_n_calls = {"n": 0}


def _echo_chat(user):
    _n_calls["n"] += 1
    req = json.loads(user)
    return json.dumps({"additions": {r["id"]: r["body"]
                                     for r in req["analyses"]}},
                      ensure_ascii=False)


_rep2: list = []
ok("안 늘어나는 수리는 채택 0건",
   _repair_short_bodies(copy.deepcopy(_syn), _syn_snap, _echo_chat,
                        report_out=_rep2) == 0)
ok("호출은 최대 2회", _n_calls["n"] == 2)
ok("미달 기록이 남는다",
   _rep2 and _rep2[0]["reached"] is False
   and [r["result"] for r in _rep2[0]["rounds"]]
   == ["duplicate-only", "duplicate-only"])

# --- 호출 실패면 반복하지 않는다 ----------------------------------------------
_b_calls = {"n": 0}


def _boom_chat(user):
    _b_calls["n"] += 1
    raise TimeoutError("llm timeout")


_rep3: list = []
ok("호출 실패 시 채택 0건·예외 없음",
   _repair_short_bodies(copy.deepcopy(_syn), _syn_snap, _boom_chat,
                        report_out=_rep3) == 0)
ok("호출 실패면 1회에서 중단", _b_calls["n"] == 1)
ok("call-failed로 기록된다",
   _rep3 and _rep3[0]["rounds"][0]["result"] == "call-failed")

# --- 2회전에서도 가드는 그대로다 (신규 수치 거부) -------------------------------
_h_calls = {"n": 0}


def _hallucinate_second(user):
    _h_calls["n"] += 1
    req = json.loads(user)
    if _h_calls["n"] == 1:
        return json.dumps({"additions": {r["id"]: r["body"]
                                         for r in req["analyses"]}},
                          ensure_ascii=False)
    return json.dumps({"additions": {r["id"]: [
        "이번 사건은 보안 점수 9.8점을 기록하며 업계의 주목을 받았습니다. "
        "수치가 보여주는 위험도는 기존 사례와 비교해도 높은 편에 속합니다. "
        "각 기관은 후속 공지를 통해 대응 방향을 밝히겠다고 전했습니다.",
        "이용자는 기관의 공식 안내를 확인하고, 출처가 불분명한 연락에는 "
        "응하지 않는 편이 안전합니다. 후속 보도가 이어지면 규모와 범위가 "
        "더 구체적으로 드러날 가능성이 있습니다. 관련 업계도 주시 중입니다.",
        "전문가들은 이번 사안이 단발성 사고에 그치지 않고 비슷한 구조를 "
        "가진 다른 기관으로도 번질 수 있다고 보고 있습니다. 기관이 공개한 "
        "자료만으로는 전체 규모를 가늠하기 어려워 후속 확인이 필요합니다.",
    ] for r in req["analyses"]}}, ensure_ascii=False)


_rep4: list = []
_syn_h = copy.deepcopy(_syn)
ok("2회전 환각 수치 문장만 빠지고 나머지는 채택",
   _repair_short_bodies(_syn_h, _syn_snap, _hallucinate_second,
                        report_out=_rep4) == 1)
ok("9.8점은 본문에 안 들어간다",
   "9.8점" not in " ".join(_syn_h["analysis"][0]["body"]))
ok("2회전 dropped에 new-number 기록",
   _rep4 and _rep4[0]["rounds"][1]["dropped"].get("new-number") == 1)

# --- sidecar: 도달 여부가 구조화돼 남는다 ---------------------------------------
with tempfile.TemporaryDirectory() as td:
    _write_body_repair_sidecar(Path(td), "2026-11-29", 3, _rep)
    _p = Path(td) / "2026-11-29.body-repair.attempt3.json"
    ok("sidecar 파일 생성", _p.exists())
    _saved = json.loads(_p.read_text(encoding="utf-8"))
    ok("sidecar 도달 집계", _saved["targets"] == 6 and _saved["reached"] == 6)
    ok("sidecar 분석별 회전 기록",
       all("rounds" in a for a in _saved["analyses"]))

# --- 배선 확인 -------------------------------------------------------------------
_src = (Path(__file__).resolve().parents[1] / "draft.py").read_text(encoding="utf-8")
ok("프롬프트에 target·deficit 지시", "deficit(부족분)" in _src)
ok("main이 report_out을 넘기고 sidecar를 쓴다",
   "report_out=_body_report" in _src
   and "_write_body_repair_sidecar(pipe" in _src)
ok("반복 상한은 max_rounds", "range(1, max_rounds + 1)" in _src)

print(f"P47 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
