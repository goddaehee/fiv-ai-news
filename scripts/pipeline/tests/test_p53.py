#!/usr/bin/env python3
"""P53 회귀 테스트: 취약점 일반 약어(RCE 등)만 겹치는 출처 누수 차단.

배경 (2026-12-12호 실측 — 지표는 전부 기준 안이었으나 실질 출처 부풀림):
- ms-iis-patch 분석 출처 3개 중 1개가 Citrix NetScaler 패치 기사였다.
  제목 'Citrix Patches Six Critical NetScaler Flaws That Could Allow RCE
  and Authentication Bypass'의 토큰 중 본문과 겹치는 것은 'RCE' 하나뿐인데,
  _source_overlap·_source_overlap_specific이 이를 식별 겹침 1로 세어
  1차 선택 필터(P16)와 보충 게이트(P52)를 모두 통과했다.
- RCE·XSS·CVE·CVSS 같은 취약점 종류 약어와 zero-day·authentication
  bypass 같은 일반어는 어떤 보안 기사에도 나올 수 있어 식별 신호가 아니다.
  회사명 겹침은 P52 결정대로 1차 선택에서 유지한다 (theblock 사례).

수정 (draft.py·validate.py):
(a) 일반 토큰 집합(_GENERIC_TOPIC_TOKENS = _SIG_STOPLIST에서 회사명 제외
    + 취약점 약어·일반어)을 _source_overlap에서 제외한다.
(b) 같은 집합을 _RARE_STOPLIST에도 넣어 희귀 토큰·식별 겹침 판정에서 뺀다.
(c) validate SRC-TOPIC/SRC-ORPHAN의 제목 토큰에서도 같은 일반어를 뺀다.

픽스처 제목·URL은 12-12호 실제 출처 그대로이다 (Citrix 제목은 라이브
페이지에서 확인). 분석 본문은 발행본 ms-iis-patch 원문의 핵심 문장이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import (
    _shares_rare_token,
    _source_overlap,
    _source_overlap_specific,
    _title_df,
    attach_sources,
)
import validate

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-12-11T10:00:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


IIS_THN = _it(
    "The Hacker News",
    # 슬러그 재구성 (제목 직접 확인 불가 — BleepingComputer 제목과
    # 신디케이션 복사본으로 오판되지 않게 실제 문구와 다르게 둠)
    "Microsoft Issues Out-of-Band Fix for IIS Zero-Day Under "
    "Active Exploitation",
    "https://thehackernews.com/2026/12/microsoft-releases-emergency-patch-for.html")
IIS_BC = _it(
    "BleepingComputer",
    "Microsoft Releases Emergency Patch for New IIS Zero-Day "
    "Exploited in Attacks",
    "https://www.bleepingcomputer.com/news/security/microsoft-releases-emergency-patch-for-new-iis-zero-day-exploited-in-attacks/")
CITRIX = _it(
    "The Hacker News",
    "Citrix Patches Six Critical NetScaler Flaws That Could Allow RCE "
    "and Authentication Bypass",
    "https://thehackernews.com/2026/12/citrix-patches-six-critical-netscaler.html")
GENERIC_ONLY = _it(
    "ExampleSec",
    "Critical RCE Flaw Allows Authentication Bypass, CVE and CVSS "
    "Details Published",
    "https://example.org/critical-rce-flaw/")

CORE = [IIS_THN, IIS_BC, CITRIX, GENERIC_ONLY]
_items = list(CORE)
for i in range(234 - len(CORE)):
    _items.append(_it(f"Filler {i}",
                      f"Unique filler headline number {i} about topic{i}",
                      f"https://example.org/filler-{i}"))
SNAP = {"items": _items}
DF, N_SNAP = _title_df(SNAP)

# 발행본 12-12호 ms-iis-patch 핵심 문장 (RCE·CVE·CVSS·IIS 포함)
IIS_ANALYSIS = {
    "id": "ms-iis-patch",
    "title": "2. MS, IIS 제로데이 긴급 패치 — 위험도 8.1점",
    "bullets": ["CVE-2026-105519, 원격 코드 실행 유형의 취약점",
                "ASP.NET 폼 인증을 쓰는 애플리케이션이 성립 조건"],
    "body": ["마이크로소프트가 웹 서버 소프트웨어인 IIS의 치명적 취약점에 "
             "대해 긴급 보안 업데이트를 배포했습니다. 취약점 번호는 "
             "CVE-2026-105519이고 위험도 점수인 CVSS는 8.1점입니다. "
             "원격 코드 실행(RCE) 유형입니다."],
    "takeaway": "IIS 담당자는 긴급 업데이트를 적용하면 됩니다.",
    "sources": [{"url": IIS_THN["url"]}, {"url": IIS_BC["url"]},
                {"url": CITRIX["url"]}],
}

# --- 1. 단위: 일반 약어만 겹치면 겹침 0 ---------------------------------------
ok("P53: Citrix 기사는 RCE만 겹쳐 본문 겹침 0",
   _source_overlap(IIS_ANALYSIS, CITRIX) == 0)
ok("P53: Citrix 기사의 식별 토큰 겹침도 0",
   _source_overlap_specific(IIS_ANALYSIS, CITRIX) == 0)
ok("P53: Citrix 기사는 첫 출처와 희귀 토큰을 공유하지 않음",
   not _shares_rare_token(CITRIX, IIS_THN, DF, N_SNAP))
ok("P53: 일반어만으로 된 제목은 겹침 0 (판정 불가로 살리지 않음)",
   _source_overlap(IIS_ANALYSIS, GENERIC_ONLY) == 0)

# --- 2. 비회귀: 같은 이야기 출처는 유지 ---------------------------------------
ok("P53 비회귀: IIS 기사 자체는 본문 겹침이 있음",
   _source_overlap(IIS_ANALYSIS, IIS_THN) >= 1)
ok("P53 비회귀: IIS 기사의 식별 토큰 겹침이 있음 (iis)",
   _source_overlap_specific(IIS_ANALYSIS, IIS_THN) >= 1)
ok("P53 비회귀: 같은 이야기 두 번째 보도는 희귀 토큰 공유",
   _shares_rare_token(IIS_BC, IIS_THN, DF, N_SNAP))

# 회사명만 겹치는 같은 이야기 출처는 1차 선택에서 유지 (P52 결정 유지)
CRYPTO_ANALYSIS = {
    "id": "openai-anthropic-crypto",
    "title": "2. OpenAI·Anthropic, AI가 찾은 암호 취약점 확인",
    "bullets": ["OpenAI와 Anthropic이 암호 취약성을 확인했습니다."],
    "body": ["OpenAI와 Anthropic이 AI로 발견한 암호학적 취약점을 "
             "확인했다고 밝혔다는 보도가 나왔습니다."],
    "takeaway": "보안 담당자는 곡선 방식 목록을 정리하면 됩니다.",
    "sources": [],
}
THEBLOCK = _it(
    "The Block",
    "Anthropic, OpenAI Confirm Weakness in Elliptic Curve "
    "Cryptography, NYT Reports",
    "https://www.theblock.co/news/web3/2026-12-08-anthropic-openai-weakness-elliptic-curve-cryptography-nyt-451185")
ok("P53 비회귀: 회사명 겹침은 본문 겹침으로 유지",
   _source_overlap(CRYPTO_ANALYSIS, THEBLOCK) >= 1)

# --- 3. 통합: 1차 선택에 섞인 Citrix 출처 제거, 보충으로 되붙지 않음 ----------
out = attach_sources({"analysis": [dict(IIS_ANALYSIS)]}, SNAP)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P53: 1차 선택의 Citrix 출처 제거", CITRIX["url"] not in urls)
ok("P53: IIS 출처 2건 유지",
   IIS_THN["url"] in urls and IIS_BC["url"] in urls)
ok("P53: 보충이 일반어 출처를 다시 붙이지 않음",
   GENERIC_ONLY["url"] not in urls and len(urls) == 2)

# --- 4. 통합: 보충이 Citrix를 붙이지 않음 --------------------------------------
one = dict(IIS_ANALYSIS, sources=[{"url": IIS_THN["url"]}])
out2 = attach_sources({"analysis": [one]}, SNAP)
urls2 = [s["url"] for s in out2["analysis"][0]["sources"]]
ok("P53: 보충이 Citrix 기사를 붙이지 않음", CITRIX["url"] not in urls2)

# --- 5. validate SRC-TOPIC도 같은 기준으로 Citrix를 잡음 -----------------------
by_url = {validate.url_core(it["url"]): it for it in CORE}
findings = validate.src_topic_findings({"analysis": [IIS_ANALYSIS]}, by_url)
flagged = [f["title"] for f in findings]
ok("P53: SRC-TOPIC이 Citrix 출처를 무관 의심으로 표시",
   any("Citrix" in t for t in flagged))
ok("P53 비회귀: SRC-TOPIC이 IIS 출처는 표시하지 않음",
   not any("IIS" in t for t in flagged))

print(f"test_p53: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
