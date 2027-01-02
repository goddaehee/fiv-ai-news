#!/usr/bin/env python3
"""P65 회귀 테스트: 본문의 경쟁사 언급이 무관 출처를 살리는 구멍.

2027-01-02호 실측: Grok 5 베타 분석의 세 번째 출처로 Anthropic의
Claude 데이터 전송 기사(the-decoder)가 붙었다. 후보 개체(anthropic·
claude·sift)는 다른 출처(grok·beta 등)·분석 id와 겹치지 않는데,
본문이 순위 비교로 'Anthropic·OpenAI 모델'을 언급해 matched={anthropic}
이 약한 토큰 집합에 안 들어간다는 이유로 _entity_disjoint가 False를
돌려줬다. 개체가 이미 어긋난 후보에게 회사명 한 단어의 본문 언급은
식별 신호가 아니다 — 같은 이야기의 교차보도는 회사명이 다른 출처
제목에도 있어 개체 대조 단계에서 이미 통과한다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _entity_disjoint, attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def item(title, url):
    return {"title": title, "url": url, "kind": "news", "source": "feed"}


GROK = item("SpaceXAI launches Grok 5 in beta, narrowing the gap with "
            "OpenAI and Anthropic", "https://the-decoder.com/grok-5")
OODALOOP = item("Grok 5 scores 60 on Artificial Analysis intelligence "
                "index, behind only Anthropic and OpenAI",
                "https://oodaloop.com/grok-5")
SIFT = item("Anthropic discloses a second Claude data leak involving "
            "fraud detection vendor Sift",
            "https://the-decoder.com/anthropic-sift")

grok_a = {"id": "grok5-beta", "title": "6. 베타 출시와 외부 지수 60점의 위치",
          "bullets": ["Anthropic·OpenAI 모델 뒤를 이은 순위로 보도."],
          "body": ["xAI 계열의 Grok 5가 베타 버전으로 공개됐다. "
                   "순위는 Anthropic과 OpenAI 모델에 이은 자리이다."],
          "takeaway": ""}

ok("Sift 기사: 본문 Anthropic 언급만으로는 개체 어긋남 유지",
   _entity_disjoint(grok_a, SIFT, [GROK, OODALOOP]))

# 정상 교차보도: 회사명이 다른 출처 제목에도 있으면 유지된다
CLAUDE_A = item("Anthropic says Claude chat titles were sent to Sift",
                "https://a.news-site.test/claude-sift")
CLAUDE_B = item("Anthropic apologizes for sending Claude user data to "
                "fraud vendor", "https://b.news-site.test/claude-sift")
claude_a = {"id": "anthropic-sift", "title": "대화 제목 전송",
            "bullets": [], "body": ["Anthropic이 사과했다."],
            "takeaway": ""}
ok("같은 이야기 교차보도는 유지",
   not _entity_disjoint(claude_a, CLAUDE_B, [CLAUDE_A]))

# 두 회사 공동 사건은 제목 문구가 달라도 유지 (P49·P52 비회귀)
JOINT_A = item("OpenAI echoes Anthropic's call to pace AI minus the details",
               "https://techcrunch.com/openai-pace")
JOINT_B = item("Anthropic and OpenAI both want limits on AI",
               "https://finance.yahoo.com/limits-on-ai")
joint_a = {"id": "openai-pace", "title": "OpenAI, 초지능 제한 촉구",
           "bullets": [], "body": ["OpenAI가 제한을 촉구했다."],
           "takeaway": ""}
ok("두 회사 공동 사건 교차보도는 유지",
   not _entity_disjoint(joint_a, JOINT_B, [JOINT_A]))

# attach_sources 전체 경로: LLM이 Sift 기사를 세 번째로 골라도 떨어진다
issue = {"analysis": [dict(grok_a, sources=[
    {"url": GROK["url"]}, {"url": OODALOOP["url"]}, {"url": SIFT["url"]},
])]}
snap = {"items": [GROK, OODALOOP, SIFT]}
out = attach_sources(issue, snap)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("attach_sources: Sift 기사 제거", SIFT["url"] not in urls)
ok("attach_sources: 정상 출처 2건 유지", len(urls) == 2)

print(f"test_p65: {PASS} pass, {FAIL} fail")
sys.exit(1 if FAIL else 0)
