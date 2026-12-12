#!/usr/bin/env python3
"""본문 수리 2단계 개편 테스트: 덧붙이기(delta) 수리.

① 모든 attempt에서 수리(1~2차 1회전·최종 2회전, 90초 상한, 마감 가드)
② 덧붙이기 방식 — 기존 본문 불변, 중복 문장 제거
③ 수리 근거·허용 수치 정렬 — number_mentions 동봉, validate와 같은
   허용 범위·canon, 근거 요약 450자
④ 문단 단위 salvage — 나쁜 문장만 빼고 나머지는 살림, adopted/reached 분리
⑤ 수리 목표 700자
⑥ 최고 attempt 선택 — 본문 최소 길이·부족분 순위, BODY-TOTAL 균일 계산,
   되살린 스냅샷 불릿 병합, 후보 상위 2개
"""

import copy
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run
from draft import (_body_total, _repair_existing_issue,
                   _repair_short_bodies, BODY_REPAIR_TARGET,
                   BODY_REPAIR_TIMEOUT, BODY_REPAIR_TRIGGER)
from validate import _canon_num, _numbers_grounded_detail, url_core

PASS = 0
FAIL = 0


def ok(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _para(seed, n=170):
    base = (f"{seed} 경위를 시간 순서대로 정리합니다. 기관은 확인된 범위만 "
            "밝혔고 나머지는 조사 중이라고 설명했습니다. 이용자 안내도 "
            "같은 공지에 함께 실렸으며 후속 발표 일정은 아직 정해지지 "
            "않았습니다. 업계는 비슷한 구조의 다른 기관으로 번질지 "
            "지켜보고 있습니다. ")
    while len(base) < n:
        base += "후속 확인이 필요한 대목이 남아 있습니다. "
    return base.strip()[:n].rstrip() + "입니다."


def _analysis(aid="a1", body=None, sources=None):
    return {
        "id": aid, "title": f"{aid} 이야기",
        "body": body if body is not None else [_para("첫 문단"), _para("둘째 문단"),
                                               _para("셋째 문단", 120)],
        "bullets": ["원본 불릿입니다."],
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": sources if sources is not None
        else [{"url": "https://example.com/a"}],
    }


SNAP = {"items": [{"url": "https://example.com/a", "source": "예시",
                   "title": "Alpha story", "summary": "요약"}]}

ADD = ("배경에는 오래된 시스템 교체가 늦어진 사정이 있습니다. 담당 부서는 "
       "교체 일정을 앞당기겠다고 밝혔고, 비교 사례를 보면 공지 속도가 "
       "신뢰 회복의 갈림길이었습니다. 이번에도 후속 공지의 구체성이 "
       "관건으로 꼽힙니다.")


def _chat_returning(additions, calls=None, reqs=None):
    def chat(user):
        if calls is not None:
            calls["n"] += 1
        req = json.loads(user)
        if reqs is not None:
            reqs.append(req)
        return json.dumps({"additions": additions}, ensure_ascii=False)
    return chat


# --- ① 발동 문턱·회전 수·마감 가드 ------------------------------------------
ok("발동 문턱 620, 목표 700, 타임아웃 90",
   (BODY_REPAIR_TRIGGER, BODY_REPAIR_TARGET, BODY_REPAIR_TIMEOUT)
   == (620, 700, 90))

# 600자 이상 620자 미만도 수리 대상이다 (문턱 요동 방지)
_a = _analysis(body=[_para("가", 210), _para("나", 210), _para("다", 176)])
assert 600 <= _body_total(_a) < 620, _body_total(_a)
_issue = {"analysis": [_a]}
ok("610자 안팎 본문도 수리 대상",
   _repair_short_bodies(_issue, SNAP, _chat_returning({"a1": [ADD]}),
                        max_rounds=1) == 1)

# 620자 이상은 대상이 아니다
_a = _analysis(body=[_para("가", 220), _para("나", 220), _para("다", 190)])
assert _body_total(_a) >= 620
_calls = {"n": 0}
ok("620자 이상은 수리 호출 없음",
   _repair_short_bodies({"analysis": [_a]}, SNAP,
                        _chat_returning({"a1": [ADD]}, _calls)) == 0
   and _calls["n"] == 0)

# max_rounds=1이면 미달이 남아도 1회전에서 멈춘다 (attempt 1~2 경로)
_calls = {"n": 0}
_issue = {"analysis": [_analysis()]}
_repair_short_bodies(_issue, SNAP,
                     _chat_returning({"a1": ["짧은 덧붙임 문장입니다."]},
                                     _calls),
                     max_rounds=1)
ok("1회전 상한에서는 호출 1회", _calls["n"] == 1)

# 마감 가드: 마감이 지났으면 호출 없이 건너뛴다
_calls = {"n": 0}
_rep = []
_fixed = _repair_short_bodies(
    {"analysis": [_analysis()]}, SNAP,
    _chat_returning({"a1": [ADD]}, _calls), report_out=_rep,
    deadline_epoch=time.time() - 1)
ok("마감 가드가 수리를 건너뛴다",
   _fixed == 0 and _calls["n"] == 0
   and _rep[0]["rounds"][0]["result"] == "skipped-deadline")

# --- ② 덧붙이기: 기존 본문 불변·중복 제거·배치 ------------------------------
_issue = {"analysis": [_analysis()]}
_orig = list(_issue["analysis"][0]["body"])
_repair_short_bodies(_issue, SNAP, _chat_returning({"a1": [ADD]}),
                     max_rounds=1)
_body = _issue["analysis"][0]["body"]
ok("기존 문단은 그대로, 새 문단으로 덧붙음",
   _body[:len(_orig)] == _orig and len(_body) == len(_orig) + 1
   and _body[-1] == ADD)

# 80자 미만 덧붙이기는 새 문단이 아니라 마지막 완결 문단 끝에 붙는다
_issue = {"analysis": [_analysis()]}
_orig = list(_issue["analysis"][0]["body"])
_repair_short_bodies(_issue, SNAP,
                     _chat_returning({"a1": ["후속 공지가 관건입니다."]}),
                     max_rounds=1)
_body = _issue["analysis"][0]["body"]
ok("짧은 덧붙이기는 문단 끝에 붙어 짧은 문단을 만들지 않는다",
   len(_body) == len(_orig)
   and _body[-1] == _orig[-1] + " 후속 공지가 관건입니다."
   and _body[:-1] == _orig[:-1])

# 기존 문장과 거의 같은 문장은 버린다
_issue = {"analysis": [_analysis()]}
_orig = list(_issue["analysis"][0]["body"])
_near = _orig[0].split(". ")[0] + "."
_rep = []
_fixed = _repair_short_bodies(
    _issue, SNAP, _chat_returning({"a1": [_near, ADD]}),
    report_out=_rep, max_rounds=1)
ok("거의 같은 문장은 중복으로 버리고 나머지는 채택",
   _fixed == 1 and _rep[0]["rounds"][0]["dropped"].get("duplicate") == 1)

# --- ③ 근거·허용 수치 정렬 ----------------------------------------------------
# number_mentions 동봉 + 근거 요약 450자 절단
_long_summary = ("The deal is worth $80B in total. " + "x" * 600
                 + "TAILMARKER")
_snap = {"items": [{"url": "https://example.com/a", "source": "예시",
                    "title": "Alpha deal", "summary": _long_summary}]}
_reqs = []
_issue = {"analysis": [_analysis()]}
_repair_short_bodies(_issue, _snap, _chat_returning({"a1": [ADD]},
                                                    reqs=_reqs),
                     max_rounds=1)
_r = _reqs[0]["analyses"][0]
ok("요청에 number_mentions 동봉", "$80B" in _r["number_mentions"])
ok("근거 요약은 450자까지만",
   "TAILMARKER" not in _r["evidence"][0]
   and len(_r["evidence"][0]) <= 450 + 30)

# 수치 표면 쌍: 출처 표기와 다른 표기라도 canon이 같으면 허용
ok("canon 쌍 $80B = 800억", _canon_num("$80B") == _canon_num("800억"))
ok("canon 쌍 9.8 = 9.8점", _canon_num("9.8") == _canon_num("9.8점"))
ok("canon 쌍 3만 = 30,000명", _canon_num("3만") == _canon_num("30,000명"))

def _repair_with_summary(summary, addition, title="Alpha story"):
    snap = {"items": [{"url": "https://example.com/a", "source": "예시",
                       "title": title, "summary": summary}]}
    issue = {"analysis": [_analysis()]}
    fixed = _repair_short_bodies(
        issue, snap, _chat_returning({"a1": [addition]}), max_rounds=1)
    return fixed, " ".join(issue["analysis"][0]["body"])

_fixed, _text = _repair_with_summary(
    "The deal is worth $80B in total value.",
    "거래 규모는 800억 수준으로 평가됩니다. 후속 절차가 남아 있습니다.")
ok("출처 $80B → 덧붙이기 800억 허용", _fixed == 1 and "800억" in _text)

_fixed, _text = _repair_with_summary(
    "The flaw carries a CVSS score: 9.8 rating.",
    "보안 점수는 9.8점으로 평가됐습니다. 패치 배포가 이어지고 있습니다.")
ok("출처 CVSS 9.8 → 덧붙이기 9.8점 허용", _fixed == 1 and "9.8점" in _text)

_fixed, _text = _repair_with_summary(
    "The breach exposed records of 30,000 employees in total.",
    "피해 규모는 3만 명 수준입니다. 기관은 개별 통지를 진행 중입니다.")
ok("출처 30,000 employees → 덧붙이기 3만 명 허용",
   _fixed == 1 and "3만 명" in _text)

_fixed, _text = _repair_with_summary(
    "The deal is worth $80B in total value.",
    "거래 규모는 $80B 수준으로 평가됩니다. 후속 절차가 남아 있습니다.")
ok("덧붙인 문장의 영어 단위는 한국어로 환산",
   _fixed == 1 and "800억 달러" in _text and "$80B" not in _text)

_fixed, _text = _repair_with_summary(
    "The deal is worth $80B in total value.",
    "거래 규모는 900억 수준으로 평가됩니다.")
ok("근거 없는 900억은 버려진다", _fixed == 0 and "900억" not in _text)

# 같은 이야기 아이템(인용 안 된 교차보도)의 수치도 validate와 같은
# 범위로 허용된다
_snap2 = {"items": [
    {"url": "https://example.com/a", "source": "예시",
     "title": "Alpha beta gamma delta breach", "summary": "요약"},
    {"url": "https://example.com/b", "source": "다른매체",
     "title": "Alpha beta gamma delta update",
     "summary": "The incident affected 500 million users worldwide."},
]}
_issue = {"analysis": [_analysis()]}
_fixed = _repair_short_bodies(
    _issue, _snap2,
    _chat_returning({"a1": ["피해 규모는 5억 명 수준으로 알려졌습니다. "
                            "후속 확인이 이어지고 있습니다."]}),
    max_rounds=1)
ok("같은 이야기 아이템 수치(500 million → 5억) 허용",
   _fixed == 1 and "5억 명" in " ".join(_issue["analysis"][0]["body"]))

# validate 판정과 일치: 수리본 본문 수치는 NUMBERS-UNGROUNDED가 아니다
_by_url = {url_core(it["url"]): it for it in _snap2["items"]}
_detail = _numbers_grounded_detail(_issue["analysis"][0], _by_url)
ok("수리본이 validate 수치 판정을 통과",
   _detail["grounded"] and not _detail["bad"])

# --- ④ salvage + adopted/reached 분리 -----------------------------------------
_issue = {"analysis": [_analysis()]}
_rep = []
_fixed = _repair_short_bodies(
    _issue, SNAP, _chat_returning({"a1": ["짧은 덧붙임 문장입니다."]}),
    report_out=_rep, max_rounds=1)
ok("채택됐지만 도달 못 한 경우 분리 기록",
   _fixed == 1 and _rep[0]["reached"] is False
   and _rep[0]["rounds"][0]["result"] == "adopted")

_issue = {"analysis": [_analysis()]}
_rep = []
_fixed = _repair_short_bodies(
    _issue, SNAP,
    _chat_returning({"a1": [ADD + " 전문가들은 교체 일정 공개가 다음 "
                                   "분기 실적에도 영향을 줄 수 있다고 봅니다."]}),
    report_out=_rep, max_rounds=1)
ok("620자 이상이면 reached", _fixed == 1 and _rep[0]["reached"] is True)

# --- ⑤ 목표 700자 -------------------------------------------------------------
_reqs = []
_repair_short_bodies({"analysis": [_analysis()]}, SNAP,
                     _chat_returning({"a1": [ADD]}, reqs=_reqs),
                     max_rounds=1)
_r = _reqs[0]["analyses"][0]
ok("요청 target 700, deficit은 700 기준",
   _r["target"] == 700 and _r["deficit"] == 700 - _body_total(_analysis()))

# --- ⑥ 최고 attempt 선택 -------------------------------------------------------
DATE = "2026-12-12"


def _write(pipe, att, errors, lengths):
    (pipe / f"{DATE}.validate-errors.attempt{att}.json").write_text(
        json.dumps({"errors": errors}, ensure_ascii=False), encoding="utf-8")
    (pipe / f"{DATE}.issue.attempt{att}.json").write_text(
        json.dumps({"analysis": [{"id": f"a{i}", "body": ["가" * n]}
                                 for i, n in enumerate(lengths)],
                    "briefing": []}, ensure_ascii=False), encoding="utf-8")


def _entry(att):
    return {"attempt": att, "draft_rc": 0, "issue_created": True,
            "validate_rc": 1}


with tempfile.TemporaryDirectory() as td:
    pipe = Path(td)
    # 최종 attempt(3)는 BODY-TOTAL이 warning으로 강등된 sidecar.
    _write(pipe, 1, [{"code": "BODY-TOTAL", "severity": "hard"}] * 2,
           [550, 580, 700])
    _write(pipe, 2, [{"code": "BODY-TOTAL", "severity": "hard"}] * 2,
           [590, 595, 700])
    _write(pipe, 3, [{"code": "BODY-TOTAL", "severity": "warn"}] * 2,
           [520, 530, 700])
    profiles = run.collect_attempt_profiles(
        pipe, DATE, [_entry(1), _entry(2), _entry(3)])
    by_att = {p["attempt"]: p for p in profiles}
    ok("본문 최소 길이·부족분 합계 기록",
       by_att[1]["body_min"] == 550
       and by_att[1]["body_shortfall_600"] == 70
       and by_att[2]["body_shortfall_600"] == 15)
    ok("최종 attempt BODY-TOTAL도 600자 미만 수로 균일 계산",
       by_att[3]["hard_total"] == 2
       and by_att[3]["hard_by_gate"].get("BODY-TOTAL") == 2)
    ok("부족분이 적은 attempt가 앞선다 (수리 가능성 반영)",
       run.pick_best_attempts(profiles, 3) == [2, 1])

# 되살린 스냅샷에 불릿 병합이 적용된다 (LLM 없이도)
_issue = {"analysis": [_analysis(
    body=[_para("가", 200), _para("나", 200)])],
    "briefing": [], "keynums": []}
_issue["analysis"][0]["bullets"] = [
    "불릿 문장이 본문 뒤에 붙어 분량을 채웁니다. 확인된 사실만 담았습니다."]
_before = _body_total(_issue["analysis"][0])
_applied = _repair_existing_issue(copy.deepcopy(_issue), SNAP, None)
_issue2 = copy.deepcopy(_issue)
_repair_existing_issue(_issue2, SNAP, None)
ok("선택 수리에서 불릿 병합으로 본문이 는다",
   _body_total(_issue2["analysis"][0]) > _before
   and "불릿 문장" in " ".join(_issue2["analysis"][0]["body"]))

# 선택 단계가 후보 상위 2개를 순서대로 시도하는 배선
_run_src = (Path(__file__).resolve().parents[1] / "run.py").read_text(
    encoding="utf-8")
ok("선택 단계 후보 상위 2개 순차 시도",
   "pick_best_attempts(profiles, last_att, limit=2)" in _run_src)
ok("마감 시각을 환경변수로 심는다",
   "FIV_PIPELINE_DEADLINE_EPOCH" in _run_src)

print(f"body-repair-delta tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
