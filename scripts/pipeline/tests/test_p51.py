#!/usr/bin/env python3
"""P51 회귀 테스트: 제목 토큰에서 기능어·순수 숫자 제외.

배경 (2026-12-06호 실측): 발행본 분석 2건에 무관 출처가 1건씩 붙었다.
- 황 증언 분석[3]: Axios 암호화 기사('"The world is not ending": U.S.,
  AI labs coordinate to quell encryption fears')가 본문 인용구
  '(tone at the top)' 속 기능어 'the'와 겹쳐 _source_overlap=1로 살았다.
- 딥마인드 Lean 분석[5]: 야후 주식 기사('Got $10,000? 2 Unstoppable
  Growth Stocks...')가 '$10,000'의 '000'과 본문 '28,000건'의 '000'
  부분 문자열 겹침으로 _source_overlap=1로 살았다.
12-07호 초안에서도 울워스 기사가 같은 '000' 구멍으로 맨리프 분석에
섞였다. 기능어·숫자는 어떤 제목에도 나올 수 있어 식별 신호가 안 되므로,
_src_title_tokens에서 빼서 본문 겹침·희귀 토큰 판정이 회사·제품·인물명
같은 식별 토큰만으로 동작하게 한다.

픽스처 URL·제목은 발행본 그대로, 본문은 발행본 분석 원문이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _shares_rare_token, _source_overlap, _src_title_tokens, attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-12-05T10:00:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


# --- 실측 아이템 (2026-12-06호) ----------------------------------------------
TC_HUANG = _it(
    "TechCrunch AI", "Jensen Huang does not recall",
    "https://techcrunch.com/2026/12/05/jensen-huang-does-not-recall/")
EURONEWS_HUANG = _it(
    "euronews.com",
    "Are Nvidia's AI chips still reaching China? What Jensen Huang's admission shows",
    "https://www.euronews.com/2026/12/04/are-nvidias-ai-chips-still-reaching-china-what-jensen-huangs-admission-shows")
AXIOS_ENC = _it(
    "Anthropic GNews",
    '"The world is not ending": U.S., AI labs coordinate to quell encryption fears - Axios',
    "https://www.axios.com/2026/12/05/openai-anthropic-odni-ai-encryption-fears")
OFFICECHAI_LEAN = _it(
    "officechai.com",
    "DeepMind Releases AI-Generated Lean Formalizations of 28,000 Math Papers",
    "https://officechai.com/ai/google-deepmind-releases-ai-generated-lean-formalizations-of-nearly-28000-math-and-computer-science-papers/")
YAHOO_STOCK = _it(
    "Google News AI",
    "Got $10,000? 2 Unstoppable Growth Stocks Building the Artificial Intelligence (AI) Memory Supercycle. - Yahoo Finance",
    "https://finance.yahoo.com/markets/stocks/articles/got-10-000-2-unstoppable-123502856.html")

# --- 실측 아이템 (2026-12-07호 초안) ------------------------------------------
RTHK_MANULIFE = _it(
    "RTHK", "Manulife data breach may hit 75,000 individuals - 香港電台新聞網",
    "https://news.rthk.hk/rthk/en/component/k2/1880494-20261206.htm")
CLB_MANULIFE = _it(
    "China Labour Bulletin",
    "Manulife app breach may affect over 68,000 customers and 6,500 brokers - China L",
    "https://clb.org.hk/en/hong-kong/Manulife-app-breach-may-affect-over-68-000-customers-and-6-5-7474ab")
WOOLWORTHS = _it(
    "mlq.ai",
    "Hackers list data of 10.3 million Woolworths customers for up to $200,000 on dark web - ABC reports",
    "https://mlq.ai/news/hackers-list-data-of-103-million-woolworths-customers-for-up-to-200000-on-dark-web-abc-reports/")

HUANG_ANALYSIS = {
    "id": "nvidia-huang",
    "title": "4. 엔비디아 황, 폐쇄 의회 증언서 '기억 안 남' 138회…보고서도 지연",
    "bullets": ["황 CEO가 폐쇄 증언에서 '기억나지 않는다' 138번"],
    "body": ["엔비디아 젠승 황 최고경영자(CEO)가 미국 의회 폐쇄 증언에서 '기억나지 않는다'는 답변을 138번, "
             "'모른다'는 답변을 122번 했다는 집계가 테크크런치를 통해 알려졌습니다. 증언은 비공개로 진행된 것으로 "
             "알려져 있으며, 집계 자체는 보도 매체가 확보한 증언 기록을 바탕으로 합니다. 증언의 주제는 엔비디아 AI 칩이 "
             "수출 규제에도 중국에 흘러들어갔다는 의혹과 관련된 것으로 보도됐습니다. 회사의 난처함을 키운 것은 증언뿐 아니라 "
             "규제 대응 전반에 대한 관입니다.",
             "테크크런치의 후속 보도에 따르면, 회사는 지연 사유를 제출하며 경영진의 '톱의 분위기(tone at the top)', 즉 최고 "
             "경영자가 만드는 조직 문화에 문제가 있었다고 스스로 지적했습니다. 나아가 분기 보고서 제출을 규제 기관 마감까지 끝내지 "
             "못한 점도 AP 계열 매체에 보도돼, 조사가 재무 공시에까지 영향을 미치고 있습니다. 한편 INC Ransom이라는 랜섬웨어 그룹이 "
             "엔비디아 기밀 데이터 650GB를 훔쳤다고 주장했으나, 이는 범죄단의 일방적 주장으로 아직 확인되지 않았습니다.",
             "맥락을 보면, 이번 증언은 원래 칩 밀수 의혹을 잠재우려던 것이었는데 오히려 논란을 키웠다는 평가가 나옵니다. '기억 안 남' "
             "답변의 반복은 실제 기억 문제인지 증언 전략인지 밖에서 구분할 수 없다는 한계가 있고, 미확정 상태로 두는 것이 맞습니다. "
             "유로뉴스는 황의 시인이 무엇을 보여주는지를 짚으며 중국행 AI 칩 흐름이 여전히 열려 있다는 문제의식을 전했습니다. 조사와 공시 "
             "지연이 얼마나 길어질지, 이번 분기 보고서가 언제 제출되는지가 다음 관전 지점이며, 그 전까지 회사 측 수치와 주장은 모두 "
             "미확정으로 다뤄야 합니다."],
    "takeaway": "증언 전략인지 기억 문제인지 밖에서 구분할 수 없다는 점이 핵심입니다.",
    "sources": [{"url": TC_HUANG["url"]}, {"url": EURONEWS_HUANG["url"]},
                {"url": AXIOS_ENC["url"]}],
}

LEAN_ANALYSIS = {
    "id": "deepmind-lean",
    "title": "6. 딥마인드, 수학·컴퓨터과학 논문 약 2만 8,000건의 Lean 형식화 공개",
    "bullets": ["딥마인드가 논문 28,000건을 Lean 형식 언어로 변환해 공개"],
    "body": ["구글 딥마인드가 수학과 컴퓨터과학 논문 약 28,000건을 Lean 형식 언어로 변환한 결과물을 공개했습니다. Lean은 사람이 쓴 "
             "수학 증명을 컴퓨터가 한 줄 한 줄 검증할 수 있게 바꾸는 프로그래밍 언어로, 형식 검증 분야의 대표 도구로 쓰입니다. 논문을 "
             "Lean으로 옮기면 증명의 빈틈을 기계가 찾아줄 수 있어, 수학 연구의 신뢰성을 올리는 기반 기술로 꼽힙니다. 이번 공개는 그 "
             "변환 작업을 AI가 대규모로 수행했다는 점에서 눈에 띕니다.",
             "공개 규모는 딥마인드가 발표한 값으로, 논문 묶음은 수학과 컴퓨터과학 분야로 한정됐습니다. AI가 만든 형식화가 원 논문의 증명 "
             "전체를 오류 없이 옮겼는지는 별도의 검증을 거쳐야 하며, 공개 시점에는 그 통과율이나 오류율 같은 지표가 함께 발표되지 않았습니다. "
             "다만 형식화 결과물이 공개 창고 형태로 풀려났기 때문에, 외부 연구자가 품질을 직접 검사할 수 있는 상태입니다. 이는 회사 발표 "
             "수치와 커뮤니티 검증이 앞으로 갈리는 지점입니다.",
             "배경에는 AI 수학 연구가 증명을 찾는 단계를 넘어, 증명을 검증하고 정리하는 단계로 확장되어 온 흐름이 있습니다. 사람이 논문을 "
             "Lean으로 옮기는 일은 오래 걸리는 수작업이었기 때문에, AI가 이를 대량 처리하면 형식 검증 자료의 양이 급히 불어날 수 있습니다. "
             "다만 변환 품질이 낮으면 형식화된 증명의 쓸모가 제한될 수 있어, 이번 자료가 실제 연구에 얼마나 도움이 되는지는 앞으로 쓰인 "
             "사례로 판단해야 합니다. 교육·연구 현장에서는 이 자료를 증명 학습용 재료로 쓰는 실험도 가능해 보입니다."],
    "takeaway": "변환 품질이 낮으면 쓸모가 제한될 수 있어 쓰인 사례로 판단해야 합니다.",
    "sources": [{"url": OFFICECHAI_LEAN["url"]}, {"url": YAHOO_STOCK["url"]}],
}

MANULIFE_ANALYSIS = {
    "id": "manulife-breach",
    "title": "4. 맨리프 데이터 유출, 최대 7만 5,000명",
    "bullets": ["맨리프 유출로 최대 7만 5,000명 영향 가능"],
    "body": ["보험사 맨리프의 데이터 유출로 최대 7만 5,000명이 영향을 받을 수 있다는 보도가 나왔습니다. 현지 매체가 전한 이 수치는 아직 "
             "확정된 피해 인원이 아니라 조사 과정에서 나온 가능 규모입니다. 유출된 정보의 종류와 침입 경로에 관한 세부 내용은 이번 보도에서 "
             "확인되지 않았습니다.",
             "보험사 데이터는 계약, 건강 알림, 지급 기록 등을 담고 있어 유출 시 개인에게 노출되는 폭이 넓습니다. 매체 보도는 영향 인원 "
             "추정치를 제시했지만, 그 수치를 잰 기준이 되는 명단이나 기간은 공개되지 않았습니다. 회사의 공식 발표와 매체 보도 사이에 아직 "
             "확인되지 않은 간극이 있다는 점은 감안해야 합니다.",
             "같은 날 호주와 홍콩에서도 의료·리테일 데이터 유출이 보도되며, 아시아·태평양 지역의 개인정보 사고가 하루에 여러 건 겹친 "
             "형국입니다. 보험 데이터는 유출 이후 피싱과 보험 사기에 쓰일 위험이 있어, 2차 피해 대응이 초기 대응만큼 중요해지는 이유입니다. "
             "맨리프와 계약이 있는 조직은 고지 대상 명단 확정 소식을 기준 삼아 대응 범위를 잡으면 됩니다."],
    "takeaway": "2차 피해 대응이 초기 대응만큼 중요해지는 이유입니다.",
    "sources": [{"url": RTHK_MANULIFE["url"]}, {"url": CLB_MANULIFE["url"]},
                {"url": WOOLWORTHS["url"]}],
}


def _snap_with_fillers(core):
    """df 임계(max(3, 5%))가 11~12가 되게 서로 겹치지 않는 채움 아이템을 덧붙인다."""
    items = list(core)
    for i in range(230):
        items.append(_it(f"Filler {i}", f"Unique filler headline number {i} about topic{i}",
                         f"https://example.org/filler-{i}"))
    return {"items": items}


# --- 1. 단위: 토큰 집합에서 노이즈 제외 ----------------------------------------
ok("P51: 'the'·'not'은 핵심 토큰이 아님",
   "the" not in _src_title_tokens(AXIOS_ENC["title"])
   and "not" not in _src_title_tokens(TC_HUANG["title"]))
ok("P51: 순수 0뿐인 숫자 토큰('000')은 핵심 토큰이 아님",
   "000" not in _src_title_tokens(YAHOO_STOCK["title"])
   and "000" not in _src_title_tokens(WOOLWORTHS["title"]))
ok("P51: 실제 숫자('100'·'121')는 식별 토큰으로 남음",
   "100" in _src_title_tokens(
       "Anthropic Stock Will Join the Nasdaq 100 Early—and There's More Good News")
   and "121" in _src_title_tokens("Is Anthropic Stock a Buy at $121?"))
ok("P51: 식별 토큰은 남음 (huang·lean·manulife·woolworths)",
   "huang" in _src_title_tokens(TC_HUANG["title"])
   and "lean" in _src_title_tokens(OFFICECHAI_LEAN["title"])
   and "manulife" in _src_title_tokens(RTHK_MANULIFE["title"])
   and "woolworths" in _src_title_tokens(WOOLWORTHS["title"]))

# --- 2. 단위: 본문 겹침 — 무관 출처는 0, 맞는 출처는 유지 ----------------------
# 실측 df 근사 (12-06호 스냅샷 303건 기준): the 79건, not 12건, 000 11건.
DF = {"jensen": 2, "huang": 3, "the": 79, "not": 12, "000": 11,
      "lean": 1, "deepmind": 2, "manulife": 2, "woolworths": 1,
      "data": 40, "breach": 25}
ok("P51: Axios 암호화 기사 본문 겹침 0 ('the' 구멍 막힘)",
   _source_overlap(HUANG_ANALYSIS, AXIOS_ENC) == 0)
ok("P51: 야후 주식 기사 본문 겹침 0 ('000' 구멍 막힘)",
   _source_overlap(LEAN_ANALYSIS, YAHOO_STOCK) == 0)
ok("P51: 울워스 기사 본문 겹침 0 ('000' 구멍 막힘)",
   _source_overlap(MANULIFE_ANALYSIS, WOOLWORTHS) == 0)
ok("P51: 맞는 출처 겹침 유지 (Lean 기사는 'lean'으로 겹침)",
   _source_overlap(LEAN_ANALYSIS, OFFICECHAI_LEAN) >= 1)
ok("P51: 희귀 토큰 — Axios는 첫 출처와 식별 토큰 공유 없음",
   not _shares_rare_token(AXIOS_ENC, TC_HUANG, DF, 303))
ok("P51: 희귀 토큰 — 야후 주식 기사는 첫 출처와 식별 토큰 공유 없음",
   not _shares_rare_token(YAHOO_STOCK, OFFICECHAI_LEAN, DF, 303))
ok("P51: 희귀 토큰 — 울워스 기사는 첫 출처와 식별 토큰 공유 없음",
   not _shares_rare_token(WOOLWORTHS, RTHK_MANULIFE, DF, 292))
ok("P51: 희귀 토큰 — 유로뉴스 황 기사는 jensen·huang 공유로 유지",
   _shares_rare_token(EURONEWS_HUANG, TC_HUANG, DF, 303))
ok("P51: 희귀 토큰 — 두 번째 맨리프 기사는 manulife 공유로 유지",
   _shares_rare_token(CLB_MANULIFE, RTHK_MANULIFE, DF, 292))

# --- 3. 통합: attach_sources가 무관 출처 3건 전부 제거 -------------------------
snap_huang = _snap_with_fillers([TC_HUANG, EURONEWS_HUANG, AXIOS_ENC])
out = attach_sources({"analysis": [dict(HUANG_ANALYSIS)]}, snap_huang)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P51: 황 증언 분석에서 Axios 암호화 기사 제거",
   AXIOS_ENC["url"] not in urls)
ok("P51: 황 증언 분석에 테크크런치·유로뉴스 유지",
   TC_HUANG["url"] in urls and EURONEWS_HUANG["url"] in urls)
ok("P51: 황 증언 분석 최종 출처 2건", len(urls) == 2)

snap_lean = _snap_with_fillers([OFFICECHAI_LEAN, YAHOO_STOCK])
out = attach_sources({"analysis": [dict(LEAN_ANALYSIS)]}, snap_lean)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P51: 딥마인드 분석에서 야후 주식 기사 제거",
   YAHOO_STOCK["url"] not in urls)
ok("P51: 딥마인드 분석에 오피스차이 유지",
   OFFICECHAI_LEAN["url"] in urls)
ok("P51: 딥마인드 분석 최종 출처 1건 (무관 출처를 채우지 않음)",
   len(urls) == 1)

snap_manu = _snap_with_fillers([RTHK_MANULIFE, CLB_MANULIFE, WOOLWORTHS])
out = attach_sources({"analysis": [dict(MANULIFE_ANALYSIS)]}, snap_manu)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P51: 맨리프 분석에서 울워스 기사 제거",
   WOOLWORTHS["url"] not in urls)
ok("P51: 맨리프 분석에 RTHK·CLB 두 건 유지",
   RTHK_MANULIFE["url"] in urls and CLB_MANULIFE["url"] in urls)
ok("P51: 맨리프 분석 최종 출처 2건", len(urls) == 2)

# --- 3b. 비회귀: 12-05호 안스로픽 주식 분석 — '100'은 식별 숫자 --------------
# 배런스·나스닥 기사는 본문 '나스닥 100'과의 '100' 겹침으로 붙은 정상
# 출처다. 숫자 토큰을 전부 빼면(초안) 이 2건이 떨어지고 보충이 다른
# 이야기를 끌어와 4건 중 2건이 바뀌었다. 0뿐인 토큰만 빼면 유지된다.
YAHOO_BUY = _it(
    "Yahoo Finance", "Is Anthropic Stock a Buy at $121? - Yahoo Finance",
    "https://finance.yahoo.com/markets/stocks/articles/anthropic-stock-buy-121-185101")
YAHOO_JOIN = _it(
    "Yahoo Finance", "Anthropic stock to join Nasdaq-100 on Dec. 21 - Yahoo Finance",
    "https://finance.yahoo.com/markets/article/anthropic-stock-to-join-nasdaq-100-on-")
BARRONS_JOIN = _it(
    "Barron's",
    "Anthropic Stock Will Join the Nasdaq 100 Early—and There's More Good News - Barron's",
    "https://www.barrons.com/articles/anthropic-stock-nasdaq-100-1fed5592")
NASDAQ_JOIN = _it(
    "Nasdaq",
    "Anthropic Is Set to Join the Nasdaq-100. Here's What It Means for the Stock. - Nasdaq",
    "https://www.nasdaq.com/articles/anthropic-set-join-nasdaq-100-heres-what-it-means-stock")
STOCK_ANALYSIS = {
    "id": "anthropic-stock-high",
    "title": "121달러 안스로픽, 나스닥 100 조기 편입 소식 속 하락",
    "bullets": ["안스로픽 주가 121달러 매수 여부 기사 게시"],
    "body": ["안스로픽 주가가 121달러를 놓고 매수 여부를 묻는 기사가 야후 파이낸스에 게시됐고, 같은 날 장중 하락세를 짚는 투자 매체 "
             "보도가 이어졌습니다. 야후 파이낸스와 배런스는 안스로픽 주식이 나스닥 100에 12월 21일 편입되며 일정이 예정보다 앞당겨졌다는 "
             "소식을 전했습니다. 나스닥 100은 미국 나스닥 시장의 대형 주가 지수로, 이 편입은 지수 추종 상품을 통한 수요 변화로 이어지기 "
             "쉽습니다. 편입 확정과 주가 흔들림이 같은 주말에 겹쳐 보도된 형국입니다.",
             "주가 수치를 보면, 121달러라는 값은 매체가 매수 검토 기준선으로 제시한 것이고, 하락세는 장중 흐름을 보도한 다른 매체의 "
             "관찰입니다. 두 보도가 같은 날 나왔지만 각각 다른 질문을 다루고 있어, 하나의 결론으로 합치기는 어렵습니다. 편입일인 12월 "
             "21일은 매체들이 보도한 확정 일정이지만, 그날 주가가 어떻게 움직일지는 예측 범위 밖의 미확정 사항입니다. 투자 판단은 이 세 "
             "갈래 정보를 분리해 읽는 데서 시작합니다.",
             "배경을 보면, 안스로픽은 AI 모델 사업 확장과 자본 시장 진입이라는 흐름 위에 있고, 나스닥 100 편입은 그 다음 단계로 읽힙니다. "
             "다만 주가 논의가 늘어난 시점에 하락 보도가 나왔다는 건, 기대와 조정이 함께 오가는 국면임을 보여줍니다. 편입은 지수 수요라는 "
             "숫자로 환산되지 않는 불확실 요소를 포함하고, 지금 보도는 단편적 관찰이라는 한계가 있습니다. 개인 투자자는 편입일 전후 거래량 "
             "변화와 매체별 수치 출처를 분리해 확인해 두는 편이 혼란을 줄입니다."],
    "takeaway": "투자 판단은 세 갈래 정보를 분리해 읽는 데서 시작합니다.",
    "sources": [{"url": YAHOO_BUY["url"]}, {"url": YAHOO_JOIN["url"]},
                {"url": BARRONS_JOIN["url"]}, {"url": NASDAQ_JOIN["url"]}],
}
ok("P51 비회귀: 배런스 기사는 '100' 겹침으로 유지",
   _source_overlap(STOCK_ANALYSIS, BARRONS_JOIN) >= 1)
ok("P51 비회귀: 나스닥 기사는 '100' 겹침으로 유지",
   _source_overlap(STOCK_ANALYSIS, NASDAQ_JOIN) >= 1)
snap_stock = _snap_with_fillers(
    [YAHOO_BUY, YAHOO_JOIN, BARRONS_JOIN, NASDAQ_JOIN])
out = attach_sources({"analysis": [dict(STOCK_ANALYSIS)]}, snap_stock)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P51 비회귀: 안스로픽 주식 분석 출처 4건 전부 유지",
   len(urls) == 4 and BARRONS_JOIN["url"] in urls
   and NASDAQ_JOIN["url"] in urls)

# --- 4. 비회귀: P16b 미네르바 케이스 (P48과 동일) ------------------------------
SNAP_MINERVA = [
    _it("The Next Web",
        "Nvidia launches Minerva to catch failing parts in giant AI data centers",
        "https://thenextweb.com/minerva"),
    _it("NVIDIA Blog", "Kazakhstan Expands Compute for Its AI Future",
        "https://blogs.nvidia.com/kazakhstan"),
    _it("TechCrunch AI",
        "Nvidia Minerva brings predictive maintenance to AI factories",
        "https://techcrunch.com/minerva2"),
]
MINERVA_ANALYSIS = {
    "id": "minerva",
    "title": "부품 단위 장애 예측, GPU 규모가 커질수록 커지는 운영 문제",
    "bullets": ["엔비디아가 미네르바를 공개했다"],
    "body": ["엔비디아의 미네르바는 부품 장애를 미리 예측하는 도구다. "
             "대규모 데이터센터에서 운영 부담을 줄이는 것이 목적이다."],
    "takeaway": "장애 예측이 중요해진 점이 핵심입니다. 운영 방식을 확인하면 됩니다.",
    "sources": [{"url": "https://thenextweb.com/minerva"},
                {"url": "https://blogs.nvidia.com/kazakhstan"},
                {"url": "https://techcrunch.com/minerva2"}],
}
out_m = attach_sources({"analysis": [dict(MINERVA_ANALYSIS)]},
                       {"items": SNAP_MINERVA})
urls_m = [s["url"] for s in out_m["analysis"][0]["sources"]]
ok("P51 비회귀: 미네르바 같은 이야기 두 번째 출처 유지",
   "https://techcrunch.com/minerva2" in urls_m)
ok("P51 비회귀: 미네르바 무관 출처(카자흐스탄) 제거 유지",
   "https://blogs.nvidia.com/kazakhstan" not in urls_m)

print(f"P51 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
