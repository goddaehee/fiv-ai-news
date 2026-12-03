#!/usr/bin/env python3
"""P49 회귀 테스트: 동일 경로 신디케이션 출처 중복 제거.

배경 (2026-12-01호 실측): anthropic-ipo 분석의 출처 4개가 전부 같은
AP 통신 기사였다 — Gray TV 계열 지역 방송사 wymt·wtvy·kolotv·wrdw에
동일 경로(/video/2026/12/01/anthropic-begins-trading-biggest-ipo-
record-despite-fears-surrounding-ai/)로 퍼진 신디케이션 복사본.
url_core는 호스트+경로라 4개를 서로 다른 출처로 봤고, 출처 평균이
2.57로 나왔지만 실질(서로 다른 이야기 기준)은 2.14로 목표 2.5 미달.
P48이 무관 출처(룬스케이프)를 잡은 것과 다른 축이다 — 여기는 같은
이야기의 복사본이 개수를 부풀린 경우다.

픽스처 URL은 12-01호 발행본 그대로, 본문은 발행본 anthropic-ipo
분석 원문이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _is_syndication_copy, _story_path, attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-12-01T10:00:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


AP_PATH = "/video/2026/12/01/anthropic-begins-trading-biggest-ipo-record-despite-fears-surrounding-ai/"
AP_TITLE = ("Anthropic begins trading in biggest IPO on record "
            "despite fears surrounding AI")
# 실측 신디케이션 복사본 4건 (12-01호 발행본 URL 그대로)
SYNDICATED = [
    _it("Google News AI", AP_TITLE, f"https://www.wymt.com{AP_PATH}"),
    _it("Google News AI", AP_TITLE, f"https://www.wtvy.com{AP_PATH}"),
    _it("Google News AI", AP_TITLE, f"https://www.kolotv.com{AP_PATH}"),
    _it("Google News AI", AP_TITLE, f"https://www.wrdw.com{AP_PATH}"),
]
# 같은 이야기의 진짜 교차보도 (다른 매체·다른 경로) — 긍정 대조군
REUTERS = _it(
    "Reuters",
    "Anthropic begins trading in biggest IPO on record",
    "https://www.reuters.com/markets/anthropic-ipo-first-trade-2026-12-01/")

# 발행본 anthropic-ipo 분석 원문 (본문 3단 그대로)
IPO_ANALYSIS = {
    "id": "anthropic-ipo",
    "title": "1. 앤스로픽, 사상 최대 규모 IPO 첫 거래",
    "bullets": ["AI 과열 우려 속에서 상장 첫 거래 시작",
                "역대 기업공개 가운데 최대 규모로 보도",
                "같은 날 암호학 연구 결과 발표와 겹침"],
    "body": ["앤스로픽이 사상 최대 규모로 꼽히는 기업공개의 첫 거래에 들어갔습니다. "
             "여러 매체가 이번 거래를 역대 기업공개 기록 가운데 가장 큰 규모로 전했고, "
             "거래 첫날부터 AI 버블에 대한 우려가 함께 제기됐습니다. 회사는 AI 안전성을 "
             "내세워 온 기업이고, 상장은 투자자들이 그 전략에 시장 값을 매기는 첫 "
             "자리였습니다.",
             "규모가 역대 최대라는 평가는 보도 매체들의 표현이고, 공개된 구체적 시가총액이나 "
             "첫날 주가 움직임 수치는 이번 입력에 담겨 있지 않습니다. 다만 다른 소식과 "
             "겹치는 점은 분명합니다. 상장 첫날 회사 쪽에서는 AI가 양자 내성 암호 표준의 "
             "수학적 취약점을 찾았다는 연구 결과도 나왔고, 회사는 이것이 당장 위협은 "
             "아니라고 설명했습니다. 투자자 입장에서는 기술 역량과 수익 전망을 함께 "
             "저울질하게 되는 날이었습니다. 또 OpenAI도 같은 주에 AI 속도 조절을 촉구하면서, "
             "경쟁사 양쪽이 모두 규제 프레임에 동참하는 흐름이 상장 국면과 맞물렸습니다.",
             "맥락을 보면, AI 섹터는 최근 과열 논란과 수요 입증 논란이 번갈아 나오는 "
             "국면이었습니다. 앤스로픽과 OpenAI가 모두 AI에 한계를 두자고 말하는 가운데 "
             "최대 규모 상장이 이뤄졌다는 점은, 안전 담론이 투자 심리를 꺾지 않았다는 뜻으로도 "
             "읽힙니다. 다만 첫날 거래가 장기 실적으로 이어질지는 아직 미확정이고, 규모 비교의 "
             "기준도 매체마다 다를 수 있습니다. 다만 상장 이후 실적 공시와 공급 계약 발표가 "
             "실질적인 판단 재료가 될 것입니다."],
    "takeaway": "AI 안전을 앞세운 회사가 최대 규모로 시장에 들어왔다는 점이 섹터 전체의 "
                "자금 흐름에 미칠 영향이 큽니다. 관련 ETF와 경쟁사 실적 발표 일정을 비교 "
                "기준으로 삼으면 됩니다.",
    "sources": [{"url": it["url"]} for it in SYNDICATED],
}


def _snap(items):
    return {"items": list(items)}


# --- 1. 단위: _story_path ------------------------------------------------------
ok("P49: 동일 경로·다른 호스트는 같은 키",
   _story_path("https://www.wymt.com" + AP_PATH)
   == _story_path("https://www.wrdw.com" + AP_PATH))
ok("P49: 끝 슬래시·대소문자 정규화",
   _story_path("https://www.wymt.com" + AP_PATH)
   == _story_path("https://WWW.WYMT.COM" + AP_PATH.rstrip("/")))
ok("P49: 다른 이야기는 다른 키",
   _story_path("https://www.wymt.com" + AP_PATH)
   != _story_path(REUTERS["url"]))
ok("P49: 짧은 경로(홈·섹션)는 키 없음 — 서로 다른 이야기일 수 있음",
   _story_path("https://a.example.com/news") == ""
   and _story_path("https://b.example.com/news") == "")
ok("P49: 빈 URL은 키 없음", _story_path("") == "")

# --- 1b. 단위: _is_syndication_copy (경로 + 제목 동시 판정) -------------------
ok("P49: 동일 경로·동일 제목은 복사본",
   _is_syndication_copy(SYNDICATED[1], [SYNDICATED[0]]))
ok("P49: 동일 경로라도 제목이 다르면 복사본 아님 (test_p31 픽스처)",
   not _is_syndication_copy(
       _it("The Verge AI",
           "NebulaCore QuantumLeap chip aims at AI server market",
           "https://www.theverge.com/nebulacore-quantumleap"),
       [_it("TechCrunch AI",
            "NebulaCore unveils QuantumLeap chip for AI servers",
            "https://techcrunch.com/nebulacore-quantumleap")]))
ok("P49: 동일 제목이라도 경로가 다르면 복사본 아님",
   not _is_syndication_copy(REUTERS, SYNDICATED[:1]))
ok("P49: 제목이 없으면 판정하지 않음 (fail-open)",
   not _is_syndication_copy(_it("X", "", f"https://www.wtvy.com{AP_PATH}"),
                            SYNDICATED[:1]))

# --- 2. 통합: LLM 1차 선택에 섞인 신디케이션 복사본 ---------------------------
snap = _snap(SYNDICATED + [REUTERS])
out = attach_sources({"analysis": [dict(IPO_ANALYSIS)]}, snap)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P49: 신디케이션 복사본 4건 중 첫 1건만 남음",
   sum(1 for it in SYNDICATED if it["url"] in urls) == 1)
ok("P49: 첫 복사본(wymt)이 남음", SYNDICATED[0]["url"] in urls)
ok("P49: 진짜 교차보도(로이터)는 보충으로 붙음", REUTERS["url"] in urls)
ok("P49: 최종 출처는 서로 다른 이야기 2건", len(urls) == 2)

# --- 3. 통합: 보충(P17)이 복사본을 '교차보도'로 채우지 않음 ------------------
single = dict(IPO_ANALYSIS, sources=[{"url": SYNDICATED[0]["url"]}])
out2 = attach_sources({"analysis": [single]}, snap)
urls2 = [s["url"] for s in out2["analysis"][0]["sources"]]
ok("P49: 보충이 신디케이션 복사본을 붙이지 않음",
   not any(it["url"] in urls2 for it in SYNDICATED[1:]))
ok("P49: 보충이 진짜 교차보도(로이터)는 붙임", REUTERS["url"] in urls2)

# --- 4. 비회귀: 서로 다른 이야기는 그대로 -------------------------------------
OTHER = _it("TechCrunch AI",
            "OpenAI echoes Anthropic's call to pace AI minus the details",
            "https://techcrunch.com/2026/11/30/openai-echoes-anthropics-call-to-pace-ai-minus-the-details/")
OPENAI_ANALYSIS = {
    "id": "openai-pace",
    "title": "5. OpenAI, 초지능 제한 촉구하되 실행 방안은 미제시",
    "bullets": ["앤스로픽 제안 몇 시간 뒤 같은 방향 성명"],
    "body": ["OpenAI의 샘 알트만과 그렉 브록먼이 초지능에 대한 제한을 촉구했습니다. "
             "테크크런치 보도에 따르면 이 발언은 앤스로픽의 다리오 아모디가 AI 속도를 "
             "조절하는 법안을 제안한 지 몇 시간 만에 나왔습니다."],
    "takeaway": "경쟁 양사가 같은 날 AI 한계에 대한 입장을 낸 것은 규제 논의의 판이 "
                "달라진 지점입니다. 이후 나올 구체적 법안 문안을 비교 기준으로 삼으면 됩니다.",
    "sources": [{"url": OTHER["url"]},
                {"url": "https://finance.yahoo.com/markets/article/anthropic-and-openai-both-want-limits-on-ai--heres-what-that-means-for-investors-204914458.html"}],
}
YAHOO = _it("Anthropic GNews",
            "Anthropic and OpenAI both want limits on AI",
            "https://finance.yahoo.com/markets/article/anthropic-and-openai-both-want-limits-on-ai--heres-what-that-means-for-investors-204914458.html")
out3 = attach_sources({"analysis": [dict(OPENAI_ANALYSIS)]},
                      _snap([OTHER, YAHOO]))
urls3 = [s["url"] for s in out3["analysis"][0]["sources"]]
ok("P49 비회귀: 서로 다른 이야기의 출처 2건 유지", len(urls3) == 2)

# --- 5. 비회귀: 짧은 경로 공유는 중복으로 보지 않음 ---------------------------
SHORT_A = _it("Feed A", "Alpha story about chips",
              "https://a.example.org/news")
SHORT_B = _it("Feed B", "Beta story about robots",
              "https://b.example.org/news")
SHORT_ANALYSIS = {
    "id": "short-path",
    "title": "Alpha story about chips",
    "bullets": ["Alpha story about chips"],
    "body": ["Alpha story about chips and robots. Chips are the focus here."],
    "takeaway": "Chips matter. Check the details first.",
    "sources": [{"url": SHORT_A["url"]}, {"url": SHORT_B["url"]}],
}
out4 = attach_sources({"analysis": [dict(SHORT_ANALYSIS)]},
                      _snap([SHORT_A, SHORT_B]))
urls4 = [s["url"] for s in out4["analysis"][0]["sources"]]
ok("P49 비회귀: 짧은 경로 공유 2건 모두 유지", len(urls4) == 2)

# --- 6. 비회귀: 동일 경로·다른 제목은 서로 다른 기사 (test_p31 픽스처) -------
NEBULA_TC = _it("TechCrunch AI",
                "NebulaCore unveils QuantumLeap chip for AI servers",
                "https://techcrunch.com/nebulacore-quantumleap")
NEBULA_VERGE = _it("The Verge AI",
                    "NebulaCore QuantumLeap chip aims at AI server market",
                    "https://www.theverge.com/nebulacore-quantumleap")
NEBULA_ANALYSIS = {
    "id": "nebulacore",
    "title": "NebulaCore QuantumLeap 칩 공개",
    "bullets": ["NebulaCore가 QuantumLeap 칩을 공개했다"],
    "body": ["NebulaCore가 QuantumLeap 칩을 공개했습니다. QuantumLeap은 AI 서버 "
             "시장을 겨냥하며 다음 분기에 출하됩니다. 업계는 QuantumLeap의 "
             "추론 성능에 주목하고 있습니다."],
    "takeaway": "QuantumLeap의 출하 일정이 중요합니다. 다음 분기 공시를 확인하면 됩니다.",
    "sources": [{"url": NEBULA_TC["url"]}, {"url": NEBULA_VERGE["url"]}],
}
out5 = attach_sources({"analysis": [dict(NEBULA_ANALYSIS)]},
                      _snap([NEBULA_TC, NEBULA_VERGE]))
urls5 = [s["url"] for s in out5["analysis"][0]["sources"]]
ok("P49 비회귀: 동일 경로·다른 제목 2건 모두 유지", len(urls5) == 2)

print(f"P49 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
