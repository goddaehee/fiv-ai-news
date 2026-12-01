#!/usr/bin/env python3
"""P48 회귀 테스트: 희귀 토큰 판정에서 보도 동사·사건 일반어 제외.

배경 (2026-11-30호 실측): 칼리지보드 분석의 출처 4개 중 3개가
룬스케이프(Jagex) 침해 기사였다. 제목 토큰 겹침은 0으로 필터가
무관함을 잡았는데도, 첫 출처와 'confirms·data·breach·password'를
공유한다는 이유로 희귀 토큰 판정(_shares_rare_token)을 통과해
살아남았다. 같은 종류의 사건(유출·비밀번호 변경)을 다룬 다른
이야기는 이런 일반어를 공유하므로, 식별 토큰(회사·제품명)만
희귀 신호로 남긴다.

픽스처 제목·URL은 11-30호 실제 수집 아이템 그대로, 본문은
발행본 칼리지보드 분석 원문이다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from draft import _shares_rare_token, _source_overlap, attach_sources

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-11-29T10:00:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


# --- 실측 아이템 (2026-11-30호) ----------------------------------------------
CB_FIRST = _it(
    "BleepingComputer",
    "College Board Confirms Data Breach After Unauthorized Password Changes",
    "https://www.bleepingcomputer.com/news/security/college-board-confirms-data-breach-after-unauthorized-password-changes/")
JAGEX = [
    _it("Google News Security",
        "Jagex Confirms RuneScape Data Breach, Urges Password Reset",
        "https://www.gamereactor.eu/runescape-data-breach-jagex-password-change/"),
    _it("Google News Security",
        "Runescape developer Jagex confirms data breach, urges password reset",
        "https://mezha.net/eng/news/mezha-75fbece41b32289fe0466e38_jagex_confirms_runescape/"),
    _it("Google News Security",
        "RuneScape Developer Jagex Confirms Data Breach, Urges Password Reset",
        "https://dosyahaber.com/post/runescape-developer-jagex-confirms-data-breach-urges-password-reset-17537384585941"),
]
# 같은 이야기 두 번째 보도 (긍정 대조군 — 회사명 공유)
CB_SECOND = _it(
    "SecurityWeek",
    "College Board says student data exposed in breach",
    "https://www.securityweek.com/college-board-breach-student-data/")

# 발행본 칼리지보드 분석 원문 (본문 3단 그대로)
CB_ANALYSIS = {
    "id": "college-board-breach",
    "title": "1. 칼리지보드, 계정 등록·재정 지원 시스템 침해 확인",
    "bullets": ["추수감사절 학생 비밀번호 무단 변경 신고로 시작",
                "침해 범위는 계정 등록과 재정 지원 신청 시스템",
                "재정 지원 서비스가 일시 중단된 여파도 보도"],
    "body": ["칼리지보드가 데이터 유출을 겪었음을 공식 확인했습니다. 미국 대학 입시와 "
             "장학금 심사를 맡는 이 기관은 학생들이 추수감사절에 자신이 바꾸지 않은 "
             "비밀번호 변경 통지를 받았다고 신고하면서 문제가 드러났다고 밝혔습니다. "
             "조사 결과 침입자가 계정 등록 시스템과 재정 지원 신청 시스템에 접근했고, "
             "이 과정에서 이용자 데이터가 노출된 것으로 확인됐다고 회사 측은 전했습니다. "
             "재정 지원 관련 서비스도 침해 여파로 흔들린 것으로 보도됐습니다.",
             "이번 확인은 학생들이 먼저 이상을 알린 뒤에 이루어졌다는 점이 특징입니다. "
             "칼리지보드가 먼저 이상 징후를 탐지해 공지한 것이 아니라, 명절 연휴 동안 "
             "쏟아진 비밀번호 무단 변경 신고가 계기가 되었습니다. 침해 경로와 유출된 "
             "데이터 항목의 구체적 범위는 아직 회사 발표로만 확인되며, 연휴 기간 대응이 "
             "늦어진 점은 이용자 쪽 불만으로 이어질 수 있습니다.",
             "유출 규모를 나타내는 구체적 수치는 아직 공개되지 않았고, 외부 독립 분석 "
             "결과도 이번 보도 시점에는 확인되지 않았습니다. 계정 등록 시스템에는 "
             "이름·생년월일·연락처 같은 기본 정보가 담겨 있으므로, 이를 다른 서비스 "
             "비밀번호 재사용에 써온 학생은 추가 피해 위험이 있습니다. 입시를 앞둔 "
             "학생이라면 비밀번호를 바꾸고 이중 확인 절차를 켜는 조치부터 진행하는 것이 "
             "순서입니다. 재정 지원 신청 마감을 앞둔 학생은 서비스 복구 상태와 신청 기록 "
             "이상 여부도 함께 살펴야 합니다."],
    "takeaway": "이용자 신고가 침해 확인의 출발점이었다는 사실이 대면 서비스의 탐지 "
                "구조가 늦었다는 점에서 달라진 지점입니다. 입시생·학부모는 비밀번호와 "
                "이중 확인, 재정 지원 신청 기록의 이상 여부부터 확인하면 됩니다.",
    "sources": [{"url": CB_FIRST["url"]}]
                + [{"url": j["url"]} for j in JAGEX],
}


def _snap_with_fillers(core):
    """11-30호 스냅샷 규모(234건) 재현: df 임계(max(3, 5%))가 11이 되게
    서로 겹치지 않는 채움 아이템을 덧붙인다."""
    items = list(core)
    for i in range(230):
        items.append(_it(f"Filler {i}", f"Unique filler headline number {i} about topic{i}",
                         f"https://example.org/filler-{i}"))
    return {"items": items}


# --- 1. 단위: 희귀 토큰 판정 ---------------------------------------------------
# 실측 df 근사 (11-30호 스냅샷 234건 기준): password 4건, confirms 6건,
# data/breach 수십 건, jagex/runescape/college/board 각 2~3건.
DF = {"password": 4, "confirms": 6, "data": 40, "breach": 25,
      "jagex": 3, "runescape": 3, "college": 2, "board": 2,
      "student": 5, "exposed": 8}
ok("본문 겹침 0 확인 (필터가 무관을 잡는 전제)",
   all(_source_overlap(CB_ANALYSIS, j) == 0 for j in JAGEX))
ok("P48: 룬스케이프 기사는 일반어만 공유해 희귀 토큰 아님",
   not any(_shares_rare_token(j, CB_FIRST, DF, 234) for j in JAGEX))
ok("P48: 같은 이야기 두 번째 보도는 회사명 공유로 희귀 토큰 유지",
   _shares_rare_token(CB_SECOND, CB_FIRST, DF, 234))

# --- 2. 통합: LLM 1차 선택에 섞인 무관 출처 제거 (P16 필터) -------------------
snap = _snap_with_fillers([CB_FIRST] + JAGEX + [CB_SECOND])
out = attach_sources({"analysis": [dict(CB_ANALYSIS)]}, snap)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P48: 1차 선택의 룬스케이프 출처 3건 전부 제거",
   not any(j["url"] in urls for j in JAGEX))
ok("P48: 첫 출처(BleepingComputer) 유지",
   CB_FIRST["url"] in urls)

# --- 3. 통합: 스토리 그룹이 합쳐져도 보충이 무관 출처를 안 붙임 (P17) --------
# 출처 1개로 진입하면 보충 풀이 같은 스토리 그룹(칼리지보드+룬스케이프
# Jaccard 0.33으로 합쳐짐)에서 후보를 찾는다.
single = dict(CB_ANALYSIS, sources=[{"url": CB_FIRST["url"]}])
out2 = attach_sources({"analysis": [single]}, snap)
urls2 = [s["url"] for s in out2["analysis"][0]["sources"]]
ok("P48: 보충이 룬스케이프 기사를 붙이지 않음",
   not any(j["url"] in urls2 for j in JAGEX))
ok("P48: 보충이 같은 이야기 두 번째 보도(칼리지보드)는 붙임",
   CB_SECOND["url"] in urls2)

# --- 4. 비회귀: P16b 미네르바 케이스 -------------------------------------------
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
ok("P48 비회귀: 미네르바 같은 이야기 두 번째 출처 유지",
   "https://techcrunch.com/minerva2" in urls_m)
ok("P48 비회귀: 미네르바 무관 출처(카자흐스탄) 제거 유지",
   "https://blogs.nvidia.com/kazakhstan" not in urls_m)

print(f"P48 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
