#!/usr/bin/env python3
"""P63 회귀 테스트: 출처-개체 대조.

2026-12-25~27호 무관 출처 사흘 연속 실측:
(1) KFC 재팬 분석에 솜포 유출 기사 — 첫 출처와 'japan·million' 공유만으로
    희귀 토큰 판정 통과.
(2) 마이넘버 분석에 일본 우체국은행 송금 침해 기사 — 'japan' 공유만으로
    통과했고 본문이 두 사건을 이어 붙였다.
(3) 오마하 랜섬웨어 분석에 MS CEO 기사 — 본문의 'ceo' 한 단어 겹침으로
    생존.
국가명·규모어·직함은 개체 식별 신호가 아니고, 후보 개체가 다른 출처·
분석 id와 전혀 겹치지 않으면 별개 사건으로 떼어낸다. 유일 출처가
어긋나면 SRC-ENTITY-001 hard 게이트로 재작성에 태운다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validate
from draft import _entity_disjoint, _shares_rare_token, _source_overlap, attach_sources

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


KFC = item("KFC Japan data breach puts up to 17.45 million app members "
           "details at risk", "https://a.news-site.test/kfc")
SOMPO = item("Japan's insurance giant Sompo breach exposes data of "
             "27 million customers", "https://b.news-site.test/sompo")
MYNA = item("Japan says personal data from My Number portal may have "
            "leaked", "https://c.news-site.test/myna")
POSTBANK = item("Japan Post Bank remittance breach 45,000 registered "
                "379 senders confirmed", "https://d.news-site.test/postbank")
OMAHA = item("Omaha Douglas County confirm ransomware attack hit "
             "network serving 638,000", "https://e.news-site.test/omaha")
FOOL = item("Microsoft CEO Satya Nadella just issued a bleak warning on "
            "the state of cybersecurity", "https://f.news-site.test/fool")

ok("솜포: japan·million 공유는 희귀 토큰 아님",
   not _shares_rare_token(SOMPO, KFC, {}, 200))
ok("우체국은행: japan 공유는 희귀 토큰 아님",
   not _shares_rare_token(POSTBANK, MYNA, {}, 200))

omaha_a = {"id": "omaha-ransomware", "title": "지자체 망 랜섬웨어",
           "bullets": [], "body": ["현지 CEO는 복구 중이라고 밝혔다."],
           "takeaway": ""}
ok("MS CEO 기사: ceo 겹침은 본문 겹침 아님",
   _source_overlap(omaha_a, FOOL) == 0)
ok("MS CEO 기사: 개체 어긋남", _entity_disjoint(omaha_a, FOOL, [OMAHA]))

kfc_a = {"id": "kfc-japan-breach", "title": "KFC 일본 유출",
         "bullets": [], "body": ["KFC 일본 앱 회원 정보가 노출됐다."],
         "takeaway": ""}
ok("솜포: 개체 어긋남", _entity_disjoint(kfc_a, SOMPO, [KFC]))

myna_a = {"id": "japan-mynumber", "title": "마이넘버 포털 유출 우려",
          "bullets": [],
          "body": ["관련 정보 일부가 일본 우체국 은행 계좌와 연결된 "
                   "사례도 언급됐다."],
          "takeaway": ""}
ok("우체국은행: 본문이 언급해도 개체 어긋남",
   _entity_disjoint(myna_a, POSTBANK, [MYNA]))

# 정상 교차보도는 유지된다
KFC2 = item("KFC Japan warns of data breach affecting up to 17.45 "
            "million customers", "https://g.news-site.test/kfc2")
ok("KFC 교차보도: 개체 겹침", not _entity_disjoint(kfc_a, KFC2, [KFC]))
ok("KFC 교차보도: 희귀 토큰 공유", _shares_rare_token(KFC2, KFC, {}, 200))

# attach_sources 통합: 무관 출처는 떼어내고 정상 출처는 남긴다
issue = {"analysis": [{
    "id": "kfc-japan-breach", "title": "KFC 일본 유출", "bullets": [],
    "body": ["KFC 일본 앱 회원 정보가 노출됐다."], "takeaway": "",
    "sources": [{"url": KFC["url"]}, {"url": SOMPO["url"]},
                {"url": KFC2["url"]}],
}]}
snap = {"items": [KFC, SOMPO, KFC2]}
attach_sources(issue, snap)
urls = [s["url"] for s in issue["analysis"][0]["sources"]]
ok("attach: 솜포 제거", SOMPO["url"] not in urls)
ok("attach: KFC 출처 2건 유지",
   KFC["url"] in urls and KFC2["url"] in urls)

# 유일 출처가 어긋나면 SRC-ENTITY-001
sole = {"analysis": [{
    "id": "kfc-japan-breach", "title": "KFC 일본 유출", "bullets": [],
    "body": ["KFC 일본 앱 회원 정보가 노출됐다."], "takeaway": "",
    "sources": [{"url": SOMPO["url"]}],
}]}
by_url = {validate.url_core(SOMPO["url"]): SOMPO}
ok("유일 출처 어긋남 검출",
   len(validate.src_entity_findings(sole, by_url)) == 1)

# 유일 출처가 맞으면 검출 없음 (본문 음차 + id 개체 유지)
sole_ok = {"analysis": [{
    "id": "minerva-model", "title": "미네르바 모델 공개", "bullets": [],
    "body": ["미네르바 모델이 공개됐다."], "takeaway": "",
    "sources": [{"url": "https://h.news-site.test/minerva"}],
}]}
by_url_ok = {validate.url_core("https://h.news-site.test/minerva"):
             item("Minerva model released",
                  "https://h.news-site.test/minerva")}
ok("음차 본문 + id 개체면 무검출",
   validate.src_entity_findings(sole_ok, by_url_ok) == [])

print(f"P63 source entity: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
