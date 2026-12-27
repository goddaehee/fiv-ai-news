#!/usr/bin/env python3
"""P62 회귀 테스트: 사건 일반 동사 변형이 희귀 토큰 판정을 통과하는 구멍.

2026-12-26호 실측: KFC 일본 유출 분석에 스위스 철도 자회사 유출
기사(aa.com.tr)가 출처로 붙었다. 첫 출처 제목 "KFC Japan warns of
data breach affecting up to 17.45 million customers"와 스위스 기사
제목 "Swiss railway subsidiary hit by data breach affecting 31,000
customers"가 공유하는 토큰은 data·breach·affecting·customers뿐인데,
data·customers는 _RARE_STOPLIST에, breach는 _GENERIC_TOPIC_TOKENS에
있지만 affecting은 어느 쪽에도 없어 희귀 토큰 공유로 판정됐다.
affected는 이미 목록에 있었고 affecting/affects 변형만 빠져 있었다.
같은 종류의 사건을 다룬 다른 이야기는 이런 동사를 공유하므로
식별 신호가 아니다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _shares_rare_token

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


KFC = {"title": "KFC Japan warns of data breach affecting up to "
                "17.45 million customers"}
SWISS = {"title": "Swiss railway subsidiary hit by data breach "
                  "affecting 31,000 customers"}
ok("스위스 철도 기사 무관 판정",
   not _shares_rare_token(SWISS, KFC, {}, 200))

# 같은 이야기의 다른 매체 보도는 식별 토큰(KFC·Japan)을 공유하므로 유지
KFC2 = {"title": "KFC Japan data breach may expose millions of app users"}
ok("같은 이야기 교차보도 유지",
   _shares_rare_token(KFC2, KFC, {}, 200))

# affects 변형도 같은 구멍
OTHER = {"title": "Railway breach affects thousands of customers"}
FIRST = {"title": "KFC breach affects millions of customers"}
ok("affects 변형 무관 판정",
   not _shares_rare_token(OTHER, FIRST, {}, 200))

# exposing/compromising 변형도 사건 일반 동사
OTHER2 = {"title": "Hospital hack exposing patient records"}
FIRST2 = {"title": "KFC hack exposing customer records"}
ok("exposing 변형 무관 판정",
   not _shares_rare_token(OTHER2, FIRST2, {}, 200))

print(f"P62 affecting rare token: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
