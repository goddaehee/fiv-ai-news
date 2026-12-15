#!/usr/bin/env python3
"""P55 회귀 테스트: 혼합 오타·자기수정 흔적 게이트 (TYPO-001 확장).

배경 (2026-12-15 품질 루프 실측):
- 2026-12-14호 "번nings"(Bunnings를 한글로 쓰다 만 혼합 표기)가
  브리핑·타임라인·본문·시사점 등 6곳에 그대로 발행됐다. 기존
  _TYPO_MIXED는 영문-한글-영문 순서만 봐서 한글-영문 방향을 놓쳤다.
- 2026-12-15호 본문 "사이브... 사이버공격"처럼 쓰다 만 단어를
  지우지 않고 다시 쓴 자기수정 흔적이 발행됐다.
- 발행본 전수 조사: 한글+영문 소문자 2자+ 패턴은 쌍blind(09-29)·
  유료wall(10-26)·재gx(11-30)·번nings(12-14) 전부 결함, 정상 표기
  0건. 오픈AI·챗GPT·마이크로VM 같은 정상 혼합은 대문자 약어라
  걸리지 않는다. 한글 뒤 "..."는 위 1건뿐이고 헤드라인 관용
  말줄임은 "…"(U+2026)이라 허용한다.
- 게이트는 기존 TYPO-001 코드를 그대로 쓴다 (재시도 피드백 연결 유지).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from validate import _typo_findings, check_typo, collect_structured_errors

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _issue(body_text: str) -> dict:
    return {
        "title": "테스트 호",
        "analysis": [{
            "id": "a1", "title": "기사 제목", "bullets": ["요약 한 줄"],
            "body": [body_text], "takeaway": "시사점입니다. 확인하면 됩니다.",
            "tags": [], "sources": [{"url": "https://example.org/x"}],
        }],
    }


# --- 1. 실제 결함이 잡힌다 ---
f = _typo_findings(_issue(
    "호주 웨스파머스가 자회사 번nings에서 추가 고객 데이터 유출 징후를 "
    "확인했다고 밝혔습니다."))
ok("번nings 혼합 표기 검출", any("번nings" in x["token"] for x in f))

f = _typo_findings(_issue(
    "이 사건은 같은 날 금융업 전반의 사이브... 사이버공격 급증을 정리한 "
    "로이터의 다른 기사와 나란히 놓입니다."))
ok("사이브... 자기수정 흔적 검출", any("사이브..." in x["token"] for x in f))

# 과거 발행본의 같은 부류 결함도 잡힌다
for text, token in [
    ("같은 문장 50개를 만들어 쌍blind 청취 평가를 돌려봤습니다.", "쌍blind"),
    ("클로드가 유료wall을 우회해 권한 없이 접근했습니다.", "유료wall"),
    ("룬스케이프 운영사 재gx가 데이터 침해를 인정했습니다.", "재gx"),
]:
    f = _typo_findings(_issue(text))
    ok(f"{token} 검출", any(token in x["token"] for x in f))

# 브리핑 칸에서도 잡힌다 (12-14호 결함이 브리핑 요약에 있었다)
issue = _issue("정상 본문입니다.")
issue["briefing"] = [{"id": "a1", "headline": "제목",
                      "summary": "자회사 번nings에서 유출 징후가 확인됐습니다."}]
f = _typo_findings(issue)
ok("브리핑 요약의 번nings 검출",
   any(x["loc"] == "briefing[0].summary" for x in f))

# --- 2. 정상 표기는 통과한다 (발행본 전수 오탐 0건 기준) ---
ok("오픈AI 허용", _typo_findings(_issue(
    "오픈AI가 새 모델을 공개했고 챗GPT 이용자가 늘었습니다.")) == [])
ok("마이크로VM 허용", _typo_findings(_issue(
    "마이크로VM 샌드박스 우회 관점에서 별도로 다뤘습니다.")) == [])
ok("영문 고유명사 통째 표기 허용", _typo_findings(_issue(
    "호주 웨스파머스가 자회사 Bunnings에서 추가 유출을 확인했습니다.")) == [])
ok("한글 음차 통째 표기 허용", _typo_findings(_issue(
    "호주 웨스파머스가 자회사 번닝스에서 추가 유출을 확인했습니다.")) == [])
ok("헤드라인 말줄임 … 허용", _typo_findings(_issue(
    "엔비디아, 재침해 보도…경영진 대응 논란이 이어졌습니다.")) == [])
ok("순수 한글 문장 통과", _typo_findings(_issue(
    "금융업 전반의 사이버공격 급증을 정리한 기사입니다.")) == [])

# --- 3. 게이트·구조화 에러 연결 ---
errs = check_typo(_issue("자회사 번nings에서 유출이 확인됐습니다."))
ok("check_typo가 TYPO-001 error 반환", any("TYPO-001" in e for e in errs))

structured = collect_structured_errors(
    _issue("금융업 전반의 사이브... 사이버공격 급증 기사입니다."), {})
ok("구조화 에러에 TYPO-001 포함",
   any(e.get("code") == "TYPO-001" for e in structured))

print(f"P55: PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
