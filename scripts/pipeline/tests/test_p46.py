#!/usr/bin/env python3
"""P46 회귀 테스트: 최고 attempt 유지 — 재작성 회귀 차단 (발행 신뢰성 건 1).

배경 (2026-11-29 run 46211373751 실측): attempt 2가 hard 2건
(NUMBERS-UNGROUNDED '11만' + keynums 스키마 1건)으로 아슬아슬하게
실패했는데, attempt 3의 새 초안이 분석 7→5개로 줄며 QUOTA-001·
DUP-001까지 딸려와 hard 4건으로 더 나빠졌다. 기존 구조는 마지막
attempt만 남아 앞선 attempt가 더 좋아도 버려졌다.

대응: attempt마다 hard 에러 프로파일(sidecar 기준)을 기록하고, 전부
실패하면 가장 좋은 attempt의 스냅샷을 되살려 수리 3종(P44·P40·P38,
draft.py --repair-from)을 태운 뒤 validate로 다시 판정한다. 선택은
시작점만 고른다 — 게이트는 그대로다.

비교 기준: hard 총건수 → 스키마 hard 건수 → hard 게이트 종류 수 →
최신 attempt. 최고가 마지막 attempt면 되살리지 않는다.
"""

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run
import draft
from unittest.mock import patch
from draft import _repair_existing_issue

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


DATE = "2026-11-29"


def _write_sidecar(pipe: Path, att: int, errors: list):
    (pipe / f"{DATE}.validate-errors.attempt{att}.json").write_text(
        json.dumps({"errors": errors}, ensure_ascii=False), encoding="utf-8")


def _write_snapshot(pipe: Path, att: int):
    (pipe / f"{DATE}.issue.attempt{att}.json").write_text(
        json.dumps({"analysis": [], "briefing": []}), encoding="utf-8")


def _err(code, n=1, severity="hard"):
    return [{"code": code, "severity": severity} for _ in range(n)]


def _entry(att, draft_rc=0, validate_rc=1):
    return {"attempt": att, "draft_rc": draft_rc,
            "issue_created": True, "validate_rc": validate_rc}


# --- 11/29 패턴 픽스처: att2(hard 2)가 att3(hard 4)보다 좋다 -----------------
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    _write_snapshot(pipe, 1)
    _write_snapshot(pipe, 2)
    _write_snapshot(pipe, 3)
    _write_sidecar(pipe, 1, _err("BODY-TOTAL", 7))
    _write_sidecar(pipe, 2, _err("NUMBERS-UNGROUNDED") + _err("SCHEMA-KEYNUMS"))
    _write_sidecar(pipe, 3, _err("QUOTA-001") + _err("DUP-001")
                   + _err("BODY-TOTAL") + _err("NUMBERS-UNGROUNDED"))
    log = [_entry(1), _entry(2), _entry(3)]
    profiles = run.collect_attempt_profiles(pipe, DATE, log)
    by_att = {p["attempt"]: p for p in profiles}
    ok("att1 hard_total 7", by_att[1]["hard_total"] == 7)
    ok("att2 hard_total 2 (수치 1 + 스키마 1)",
       by_att[2]["hard_total"] == 2 and by_att[2]["schema_hard"] == 1)
    ok("att3 hard_total 4", by_att[3]["hard_total"] == 4)
    ok("att3 hard_by_gate 분해",
       by_att[3]["hard_by_gate"] == {"QUOTA-001": 1, "DUP-001": 1,
                                     "BODY-TOTAL": 1, "NUMBERS-UNGROUNDED": 1})
    ok("11/29 패턴: 최고는 attempt 2",
       run.pick_best_attempt(profiles, 3) == 2)
    ok("프로파일 파일 기록됨",
       (pipe / f"{DATE}.attempt-profiles.json").exists())

# --- warn은 hard로 세지 않고, severity 없는 항목은 hard로 센다 (P39 규칙) -----
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    _write_snapshot(pipe, 1)
    _write_sidecar(pipe, 1, _err("SRC-TOPIC", 3, "warn")
                   + [{"code": "BODY-TOTAL"}])  # severity 없음 → hard
    prof = run.attempt_profile(pipe, DATE, _entry(1))
    ok("warn 제외, 무표기 hard 계산", prof["hard_total"] == 1
       and prof["warn_total"] == 3)

# --- 동률이면 최신 attempt, draft 실패 attempt는 후보에서 제외 -----------------
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    _write_snapshot(pipe, 1)
    _write_snapshot(pipe, 2)
    _write_sidecar(pipe, 1, _err("BODY-TOTAL", 2))
    _write_sidecar(pipe, 2, _err("BODY-TOTAL", 2))
    # attempt 3은 draft 자체가 스키마 에러(rc=4)로 죽음 — sidecar·스냅샷 없음
    log = [_entry(1), _entry(2),
           {"attempt": 3, "draft_rc": 4, "issue_created": False,
            "validate_rc": None}]
    profiles = run.collect_attempt_profiles(pipe, DATE, log)
    by_att = {p["attempt"]: p for p in profiles}
    ok("draft 실패 attempt는 hard_total None", by_att[3]["hard_total"] is None)
    ok("동률이면 최신 attempt 2", run.pick_best_attempt(profiles, 3) == 2)

# --- 최고가 마지막 attempt면 되살리지 않는다 ----------------------------------
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    _write_snapshot(pipe, 1)
    _write_snapshot(pipe, 2)
    _write_sidecar(pipe, 1, _err("BODY-TOTAL", 5))
    _write_sidecar(pipe, 2, _err("BODY-TOTAL", 1))
    profiles = run.collect_attempt_profiles(pipe, DATE, [_entry(1), _entry(2)])
    ok("최고=마지막이면 선택 없음", run.pick_best_attempt(profiles, 2) is None)
    ok("후보가 전혀 없으면 선택 없음", run.pick_best_attempt([], 3) is None)

# --- draft_with_retry가 attempt마다 스냅샷을 남긴다 ---------------------------
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    issue = pipe / "issue.json"

    def fake_sh(cmd):
        att = cmd[cmd.index("--attempt") + 1]
        issue.write_text(f"draft-{att}", encoding="utf-8")
        return 0

    log = []
    rc = run.draft_with_retry(
        ["draft.py"], issue, lambda sidecar=None, attempt=None: 1,
        max_attempts=3, sh_fn=fake_sh, sleep_fn=lambda s: None,
        pipe_dir=pipe, date=DATE, attempt_log=log)
    ok("전부 실패 시 rc != 0", rc != 0)
    ok("attempt별 스냅샷 3개",
       all((pipe / f"{DATE}.issue.attempt{n}.json").exists()
           for n in (1, 2, 3)))
    ok("스냅샷은 attempt별 본문 그대로",
       (pipe / f"{DATE}.issue.attempt2.json").read_text(encoding="utf-8")
       == "draft-2")

# --- _repair_existing_issue: 수리 3종이 기존 초안에 그대로 적용된다 ------------
FIX = Path(__file__).resolve().parent / "fixtures"
ISSUE = json.loads((FIX / "2026-11-28-attempt3.issue.json").read_text(encoding="utf-8"))
SNAP = json.loads((FIX / "2026-11-28.collected.json").read_text(encoding="utf-8"))


def _fake_chat(issue):
    brief = {b["id"]: b for b in issue["briefing"]}

    def fake(user):
        req = json.loads(user)
        bodies = {}
        for r in req["analyses"]:
            a = next(x for x in issue["analysis"] if x["id"] == r["id"])
            paras = []
            for p in a["body"]:
                if len(p) < 80 and paras:
                    paras[-1] += " " + p
                else:
                    paras.append(p)
            paras.append((a["takeaway"] + " " + brief[a["id"]]["summary"]).strip())
            bodies[r["id"]] = paras
        return json.dumps({"bodies": bodies}, ensure_ascii=False)

    return fake


_iss = copy.deepcopy(ISSUE)
# keynums에 의미 위반 항목(숫자 없는 값)을 심어 P44 수리 대상을 만든다
_iss["keynums"] = [{"val": "Cloud One", "lab": "클라우드 원", "sub": "example.com"}] \
    + list(_iss.get("keynums") or [])[:1]
_applied = _repair_existing_issue(_iss, SNAP, _fake_chat(_iss))
_a3 = next(a for a in _iss["analysis"] if a["id"] == "boston-scientific-breach")
ok("P40 부착이 선택 수리에서도 동작", _a3.get("sources"))
ok("P38 본문 수리가 선택 수리에서도 동작", _applied["body_fixed"] >= 1)
ok("P44: 의미 위반 keynums 제거됨",
   all(k.get("val") != "Cloud One" for k in _iss["keynums"]))
ok("P44: keynums 3개까지 충원됨", len(_iss["keynums"]) >= 3)

# chat_fn이 없으면(LLM 없음) 결정적 수리만 적용되고 본문 수리는 건너뛴다
_iss2 = copy.deepcopy(ISSUE)
_applied2 = _repair_existing_issue(_iss2, SNAP, None)
ok("LLM 없으면 본문 수리 0건, 부착은 동작",
   _applied2["body_fixed"] == 0 and _applied2["must_cover_attached"])

# --- 배선 확인 -----------------------------------------------------------------
_run_src = (Path(__file__).resolve().parents[1] / "run.py").read_text(encoding="utf-8")
_draft_src = (Path(__file__).resolve().parents[1] / "draft.py").read_text(encoding="utf-8")
ok("run.py가 --repair-from으로 선택 수리를 호출",
   '"--repair-from", str(snap_path)' in _run_src)
ok("draft.py에 --repair-from 인자", '"--repair-from", type=Path' in _draft_src)
ok("선택은 llm 실행에서만", "if rc != 0 and args.llm:" in _run_src)

# --- 선택 수리의 요약 전용 콜백과 사본 불변성 ------------------------------
orig = copy.deepcopy(ISSUE)
orig["briefing"][0]["summary"] = ""
orig["briefing"][1]["summary"] = ""
snapshot = copy.deepcopy(orig)
repair = copy.deepcopy(orig)
summary_calls = []
def summary_chat(user):
    req = json.loads(user)
    summary_calls.append([r["id"] for r in req["briefing"]])
    return json.dumps({"summaries": {req["briefing"][0]["id"]:
                      "독립 요약 수리 확인을 위한 충분히 긴 테스트 문장입니다."}})

# 기존 선택 수리의 다른 기능은 이 검증에서 제거하지 않되, summary-only
# 콜백에만 브리핑 요청이 가고 body 콜백에만 분석 요청이 가는지 확인한다.
applied = _repair_existing_issue(repair, SNAP, _fake_chat(repair),
                                 summary_chat_fn=summary_chat)
ok("선택 수리: 남은 요약만 재요청", summary_calls ==
   [[orig["briefing"][0]["id"], orig["briefing"][1]["id"]],
    [orig["briefing"][1]["id"]]])
ok("선택 수리: 요약 복구 및 기존 브리핑 불변",
   not applied["summary_still"]
   and repair["briefing"][2:] == snapshot["briefing"][2:])
ok("선택 수리: 저장 원본 불변", orig == snapshot)
ok("선택 수리: 요약 시스템 프롬프트 별도 배선",
   "system=REPAIR_PROMPT" in _draft_src
   and "summary_chat_fn=_summary_chat_fn" in _draft_src)

# Exercise production CLI wiring with a fake provider (no external requests).
with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    src = pipe / "snapshot.json"
    collected = pipe / "collected.json"
    out = pipe / "candidate.json"
    src.write_text(json.dumps(orig, ensure_ascii=False), encoding="utf-8")
    collected.write_text(json.dumps(SNAP, ensure_ascii=False), encoding="utf-8")
    source_bytes = src.read_bytes()
    prompts = []
    def chat_stub(url, key, model, user, *, system, **kw):
        prompts.append(system)
        if system == draft.REPAIR_PROMPT:
            req = json.loads(user)["briefing"]
            return json.dumps({"summaries": {req[0]["id"]:
                              "독립 요약 수리 확인을 위한 충분히 긴 테스트 문장입니다."}})
        if system == draft.REPAIR_BODY_PROMPT:
            return "{}"  # body repair remains on its own existing path
        raise AssertionError("unexpected prompt")
    argv = ["draft.py", "--collected", str(collected), "--out", str(out),
            "--repair-from", str(src), "--llm"]
    with patch.object(draft, "pick_key", return_value=("fake", "fake", "fake", "fake")), \
         patch.object(draft, "chat", side_effect=chat_stub), \
         patch.object(sys, "argv", argv):
        result = draft.main()
    output = json.loads(out.read_text(encoding="utf-8"))
    ok("CLI selection passes actual distinct summary prompt twice",
       result == 0 and prompts[:2] == [draft.REPAIR_PROMPT, draft.REPAIR_PROMPT]
       and prompts.count(draft.REPAIR_BODY_PROMPT) >= 1)
    ok("CLI selection leaves on-disk snapshot byte-identical",
       src.read_bytes() == source_bytes and output["briefing"][2:] == orig["briefing"][2:])
    ok("CLI selection output retains draft flag and repaired summaries",
       output["draft"] is True and not draft._missing_summary_ids(output))

print(f"P46 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
