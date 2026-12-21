#!/usr/bin/env python3
"""P58 회귀 테스트: 같은 출처 URL이 두 분석에 중복으로 붙는 누수 차단.

배경 (2026-12-21호 실측):
- anthropic-declaud 분석의 출처인 CNBC 앤스로픽 기사
  (cnbc.com/2026/12/20/anthropic-ai-claude.html)가 senate-chips 분석의
  두 번째 출처로도 붙었다. senate-chips 본문 마지막 문단이 앤스로픽
  소식을 '별개 소식'으로 언급해 P16 본문 겹침 필터를 통과했고,
  attach_sources의 중복 제거는 분석 내부(used 집합)에서만 동작해
  분석 간 중복은 아무도 거르지 않았다.
- 2026-11~12월 발행본 전수 대조에서 분석 간 동일 URL 중복은 이 1건뿐
  (9~10월 구호의 x.com 계정 홈 중복은 현 파이프라인 이전 형식).
- 같은 기사가 두 분석의 출처로 세어지면 출처 평균이 부풀려지고,
  두 번째 분석은 자기 이야기의 교차보도가 아닌 출처를 단다.

수정 (draft.py attach_sources):
- 먼저 붙은 분석이 URL을 소유한다. 뒤 분석의 1차 선택에서 이미 소유된
  URL은 두 번째 이후 출처일 때 제외한다. 첫 출처(앵커)로 고른 경우는
  같은 기사가 두 이야기의 중심일 수 있어 유지한다 (빈 출처로 만들지
  않음).
- 보충(1·2차)과 빈 출처 복구도 다른 분석이 소유한 URL을 붙이지 않는다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": "2026-12-20T10:00:00+09:00"}


# --- 실측 아이템 (2026-12-21호 URL 그대로, 제목은 슬러그 재구성) -------------
FORBES = _it(
    "Anthropic GNews",
    "Anthropic Facing Backlash From Other AI Leaders After Announcing "
    "New Restrictions",
    "https://www.forbes.com/sites/zacharyfolk/2026/12/20/anthropic-facing-backlash-from-other-ai-leaders-after-announcing-new-restrictions/")
CNBC_ANTHROPIC = _it(
    "Anthropic GNews",
    "Anthropic Expands Claude Safeguards to Block Pretraining Research",
    "https://www.cnbc.com/2026/12/20/anthropic-ai-claude.html")
CNBC_SENATE = _it(
    "Google News AI",
    "Senate Passed Chip Export Control Bills Amid Nvidia Scandal in China",
    "https://www.cnbc.com/2026/12/20/senate-passed-chip-export-control-bills-nvidia-scandal-china.html")
REUTERS_SENATE = _it(
    "Google News AI",
    "Senate Approves Chip Export Control Bills and Sends Them to House",
    "https://www.reuters.com/technology/senate-chip-export-control-bills-2026-12-20/")
# 보충 후보이면서 다른 분석이 먼저 소유한 아이템 (케이스 3용 구성 픽스처)
HOUSE_VOTE = _it(
    "Google News AI",
    "House Vote Looms for Senate Chip Export Bill",
    "https://www.apnews.com/article/senate-chip-export-control-bills-house-vote")

TECHBUZZ = _it(
    "Anthropic GNews",
    "Anthropic Blocks Claude From AI Model Training Use",
    "https://www.techbuzz.ai/articles/anthropic-blocks-claude-from-ai-model-training-use")

DUMMY1 = _it("Wire", "Zebra Quantum Telescope Array Opens in Atacama",
             "https://www.example-news.com/zebra-quantum-telescope-atacama")
DUMMY2 = _it("Wire", "Harbor Ferry Routes Expand Across Busan Bay",
             "https://www.example-news.com/harbor-ferry-busan-bay")

CORE = [FORBES, CNBC_ANTHROPIC, CNBC_SENATE, REUTERS_SENATE, HOUSE_VOTE,
        TECHBUZZ, DUMMY1, DUMMY2]


def _snap(core=CORE):
    items = list(core)
    for i in range(234 - len(core)):
        items.append(_it(f"Filler {i}",
                         f"Unique filler headline number {i} about topic{i}",
                         f"https://example.org/filler-{i}"))
    return {"items": items}


def _analysis(aid, title, body, urls):
    return {"id": aid, "title": title, "bullets": [], "body": body,
            "extra": "", "takeaway": "", "tags": [],
            "sources": [{"url": u} for u in urls]}


ANTHROPIC_BODY = [
    "Anthropic이 Claude의 pretraining research 사용을 제한하겠다고 "
    "발표했고, 다른 AI 리더들의 backlash가 이어지고 있습니다. "
    "restrictions의 적용 범위는 차기 모델부터입니다."]
SENATE_BODY = [
    "Senate가 chip export control bills를 통과시켜 House로 넘겼습니다. "
    "Nvidia scandal 논란이 배경으로 언급됩니다. 같은 날 Anthropic이 "
    "Claude의 pretraining 이용을 차단하겠다는 별개 소식도 나왔습니다."]


def _urls(out, idx):
    return [s["url"] for s in out["analysis"][idx]["sources"]]


# --- 1. 실측 재현: 두 번째 분석의 중복 출처(2번째 자리) 제외 -----------------
out = attach_sources({"analysis": [
    _analysis("anthropic-declaud", "1. Anthropic 제한 예고",
              ANTHROPIC_BODY, [FORBES["url"], CNBC_ANTHROPIC["url"]]),
    _analysis("senate-chips", "6. Senate chip 수출통제",
              SENATE_BODY, [CNBC_SENATE["url"], CNBC_ANTHROPIC["url"]]),
]}, _snap())
ok("P58: 첫 분석은 CNBC 앤스로픽 출처 유지",
   CNBC_ANTHROPIC["url"] in _urls(out, 0))
ok("P58: senate-chips에서 중복 CNBC 앤스로픽 출처 제외",
   CNBC_ANTHROPIC["url"] not in _urls(out, 1))
ok("P58: senate-chips 자기 출처(CNBC 상원 기사) 유지",
   CNBC_SENATE["url"] in _urls(out, 1))

# --- 2. 앵커 예외: 뒤 분석이 첫 출처로 고른 공유 기사는 유지 -----------------
out2 = attach_sources({"analysis": [
    _analysis("anthropic-declaud", "1. Anthropic 제한 예고",
              ANTHROPIC_BODY, [FORBES["url"], CNBC_ANTHROPIC["url"]]),
    _analysis("claude-safeguards", "2. Claude safeguards 확대",
              ANTHROPIC_BODY, [CNBC_ANTHROPIC["url"]]),
]}, _snap())
ok("P58 앵커 예외: 첫 출처로 고른 공유 기사는 유지 (빈 출처 방지)",
   CNBC_ANTHROPIC["url"] in _urls(out2, 1))

# --- 3. 보충이 다른 분석 소유 URL을 다시 붙이지 않음 -------------------------
# 첫 분석이 HOUSE_VOTE를 소유하고, senate 분석은 출처 1개로 진입해
# 보충 대상이 된다. HOUSE_VOTE는 제목·본문 겹침 조건을満た하지만
# 이미 소유됐으므로 붙으면 안 되고, 미소유 REUTERS_SENATE는 붙어야 한다.
out3 = attach_sources({"analysis": [
    _analysis("anthropic-declaud", "1. Anthropic 제한 예고",
              ANTHROPIC_BODY + ["Senate chip export control bills의 "
                                "House vote 일정도 함께 전해졌습니다."],
              [FORBES["url"], CNBC_ANTHROPIC["url"], TECHBUZZ["url"],
               HOUSE_VOTE["url"]]),
    _analysis("senate-chips", "6. Senate chip 수출통제",
              SENATE_BODY, [CNBC_SENATE["url"]]),
    # 도메인 쿼터 캡(분석 수/2)이 보충을 막지 않게 분석 수를 채운다
    _analysis("zebra-telescope", "3. Zebra telescope",
              ["Zebra quantum telescope array가 Atacama에서 열렸습니다."],
              [DUMMY1["url"]]),
    _analysis("harbor-ferry", "4. Harbor ferry",
              ["Harbor ferry routes가 Busan bay로 확장됩니다."],
              [DUMMY2["url"]]),
]}, _snap())
ok("P58: 보충이 다른 분석 소유 URL(HOUSE_VOTE)을 붙이지 않음",
   HOUSE_VOTE["url"] not in _urls(out3, 1))
ok("P58 비회귀: 미소유 같은 이야기 출처(REUTERS)는 보충됨",
   REUTERS_SENATE["url"] in _urls(out3, 1))

# --- 4. 비회귀: 중복 없는 정상 선택은 그대로 ---------------------------------
out4 = attach_sources({"analysis": [
    _analysis("anthropic-declaud", "1. Anthropic 제한 예고",
              ANTHROPIC_BODY, [FORBES["url"], CNBC_ANTHROPIC["url"]]),
    _analysis("senate-chips", "6. Senate chip 수출통제",
              SENATE_BODY, [CNBC_SENATE["url"], REUTERS_SENATE["url"]]),
]}, _snap())
ok("P58 비회귀: 첫 분석 출처 2건 유지",
   {FORBES["url"], CNBC_ANTHROPIC["url"]} <= set(_urls(out4, 0)))
ok("P58 비회귀: 둘째 분석 출처 2건 유지",
   {CNBC_SENATE["url"], REUTERS_SENATE["url"]} <= set(_urls(out4, 1)))

print(f"P58 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
