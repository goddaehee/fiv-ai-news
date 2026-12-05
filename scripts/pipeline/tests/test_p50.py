#!/usr/bin/env python3
"""P50 회귀 테스트: 경로가 달라도 제목이 같으면 신디케이션 복사본.

배경 (2026-12-04호 실측): anthropic-stock-high 분석의 출처 4개 중
야후파이낸스 1건이 모틀리풀 원문의 재게시본이었다 — 제목이 토큰까지
동일("Prediction: Anthropic Stock Will Be Worth This Much by Year-End
2027", 바이라인 Adam Spatacco, The Motley Fool — 라이브 확인)하나
경로가 달라(/markets/stocks/articles/... 대 /investing/2026/12/03/...)
P49(동일 경로 + 제목 Jaccard 0.8)가 못 잡았다. 출처 평균 3.33은
실질 3.17로 부풀려진 값이었다.

픽스처 URL·제목은 12-04호 발행본 그대로, 본문은 발행본
anthropic-stock-high 분석 원문이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _is_syndication_copy, attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-12-04T05:30:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


FOOL_TITLE = ("Prediction: Anthropic Stock Will Be Worth This Much "
              "by Year-End 2027")
# 실측 신디케이션 쌍 (12-04호 발행본 URL·제목 그대로)
FOOL = _it("Anthropic GNews", FOOL_TITLE,
           "https://www.fool.com/investing/2026/12/03/"
           "prediction-anthropic-stock-will-be-worth-this-much-by-year-end-2027/")
YAHOO = _it("Anthropic GNews", FOOL_TITLE,
            "https://finance.yahoo.com/markets/stocks/articles/"
            "prediction-anthropic-stock-worth-much-183502538.html")
FORBES = _it("Anthropic GNews", "Anthropic Stock Hits All-Time High",
             "https://www.forbes.com/sites/zacharyfolk/2026/12/03/"
             "anthropic-stock-hits-all-time-high/")
INVESTING = _it(
    "Anthropic GNews",
    "Why Is Anthropic Stock Surging to an All-Time High Today?",
    "https://www.investing.com/news/stock-market-news/"
    "why-is-anthropic-stock-surging-to-an-alltime-high-today-93CH-5064904")

# 제목 접두사만 같은 경우 (P49 대조군 — 로이터/AP, Jaccard 0.667)
AP_TITLE = ("Anthropic begins trading in biggest IPO on record "
            "despite fears surrounding AI")
REUTERS = _it("Reuters",
              "Anthropic begins trading in biggest IPO on record",
              "https://www.reuters.com/markets/anthropic-ipo-first-trade-2026-12-01/")
AP_COPY = _it("Google News AI", AP_TITLE,
              "https://www.wymt.com/video/2026/12/01/"
              "anthropic-begins-trading-biggest-ipo-record-despite-fears-surrounding-ai/")

# 발행본 anthropic-stock-high 분석 원문 (본문 3단 그대로)
STOCK_ANALYSIS = {
    "id": "anthropic-stock-high",
    "title": "1. 앤스로픽 주가 사상 최고가, 메타 시가총액 근접 보도",
    "bullets": ["사상 최고가 경신, 메타 시가총액과 격차 축소 보도",
                "급등 원인 분석·연말 랠리 전망 칼럼 다수",
                "이날 신제품·실적 발표는 확인되지 않음"],
    "body": ["앤스로픽 주가가 사상 최고가를 기록하며 메타의 시가총액에 근접했다는 "
             "보도가 잇달았습니다. 포브스는 시가총액 규모가 메타 수준으로 좁혀졌다고 "
             "전했고, 인베스팅닷컴은 오늘 급등의 이유를 물으며 보도를 냈습니다. "
             "나스닥과 모틀리풀은 주가가 다시 오르는 배경을 분석하는 기사를 실었고, "
             "야후파이낸스는 2027년 말 주가 전망치를 담은 칼럼을 게재했습니다. 미국 "
             "거래 시간대에 여러 투자 매체가 같은 방향의 보도를 내놓은 것이 이날 "
             "흐름입니다.",
             "매체들이 공통으로 다룬 지점은 시세 자체이며, 회사가 이날 새로 공개한 "
             "제품이나 실적 발표는 이번 보도 묶음에 담기지 않았습니다. 사상 최고가라는 "
             "표현은 특정 거래소 시세 기준이고, 비교 대상으로 제시된 것은 메타입니다. "
             "급등 원인을 특정 뉴스 하나로 단정한 매체는 없었고, 매체마다 제시하는 배경 "
             "설명이 서로 다릅니다. 연말 랠리 전망은 칼럼 필자의 추정으로 분류되는 "
             "글입니다.",
             "다만 주가 급등 보도는 반영 시점과 발행 시점이 다를 수 있고 이후 흐름은 "
             "얼마든지 바뀔 수 있다는 점이 한계입니다. 2027년 말 전망치는 확정값이 "
             "아니며 회사 공식 발표도 아닙니다. 이 종목을 참고하는 투자자는 각 보도의 "
             "기준 시점과 비교 대상을 원문에서 먼저 확인하는 것이 순서입니다."],
    "takeaway": "사상 최고가와 시가총액 격차 축소 보도가 시장이 매기는 앤스로픽 위상의 "
                "변화에서 읽히는 의미입니다. 각 보도의 기준 시점과 비교 대상을 원문에서 "
                "확인한 뒤 판단에 반영하면 됩니다.",
    "sources": [{"url": it["url"]} for it in (FORBES, INVESTING, YAHOO, FOOL)],
}


def _snap(items):
    return {"items": list(items)}


# --- 1. 단위: _is_syndication_copy (경로 무관 제목 판정) ----------------------
ok("P50: 경로 달라도 제목 동일(9토큰)이면 복사본 — 야후가 모틀리풀 복사본",
   _is_syndication_copy(YAHOO, [FOOL]))
ok("P50: 순서 바꿔도 복사본 — 모틀리풀이 야후 복사본",
   _is_syndication_copy(FOOL, [YAHOO]))
ok("P50: 동일 경로·동일 제목은 여전히 복사본 (P49 유지)",
   _is_syndication_copy(AP_COPY, [AP_COPY]))
ok("P50: 제목 접두사만 같으면 복사본 아님 (로이터/AP, Jaccard 0.667)",
   not _is_syndication_copy(REUTERS, [AP_COPY]))
ok("P50: 짧은 동일 제목(4토큰)은 복사본 아님 — 우연 일치 방지",
   not _is_syndication_copy(
       _it("X", "Anthropic stock hits high", "https://a.example.com/x"),
       [_it("Y", "Anthropic stock hits high", "https://b.example.com/y")]))
ok("P50: 제목이 없으면 판정하지 않음 (fail-open)",
   not _is_syndication_copy(_it("X", "", YAHOO["url"]), [FOOL]))
ok("P50: 서로 다른 이야기는 복사본 아님",
   not _is_syndication_copy(FORBES, [INVESTING])
   and not _is_syndication_copy(INVESTING, [FORBES]))

# --- 2. 통합: LLM 1차 선택에 섞인 경로-무관 복사본 ----------------------------
snap = _snap([FORBES, INVESTING, YAHOO, FOOL])
out = attach_sources({"analysis": [dict(STOCK_ANALYSIS)]}, snap)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P50: 야후·모틀리풀 중 1건만 남음",
   sum(1 for u in (YAHOO["url"], FOOL["url"]) if u in urls) == 1)
ok("P50: 포브스·인베스팅닷컴은 유지", FORBES["url"] in urls
   and INVESTING["url"] in urls)
ok("P50: 최종 출처 3건 (12-04호 4건 → 실질 3건)", len(urls) == 3)

# --- 3. 통합: 보충(P17)이 복사본을 '교차보도'로 채우지 않음 ------------------
single = dict(STOCK_ANALYSIS, sources=[{"url": YAHOO["url"]}])
out2 = attach_sources({"analysis": [single]}, snap)
urls2 = [s["url"] for s in out2["analysis"][0]["sources"]]
ok("P50: 보충이 신디케이션 원문(모틀리풀)을 붙이지 않음",
   FOOL["url"] not in urls2)
# 참고: 이 픽스처에서 보충은 야후 1건으로 본문 주장을 이미 덮는다고 봐
# 다른 교차보도를 붙이지 않는다 — 구코드에서는 보충 후보 1순위였던
# 모틀리풀을 붙였고, 신코드에서는 그 후보가 복사본으로 걸러진다.

print(f"P50 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
