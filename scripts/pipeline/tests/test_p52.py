#!/usr/bin/env python3
"""P52 회귀 테스트: 같은 주제·다른 사건 출처 누수 차단.

배경 (2026-12-08호 실측 — 지표는 전부 기준 안이었으나 실질 출처가 부풀려짐):
- legacy-settlement 분석: 출처 4개 중 3개가 다른 사건의 기사였다.
  뉴욕 로펌 집단소송(law.com)·Paramount 집단소송(tvnewscheck)·VNA 합의
  (claimdepot)는 Legacy Professionals 합의와 다른 사건인데, 제목이
  'class·action·settlement' 같은 소송 일반어만 공유한다는 이유로
  _shares_rare_token을 통과해 살았다. 본문 겹침은 0건이었다.
- cisa-azure-apim 분석: 출처 2개 중 1개가 다른 취약점 기사였다.
  Exchange Server 제로데이(BleepingComputer) 기사는 본문의 'Microsoft'
  한 단어와 겹친다는 이유로 1차 보충이 '같은 이야기 출처'로 붙였다.

수정 (draft.py):
(a) _RARE_STOPLIST에 소송·합의 일반어(class/action/lawsuit/settlement/
    suit/complaint/court + 복수형) 추가 — 희귀 토큰 판정에서 제외.
(b) 1차 보충 게이트는 식별 토큰 겹침(_source_overlap_specific) 요구 —
    회사명만 겹치는 후보는 보충하지 않는다. 1차 선택 필터는 기존
    겹침을 유지한다 (같은 이야기인데 제목 문구가 달라 회사명만 겹치는
    경우 — 12-08호 암호 분석의 theblock 기사 — 를 떨어뜨리지 않게).

픽스처 제목·URL은 12-08호 실제 수집 아이템 그대로이다. 단, Cloudflare에
막혀 제목을 못 읽은 3건(securityweek·theblock·techcrunch·nhregister)은
URL 슬러그와 동일한 헤드라인으로 재구성했음을 각주에 밝힌다.
분석 본문은 발행본 content/issues/2026-12-08.json 원문 그대로이다.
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

PASS = 0
FAIL = 0


def ok(name: str, cond: bool):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL: {name}")


def _it(source, title, url, published="2026-12-07T10:00:00+09:00"):
    return {"source": source, "kind": "news", "title": title, "url": url,
            "summary": title, "published": published}


# --- 실측 아이템 (2026-12-08호, 제목은 라이브 페이지에서 확인) ---------------
LEGACY_FIRST = _it(
    "TopClassActions",
    "$3.3M Legacy Professionals data breach class action settlement",
    "https://topclassactions.com/lawsuit-settlements/open-lawsuit-settlements/3-3m-legacy-professionals-data-breach-class-action-settlement/")
LAW = _it(
    "Google News Security",
    "New York Law Firm Hit With Simultaneous Data Breach Class Actions",
    "https://www.law.com/newyorklawjournal/2026/12/07/new-york-law-firm-hit-with-simultaneous-data-breach-class-actions/")
PARAMOUNT = _it(
    "Google News Security",
    "Paramount Hit With Class Action Over Employee Data Breach",
    "https://tvnewscheck.com/business/article/paramount-hit-with-class-action-over-employee-data-breach/")
VNA = _it(
    "Google News Security",
    "VNA of Texas Data Breach Class Action Settlement",
    "https://www.claimdepot.com/settlements/vna-of-texas-data-settlement")
# 같은 사건 두 번째 보도 (긍정 대조군 — 당사자명 Legacy 공유, 구성 픽스처)
LEGACY_SECOND = _it(
    "Law360",
    "Legacy Professionals Reaches $3.3M Settlement in Data Breach Lawsuit",
    "https://www.law360.com/legacy-professionals-settlement/")
AZURE_FIRST = _it(
    "BleepingComputer",
    # 슬러그 재구성 (Cloudflare 차단으로 제목 직접 확인 불가)
    "CISA Warns of Microsoft Azure Vulnerability Exploited in Attacks",
    "https://www.bleepingcomputer.com/news/security/cisa-warns-of-microsoft-azure-vulnerability-exploited-in-attacks/")
EXCHANGE = _it(
    "BleepingComputer",
    # 슬러그 재구성 (Cloudflare 차단으로 제목 직접 확인 불가)
    "Microsoft Warns of Exchange Server Zero-Day Exploited in Attacks",
    "https://www.bleepingcomputer.com/news/security/microsoft-warns-of-exchange-server-zero-day-exploited-in-attacks/")
TC_DOORDASH = _it(
    "TechCrunch",
    # 슬러그 재구성 (제목 직접 확인 불가)
    "DoorDash Data Breach Leaks Over 273M Users' Addresses",
    "https://techcrunch.com/2026/12/07/doordash-data-breach-leaks-over-273m-users-addresses/")
BEINSURE = _it(
    "Google News Security",
    "DoorDash data breach linked to 274 mn email addresses in AI cyberattack",
    "https://beinsure.com/news/doordash-data-breach-leaked-274mn-email-addresses-in-ai-cyberattack/")
PROGBUS = _it(
    "Google News Security",
    "DoorDash Discloses AI-Enabled Data Breach",
    "https://programbusiness.com/news/doordash-discloses-ai-enabled-data-breach/")
SW_CRYPTO = _it(
    "SecurityWeek",
    # 슬러그 재구성 (Cloudflare 차단으로 제목 직접 확인 불가)
    "OpenAI, Anthropic Confirm Cryptographic Flaws as Browsers Move Away From P-256",
    "https://www.securityweek.com/openai-anthropic-confirm-cryptographic-flaws-as-browsers-move-away-from-p-256/")
THEBLOCK = _it(
    "The Block",
    # 슬러그 재구성 (Cloudflare 차단으로 제목 직접 확인 불가)
    "Anthropic, OpenAI Confirm Weakness in Elliptic Curve Cryptography, NYT Reports",
    "https://www.theblock.co/news/web3/2026-12-08-anthropic-openai-weakness-elliptic-curve-cryptography-nyt-451185")
MERITALK = _it(
    "MeriTalk",
    "OpenAI, Anthropic Confirm AI-Discovered Cryptographic Weaknesses",
    "https://www.meritalk.com/articles/openai-anthropic-confirm-ai-discovered-cryptographic-weaknesses/")


def _snap_with_fillers(core):
    """12-08호 스냅샷 규모(234건) 재현: df 임계(max(3, 5%))가 11이 되게
    서로 겹치지 않는 채움 아이템을 덧붙인다."""
    items = list(core)
    for i in range(234 - len(core)):
        items.append(_it(f"Filler {i}", f"Unique filler headline number {i} about topic{i}",
                         f"https://example.org/filler-{i}"))
    return {"items": items}


CORE = [LEGACY_FIRST, LAW, PARAMOUNT, VNA, AZURE_FIRST, EXCHANGE,
        TC_DOORDASH, BEINSURE, PROGBUS, SW_CRYPTO, THEBLOCK, MERITALK]
SNAP = _snap_with_fillers(CORE)
DF, N_SNAP = _title_df(SNAP)

# --- 발행본 분석 원문 (content/issues/2026-12-08.json 그대로) ----------------
LEGACY_ANALYSIS = {'id': 'legacy-settlement',
 'n': 4,
 'title': '4. Legacy Professionals 데이터 유출 집단소송 330만 달러 합의',
 'bullets': ['Legacy Professionals 데이터 유출 집단소송이 330만 달러 규모로 합의됐습니다.',
             '데이터 유출 사고의 후속 법적 책임 정리 사례로 주목됩니다.',
             '같은 날 뉴욕 로펌에도 유출 관련 집단소송이 동시에 제기됐습니다.'],
 'body': ['Legacy Professionals의 데이터 유출 사고를 둘러싼 집단소송이 330만 달러 규모의 합의로 정리된다는 안내가 나왔습니다. 유출 사고 후 '
          '소송으로 이어지고 합의로 마무리되는 전형적인 흐름의 사례로, 피해자 배상 절차가 곧 진행될 예정입니다. 합의 금액의 구성이 배상 지급과 조사·행정 비용 중 '
          '어느 쪽에 얼마나 배분되는지는 안내 문서에서 확인할 수 있습니다. 같은 날 뉴욕의 한 로펌에는 유출 사고 관련 집단소송이 동시에 제기됐다는 보도도 '
          '나왔습니다.',
          '데이터 유출 집단소송은 피해 규모와 합의 금액의 관계가 사건마다 다르게 성립합니다. 이번 합의액 330만 달러는 최종 확정 전 안내 단계의 금액이고, 법원 '
          '승인 절차를 거쳐야 확정됩니다. 신청 기한과 지급 조건 같은 세부 사항은 합의 안내 문서를 따라야 하며, 배상 대상자는 별도 확인 절차를 거칩니다. '
          '로펌·회계법인 같은 전문 서비스 업종에서 유출 사고가 잇따르는 만큼 이런 합의 사례가 계속 축적되고 있습니다.',
          '합의금 규모가 곧 사고의 심각도를 직접 보여주는 지표는 아니라는 점은 유의해야 합니다. 소송 진행 정도와 합의 시점, 피해자 수에 따라 금액이 달라지기 '
          '때문입니다. 데이터 유출 대응을 준비하는 조직은 사고 후 법적 비용이 합의 형태로 얼마나 정리되는지 이런 사례를 기준으로 참고할 수 있습니다.'],
 'extra': '그 밖에: 같은 날 뉴욕의 한 로펌에 유출 관련 집단소송이 동시 제기됐다는 Law.com 보도가 나왔습니다. 유출 후 법적 대응이 이어지는 흐름이 하루 안에 '
          '여러 건 겹친 날입니다.',
 'takeaway': '유출 사고의 법적 비용이 합의로 정리되는 과정을 보여주는 사례라는 점이 의미가 큽니다. 기업 법무 담당자는 사고 대응 예산 산정 시 이런 합의 선례를 '
             '비교 기준에 넣어 두면 됩니다.',
 'tags': [],
 'sources': [{'handle': 'Google News Security',
              'url': 'https://topclassactions.com/lawsuit-settlements/open-lawsuit-settlements/3-3m-legacy-professionals-data-breach-class-action-settlement/',
              'kind': 'news',
              'origin_url': 'https://topclassactions.com'},
             {'handle': 'Google News Security',
              'url': 'https://www.law.com/newyorklawjournal/2026/12/07/new-york-law-firm-hit-with-simultaneous-data-breach-class-actions/',
              'kind': 'news',
              'origin_url': 'https://www.law.com'},
             {'handle': 'Google News Security',
              'url': 'https://tvnewscheck.com/business/article/paramount-hit-with-class-action-over-employee-data-breach/',
              'kind': 'news',
              'origin_url': 'https://tvnewscheck.com'},
             {'handle': 'Google News Security',
              'url': 'https://www.claimdepot.com/settlements/vna-of-texas-data-settlement',
              'kind': 'news',
              'origin_url': 'https://www.claimdepot.com'}],
 'images': [{'src': '/img/2026-12-08/legacy-settlement-f1bf96ec.webp',
             'caption': 'AI 생성 일러스트 (실제 사진 아님)',
             'alt': '기하학적 저울과 서류 더미의 추상 일러스트',
             'width': 1200,
             'height': 675}]}
CISA_ANALYSIS = {'id': 'cisa-azure-apim',
 'n': 5,
 'title': '5. CISA, 악용 중인 Azure APIM 취약점 주의 경고',
 'bullets': ['미국 CISA가 Microsoft Azure API Management의 결함 조치를 정부 기관에 지시했습니다.',
             '결함 번호는 CVE-2026-139934로, API 자격 증명 탈취에 악용된 것으로 알려졌습니다.',
             'BleepingComputer가 보도했습니다.'],
 'body': ['미국 사이버보안인프라보안국(CISA)이 Microsoft Azure API Management의 결함에 대한 조치를 정부 기관에 지시했다는 보도가 '
          '나왔습니다. 문제의 결함은 CVE-2026-139934로 번호가 붙어 있고, 이미 실제 공격에서 악용돼 API 자격 증명이 탈취된 것으로 전해졌습니다. '
          'BleepingComputer 보도에 따르면 이 지시는 정부 기관을 대상으로 한 것으로, 일반 기업과 개인은 지시 대상은 아니지만 취약점 자체는 같은 제품을 '
          '쓰는 곳에 모두 해당될 수 있습니다.',
          'API Management(APIM)는 Azure에서 API를 게시하고 관리하는 서비스로, API 자격 증명은 서비스끼리 서로를 확인하는 열쇠 역할을 '
          '합니다. 이 열쇠가 탈취되면 정상 서비스처럼 위장해 내부 시스템에 접근할 수 있게 됩니다. 다만 현재 공개된 정보는 보도 내용 기준이고, 마이크로소프트의 '
          '공식 권고와 CISA 지시 원문을 함께 확인하는 편이 정확합니다. 악용이 이미 확인된 결함이라는 점에서 패치나 설정 조치를 늦추는 것은 위험할 수 있습니다.',
          'CISA가 특정 결함을 지시 목록에 올리는 것은 실제 공격 관측이 있었다는 신호로 읽는 게 일반적입니다. Azure API Management를 운영하는 '
          '조직이라면 버전 확인과 조치 여부를 빠르게 점검할 시점입니다. 다만 구체적 영향 범위는 아직 보도 수준의 정보이므로, 공식 공지를 기준으로 대응 범위를 '
          '정하는 것이 안전합니다.'],
 'extra': '',
 'takeaway': '이미 악용이 관측된 취약점에 정부 차원 지시가 내려왔다는 점이 대응 시급성을 알려주는 신호입니다. Azure API Management 운영자는 자기 '
             '환경의 버전과 조치 상태부터 확인하면 됩니다.',
 'tags': [],
 'sources': [{'handle': 'BleepingComputer',
              'url': 'https://www.bleepingcomputer.com/news/security/cisa-warns-of-microsoft-azure-vulnerability-exploited-in-attacks/',
              'kind': 'news'},
             {'handle': 'BleepingComputer',
              'url': 'https://www.bleepingcomputer.com/news/security/microsoft-warns-of-exchange-server-zero-day-exploited-in-attacks/',
              'kind': 'news'}],
 'images': [{'src': '/img/2026-12-08/cisa-azure-apim-763f3381.webp',
             'caption': 'AI 생성 일러스트 (실제 사진 아님)',
             'alt': '구름 위의 방패와 연결된 노드의 추상 일러스트',
             'width': 1200,
             'height': 675}]}
DOORDASH_ANALYSIS = {'id': 'doordash-breach',
 'n': 1,
 'title': '1. DoorDash 유출, 2억 7,300만 명 주소 노출 의심 사건',
 'bullets': ['배달 주소·전화번호·이메일 등 고객 정보가 대량으로 노출됐다는 보도입니다.',
             '유출 규모는 2억 7,300만 명을 넘는 것으로 알려졌습니다.',
             '교차 보도가 여러 매체에서 이어지고 있습니다.'],
 'body': ['배달 플랫폼 DoorDash에서 고객의 배달 주소와 전화번호, 이메일 계정이 노출된 사건이 알려졌습니다. 미국 매체들이 이틀 연속 보도하며 사건의 규모를 '
          '전하고 있고, 문제의 유출 경로는 아직 발표 단계의 정보로만 확인됩니다. 악성화된 검증기 프롬프트가 AI 처리 흐름에 섞여 들어갔다는 관측이 일부 보도에서 '
          '언급되지만, 확정된 결론은 아닙니다. 노출 항목이 주소·연락처 중심이라는 점에서 금융 정보 직접 노출과는 결이 다른 사건으로 읽히는 대목입니다.',
          '유출 규모로 보도된 숫자는 2억 7,300만 명을 넘는다는 것이며, 이는 TechCrunch 보도를 출발점으로 여러 지역 매체가 같은 사실을 전했습니다. '
          '다만 이 수치는 각 매체가 받아 쓴 보도 값이고, DoorDash가 공식적으로 확정한 최종 집계인지는 아직 미확정입니다. 개인정보 유출 통지와 기업 공식 '
          '발표가 나오기 전이라 항목별 상세 내역도 계속 정리 중입니다. 관련 매체들은 고객 통지 절차와 원인 조사가 진행 중이라고 전하고 있습니다.',
          '개인정보 유출 사고는 통지·조사·합의 단계로 이어지는 게 일반적인 흐름인데, 이번 사건은 규모가 커서 그 각 단계가 길어질 수 있습니다. 다만 보도 값이 '
          '아직 기업 확정 수치로 교체되지 않은 만큼, 최종 피해 범위는 공식 발표를 기다려야 판단할 수 있습니다. DoorDash와 비슷한 플랫폼을 쓰는 쪽에서도 '
          '주소·전화 정보 노출의 실제 영향을 함께 살펴볼 시점입니다.'],
 'extra': '그 밖에: 같은 날 Instinct와 DoorDash가 에이전트 기반 배달 자동화 제휴를 발표했다는 보도가 나왔습니다. 유출 사고와 별개의 사업 소식이지만, '
          '같은 회사의 이름이 하루 안에 사고와 제휴 양쪽에 오른 점은 주목할 만합니다.',
 'takeaway': '주소·연락처 중심의 대규모 노출이라는 점이 통지 대응의 우선순위를 정하는 기준이 됩니다. 개인정보 보호 담당자는 이용자 통지 문구와 노출 항목 목록을 '
             '먼저 정리해 두면 됩니다.',
 'tags': [],
 'sources': [{'handle': 'Google News Security',
              'url': 'https://techcrunch.com/2026/12/07/doordash-data-breach-leaks-over-273m-users-addresses/',
              'kind': 'news',
              'origin_url': 'https://techcrunch.com'},
             {'handle': 'Google News Security',
              'url': 'https://www.nhregister.com/news/article/doordash-data-breach-email-address-ct-22568375.php',
              'kind': 'news',
              'origin_url': 'https://www.nhregister.com'},
             {'handle': 'Google News Security',
              'url': 'https://beinsure.com/news/doordash-data-breach-leaked-274mn-email-addresses-in-ai-cyberattack/',
              'kind': 'news',
              'origin_url': 'https://beinsure.com'},
             {'handle': 'Google News Security',
              'url': 'https://programbusiness.com/news/doordash-discloses-ai-enabled-data-breach/',
              'kind': 'news',
              'origin_url': 'https://programbusiness.com'}],
 'images': [{'src': '/img/2026-12-08/doordash-breach-354c5f71.webp',
             'caption': 'AI 생성 일러스트 (실제 사진 아님)',
             'alt': '배달 상자와 위치 핀이 흩어지는 추상 일러스트',
             'width': 1200,
             'height': 675}]}
CRYPTO_ANALYSIS = {'id': 'openai-anthropic-crypto',
 'n': 2,
 'title': '2. OpenAI·Anthropic, AI가 찾은 암호 취약점 확인',
 'bullets': ['OpenAI와 Anthropic이 AI로 발견한 타원곡선 암호의 취약성을 확인했습니다.',
             '브라우저들이 P-256 곡선 사용을 줄이는 방향으로 움직이고 있다는 맥락이 함께 보도됐습니다.',
             '뉴욕타임스 보도를 인용한 후속 보도가 이어지고 있습니다.'],
 'body': ['OpenAI와 Anthropic이 AI로 발견한 암호학적 취약점을 확인했다고 밝혔다는 보도가 나왔습니다. 타원곡선 암호에서 찾아낸 심각한 수준의 약점이 '
          '핵심이며, 뉴욕타임스의 원 보도를 여러 보안 매체가 인용해 전하고 있습니다. 취약점의 실제 공격 가능성과 영향 범위에 대해서는 아직 구체적 수치가 공개되지 '
          '않은 상태입니다. 브라우저 업계가 P-256이라는 곡선 방식에서 벗어나는 움직임을 이미 보이고 있다는 배경도 함께 전해졌습니다.',
          '타원곡선 암호는 지금 쓰이는 온라인 통신 보안의 기본 재료 중 하나로, 브라우저의 연결 보호 등에 널리 쓰입니다. 양사의 확인은 취약점의 존재를 인정한 '
          '단계이고, 실제 공격 도구나 사례가 등장했다는 발표는 아직 아닙니다. 다만 AI가 찾아낸 약점을 두 회사가 독립적으로 확인했다는 점은 후속 연구의 출발점으로 '
          '읽힙니다. 또 하나의 흐름으로, 양사는 앞서 수학 난제 관련 성과에서도 AI 지원 결과를 주장한 바 있습니다.',
          '이번 확인이 즉각적인 위험으로 이어진다는 단정은 이르고, 학계·업계의 검증이 더 필요한 단계입니다. 그럼에도 암호 방식 선택을 장기 계획으로 다루는 '
          '조직이라면 대안 곡선 검토의 계기로 삼을 수 있습니다. 암호 전환은 규모가 큰 작업이라 조급한 판단보다 표준 기관의 권고 흐름을 따르는 편이 안전합니다.'],
 'extra': '그 밖에: 같은 날 OpenAI가 스무스 4차원 푸앵카레 추측의 반례를 AI로 찾았다는 보도와, Anthropic 소속 수학자가 Claude 도움으로 비슷한 '
          '결과에 도달했다는 소식도 함께 전해졌습니다. AI의 수학·암호 연구 기여가 하루에 여러 방향에서 보도된 날입니다.',
 'takeaway': 'AI가 암호 약점을 찾아내고 양사가 확인했다는 점이 암호학 연구 도구의 변화를 보여주는 사례입니다. 보안 담당자는 자체 시스템의 곡선 방식 목록을 '
             '정리해 대안 검토 기준으로 삼으면 됩니다.',
 'tags': [],
 'sources': [{'handle': 'Anthropic GNews',
              'url': 'https://www.securityweek.com/openai-anthropic-confirm-cryptographic-flaws-as-browsers-move-away-from-p-256/',
              'kind': 'news',
              'origin_url': 'https://www.securityweek.com'},
             {'handle': 'Anthropic GNews',
              'url': 'https://www.theblock.co/news/web3/2026-12-08-anthropic-openai-weakness-elliptic-curve-cryptography-nyt-451185',
              'kind': 'news',
              'origin_url': 'https://www.theblock.co'},
             {'handle': 'Anthropic GNews',
              'url': 'https://www.meritalk.com/articles/openai-anthropic-confirm-ai-discovered-cryptographic-weaknesses/',
              'kind': 'news',
              'origin_url': 'https://www.meritalk.com'}],
 'images': [{'src': '/img/2026-12-08/openai-anthropic-crypto-0a26eddf.webp',
             'caption': 'AI 생성 일러스트 (실제 사진 아님)',
             'alt': '타원 고리와 깨지는 자물쇠의 추상 일러스트',
             'width': 1200,
             'height': 675}]}


# --- 1. 단위: 소송 일반어는 희귀 토큰이 아니다 --------------------------------
ok("P52: 본문 겹침 0 확인 (필터가 무관을 잡는 전제)",
   all(_source_overlap(LEGACY_ANALYSIS, x) == 0
       for x in (LAW, PARAMOUNT, VNA)))
ok("P52: 뉴욕 로펌 기사는 소송 일반어만 공유해 희귀 토큰 아님",
   not _shares_rare_token(LAW, LEGACY_FIRST, DF, N_SNAP))
ok("P52: Paramount 기사는 소송 일반어만 공유해 희귀 토큰 아님",
   not _shares_rare_token(PARAMOUNT, LEGACY_FIRST, DF, N_SNAP))
ok("P52: VNA 기사는 소송 일반어만 공유해 희귀 토큰 아님",
   not _shares_rare_token(VNA, LEGACY_FIRST, DF, N_SNAP))
ok("P52 비회귀: 같은 사건 두 번째 보도는 당사자명 공유로 희귀 토큰 유지",
   _shares_rare_token(LEGACY_SECOND, LEGACY_FIRST, DF, N_SNAP))

# --- 2. 단위: 회사명만의 본문 겹침은 식별 겹침이 아니다 -----------------------
ok("P52: Exchange 기사는 본문과 회사명만 겹침 (기존 겹침=1)",
   _source_overlap(CISA_ANALYSIS, EXCHANGE) == 1)
ok("P52: Exchange 기사의 식별 토큰 겹침은 0",
   _source_overlap_specific(CISA_ANALYSIS, EXCHANGE) == 0)
ok("P52: Exchange 기사는 첫 출처와 희귀 토큰도 공유하지 않음",
   not _shares_rare_token(EXCHANGE, AZURE_FIRST, DF, N_SNAP))
ok("P52: Azure 기사 자체는 식별 토큰 겹침이 있음",
   _source_overlap_specific(CISA_ANALYSIS, AZURE_FIRST) >= 1)

# --- 3. 통합: LLM 1차 선택에 섞인 다른 사건 출처 제거 (P16 필터) -------------
legacy_in = dict(LEGACY_ANALYSIS, sources=[{"url": it["url"]} for it in
                                           (LEGACY_FIRST, LAW, PARAMOUNT, VNA)])
out = attach_sources({"analysis": [legacy_in]}, SNAP)
urls = [s["url"] for s in out["analysis"][0]["sources"]]
ok("P52: 1차 선택의 다른 사건 출처 3건 전부 제거",
   not any(x["url"] in urls for x in (LAW, PARAMOUNT, VNA)))
ok("P52: 첫 출처(TopClassActions) 유지",
   LEGACY_FIRST["url"] in urls)
ok("P52: 보충이 다른 사건 출처를 다시 붙이지 않음",
   len(urls) == 1)

# --- 4. 통합: 보충이 같은 회사 다른 제품 기사를 붙이지 않음 (P17) ------------
cisa_in = dict(CISA_ANALYSIS, sources=[{"url": AZURE_FIRST["url"]}])
out2 = attach_sources({"analysis": [cisa_in]}, SNAP)
urls2 = [s["url"] for s in out2["analysis"][0]["sources"]]
ok("P52: 보충이 Exchange 제로데이 기사를 붙이지 않음",
   EXCHANGE["url"] not in urls2)
ok("P52: Azure 첫 출처 유지",
   AZURE_FIRST["url"] in urls2)

# --- 5. 비회귀: 1차 선택 필터는 회사명 겹침 출처를 유지한다 ------------------
# theblock 기사는 첫 출처와 식별 토큰을 공유하지 않고 본문과도 회사명만
# 겹치지만, 같은 이야기(뉴욕타임스 원보도의 암호 취약점 확인)라 LLM 1차
# 선택은 유지해야 한다. P52는 보충 게이트만 조인다.
crypto_in = dict(CRYPTO_ANALYSIS, sources=[{"url": it["url"]} for it in
                                           (SW_CRYPTO, THEBLOCK, MERITALK)])
out3 = attach_sources({"analysis": [crypto_in]}, SNAP)
urls3 = [s["url"] for s in out3["analysis"][0]["sources"]]
ok("P52 비회귀: 암호 분석 3개 출처 전부 유지",
   all(x["url"] in urls3 for x in (SW_CRYPTO, THEBLOCK, MERITALK)))

# --- 6. 비회귀: 정상 교차보도 보충은 그대로 동작한다 -------------------------
# DoorDash 첫 출처만으로 진입하면 같은 이야기 다른 매체 2건이 보충된다.
# 식별 토큰 'doordash'가 본문에 그대로 있어 보충 게이트를 통과한다.
dd_in = dict(DOORDASH_ANALYSIS, sources=[{"url": TC_DOORDASH["url"]}])
out4 = attach_sources({"analysis": [dd_in]}, SNAP)
urls4 = [s["url"] for s in out4["analysis"][0]["sources"]]
ok("P52 비회귀: 보충이 DoorDash 같은 이야기 2건을 붙임",
   BEINSURE["url"] in urls4 and PROGBUS["url"] in urls4)

print(f"P52 tests: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
