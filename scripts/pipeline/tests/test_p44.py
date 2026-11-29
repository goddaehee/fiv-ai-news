#!/usr/bin/env python3
"""P44 회귀 테스트: keynums 결정적 수리 + 개수 스키마 오류 피드백 배선.

배경 (실측, 2026-11-28·29):
- run 46109160836 (11/28 2슬롯) attempt 3: hard 게이트 0건인데 keynums
  2개로 스키마 실패해 발행이 죽었다. 개수 오류는 check()의 bag에만 있어
  sidecar·피드백·실패 리포트에 안 보였다.
- run 46222152857 (11/29 2슬롯) attempt 3: keynums 3개 중 2개의 val에
  숫자가 없어("Cloud One"·"CSS Profile") KEYNUMS-SEMANTIC 실패.
- run 46211373751 (11/29 1슬롯): attempt 1·2 keynums 1개, attempt 3 0개.
  normalize 재현 결과 제목 기반 폴백(P10/P12/P16)이 0개를 충원했다 —
  인용 아이템 제목의 수치가 "113,855 customers"처럼 단위 없는 콤마
  표기라 NUM_RE에 안 걸리기 때문이다.
→ (a) 의미 위반 항목 제거 + analysis 본문 수치로 3개까지 충원
   (본문에서 뽑으므로 LINK는 구조상 보장), (b) 개수 스키마 오류를
   SCHEMA-KEYNUMS로 sidecar·피드백에 실어 P42 패턴으로 연결한다.
   본문에 쓸 수치가 없으면 패딩하지 않는다 (P0).
픽스처는 실측 아티팩트(run 125·129b)의 keynums·본문 문장을 축약한 것이다.
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import normalize, render_feedback
from validate import (
    _annotate_severity,
    collect_structured_errors,
    keynums_link_findings,
    keynums_semantic_findings,
)

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _brief(bid, headline, summary):
    return {"id": bid, "headline": headline, "summary": summary}


def _analysis(aid, title, body, url):
    return {
        "id": aid,
        "title": title,
        "bullets": [title],
        "body": body,
        "takeaway": "판단입니다. 다음 행동을 하면 됩니다.",
        "sources": [{"url": url}],
    }


def _issue(briefing, analysis, keynums):
    return {
        "date": "2026-11-29",
        "briefing": briefing,
        "analysis": analysis,
        "keynums": keynums,
        "timeline": [],
        "tips": [],
    }


BRIEF = [
    _brief("korea-post-breach", "한국 우정사업본부 침해",
           "한국 우정사업본부 사이버 공격으로 고객 정보 노출"),
    _brief("usaf-cloud-one", "미 공군 클라우드 침해",
           "미 공군 클라우드 플랫폼 침해"),
    _brief("college-board-breach", "컬리지보드 침해 확인",
           "컬리지보드 무단 비밀번호 변경 뒤 침해 확인"),
]

KP_BODY = [
    "한국 우정사업본부가 사이버 공격을 받아 고객 개인정보가 노출됐다고 밝혔습니다. "
    "이번 침해로 적어도 11만 3,855명의 고객 정보가 노출된 것으로 전해졌습니다.",
    "이 수치는 우정사업본부가 공개한 최소 규모입니다. 공격 방식, 침투 경로, "
    "노출된 정보의 종류 등 세부 사항은 이번 보도에서 충분히 확인되지 않았습니다.",
    "우정사업본부는 우편·금융 서비스를 함께 제공하는 만큼, 노출 정보에 금융 관련 "
    "항목이 포함됐는지가 관건입니다.",
]
KP_URL = "https://beinsure.com/news/korea-post-cyberattack-exposes-personal-data/"
USAF_BODY = [
    "미 공군 클라우드 플랫폼이 침해됐습니다. 5만 명 이상의 이용자 정보가 노출됐을 "
    "수 있으며, 2개 기관이 피해를 확인했습니다.",
]
USAF_URL = "https://www.bleepingcomputer.com/news/security/us-air-force-cloud-platform-reportedly-hacked-in-latest-federal-breach/"
COLL_BODY = [
    "컬리지보드가 무단 비밀번호 변경을 확인한 뒤 침해를 인정했습니다. "
    "30만 명 이상의 수험생 정보가 영향권에 들었습니다.",
]
COLL_URL = "https://www.bleepingcomputer.com/news/security/college-board-confirms-data-breach-after-unauthorized-password-changes/"

ANALYSES = [
    _analysis("korea-post-breach", "한국 우정사업본부 침해", KP_BODY, KP_URL),
    _analysis("usaf-cloud-one", "미 공군 클라우드 침해", USAF_BODY, USAF_URL),
    _analysis("college-board-breach", "컬리지보드 침해 확인", COLL_BODY, COLL_URL),
]


def _keynums_valid(issue):
    return (not keynums_link_findings(issue)
            and not keynums_semantic_findings(issue))


# ---------- 1. 실측 케이스 A: keynums 0개 → 본문 수치로 3개 충원 ----------
out_a = normalize(_issue(BRIEF, ANALYSES, []), None, final_attempt=True)
ok("A: keynums 0개 → 3개 충원", len(out_a["keynums"]) == 3)
ok("A: 첫 항목은 본문의 113,855명",
   out_a["keynums"][0]["val"] == "113,855명")
ok("A: 충원 항목 LINK·SEMANTIC 통과", _keynums_valid(out_a))
ok("A: sidecar에 SCHEMA-KEYNUMS 없음",
   not [e for e in collect_structured_errors(out_a, None)
        if e.get("code") == "SCHEMA-KEYNUMS"])

# ---------- 2. 실측 케이스 B: 무숫자 val 2건 제거 + 충원 ----------
# 실측(run 129b att3)의 유효 항목 "1,400만 달러"는 엔비디아 분석에
# 연결되므로, 픽스처에도 해당 분석을 넣어 LINK 조건을 재현한다.
NVIDIA_BODY = [
    "엔비디아 블랙웰 칩이 중국 데이터센터와 연결된 대출 1,400만 달러 규모로 "
    "논란이 되고 있습니다. 당국은 수출 통제 위반 여부를 살펴보고 있습니다.",
]
NVIDIA_URL = "https://www.tomshardware.com/tech-industry/nvidia-blackwell-china-loan"
ANALYSES_B = ANALYSES + [
    _analysis("nvidia-blackwell-china", "엔비디아 블랙웰 중국 연계",
              NVIDIA_BODY, NVIDIA_URL),
]
bad_kn = [
    {"val": "1,400만 달러", "lab": "중국 데이터센터 연계 대출", "sub": "톰스하드웨어 보도"},
    {"val": "Cloud One", "lab": "침해된 미 공군 클라우드", "sub": "블리핑컴퓨터 보도"},
    {"val": "CSS Profile", "lab": "침해된 재정지원 서비스", "sub": "칼리지보드 확인"},
]
out_b = normalize(_issue(BRIEF, ANALYSES_B, bad_kn), None, final_attempt=True)
vals_b = [k["val"] for k in out_b["keynums"]]
ok("B: 무숫자 val 2건 제거", "Cloud One" not in vals_b
   and "CSS Profile" not in vals_b)
ok("B: 유효 항목 유지", "1,400만 달러" in vals_b)
ok("B: 3개로 충원·LINK·SEMANTIC 통과",
   len(out_b["keynums"]) == 3 and _keynums_valid(out_b))

# ---------- 3. 기존 유효 LLM 항목 보존 (run 125 attempt 2) ----------
good_kn = [{"val": "113,855명", "lab": "한국포스트 노출 고객(최소)",
            "sub": "베인슈어·TRT 월드 보도"}]
out_c = normalize(_issue(BRIEF, ANALYSES, good_kn), None, final_attempt=True)
ok("C: 기존 유효 항목 유지",
   any(k["val"] == "113,855명" for k in out_c["keynums"]))
ok("C: 3개로 충원", len(out_c["keynums"]) == 3)
ok("C: LINK·SEMANTIC 통과", _keynums_valid(out_c))

# ---------- 4. SCHEMA-KEYNUMS sidecar + severity hard ----------
issue_d = _issue(BRIEF, ANALYSES, good_kn)
errs_d = collect_structured_errors(issue_d, None)
sk = [e for e in errs_d if e.get("code") == "SCHEMA-KEYNUMS"]
ok("D: keynums 1개 → SCHEMA-KEYNUMS sidecar",
   len(sk) == 1 and sk[0].get("n_keynums") == 1)
ann = _annotate_severity([dict(sk[0])], is_final=True, monitor=False)
ok("D: SCHEMA-KEYNUMS severity hard", ann[0].get("severity") == "hard")

# ---------- 5. render_feedback에 개수 오류 렌더링 ----------
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                encoding="utf-8") as f:
    json.dump({"errors": [{"code": "SCHEMA-KEYNUMS", "n_keynums": 1,
                           "required": "3–16"}]}, f, ensure_ascii=False)
    sidecar_path = f.name
fb = render_feedback(sidecar_path)
ok("E: 피드백에 keynums 개수 오류 렌더링",
   "keynums" in fb and "3~16" in fb and "1개" in fb)

# ---------- 6. 본문에 수치 없음 → 패딩 금지 ----------
no_num = [
    _analysis("a-story", "숫자 없는 이야기",
              ["아무 숫자도 없는 본문입니다. 확인된 사실만 적었습니다."],
              "https://example.com/a"),
    _analysis("b-story", "또 숫자 없는 이야기",
              ["여기도 숫자가 없습니다. 후속 발표를 기다립니다."],
              "https://example.com/b"),
]
out_f = normalize(_issue(BRIEF[:2], no_num, []), None, final_attempt=True)
ok("F: 본문에 수치 없으면 패딩 안 함", out_f["keynums"] == [])
ok("F: 그래도 SCHEMA-KEYNUMS는 sidecar에 남음",
   any(e.get("code") == "SCHEMA-KEYNUMS"
       for e in collect_structured_errors(out_f, None)))

print(f"test_p44: PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
