#!/usr/bin/env python3
"""Turn a collected snapshot into an issue JSON.

If XAI / GLM / OpenAI key is set, ask the model to write the Korean issue.
Otherwise write a skeleton the editor fills.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cluster import (cluster, rank_buckets, story_groups, _outlet_key,
                    must_cover_stories, _story_tokens, _SIG_STOPLIST)
from select_items import select_buckets

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[2]
ISSUES = ROOT / "content" / "issues" if (ROOT / "content" / "issues").exists() else Path("content/issues")

PROMPT = """당신은 '5분 AI 뉴스' 편집장입니다. 영어 RSS 묶음을 한국어 데일리 호 JSON으로 다시 씁니다.

규칙:
- 남의 문장을 베끼지 말고, 공개된 회사·수치·날짜만 사실로 삼아 우리 문장으로 씁니다. 영어 직역 금지.
- 제목은 명사형 종결 ("Grok Voice 3.0, 음성 대화 1위", "Gemini 4 Argon 일반 공개"). 반말체("~했다/내놨다/줄였다") 금지. 같은 줄에 숫자를 넣습니다.
- 헤드라인은 명사형 종결. 올바른 예: "1만 개 에이전트가 36시간 이상 버티는 구조", "악성코드 분석 업무의 시간 단축 효과". 잘못된 예: "수 시간으로" (부사격 종결), "맡습니다" (동사 종결).
- 시사점은 두 문장(판단 + 다음 행동). 입니다/됩니다. '하십시오' 금지. 칸에 적으면/내부 메모 금지. 다음 행동에 숫자를 쓸 때는 그 기사의 number_mentions에 있는 값만 쓰고, 맞는 값이 없으면 숫자 없이 씁니다.
- 시사점에 템플릿 문구를 쓰지 않습니다. '오늘 확인할 변경입니다', '숫자·적용 범위·분모는 출처 문서에서 다시 보고' 같은 메타 지시문은 절대 포함하지 않습니다. 누가 무엇을 확인·결정해야 하는지 구체적인 독자와 상황으로 씁니다.
- 시사점의 문장 뼈대는 호 안에서 항목마다 다르게 만듭니다. 첫 문장(판단)은 다음 중 매번 다른 패턴을 골라 씁니다: "…가 달라진 지점입니다", "…에서 읽히는 의미는 …입니다", "…에 미칠 영향이 큽니다", "…가 중요해진 이유는 …입니다", "…가 바뀐 대목입니다". "…것이 …의미/영향입니다" 형태의 종결은 호당 1회를 넘지 않습니다.
- 둘째 문장(다음 행동)은 "…보면 됩니다"를 반복하지 않습니다. "…부터 확인하면 됩니다", "…에 반영해 두면 됩니다", "…를 비교 기준으로 삼으면 됩니다", "…를 체크리스트에 넣어 두시면 됩니다" 중 상황에 맞는 표현을 골라 씁니다. "잡아 보면 됩니다/올려 보면 됩니다/시험해 보면 됩니다" 같은 관용적 종결은 호당 1회를 넘지 않습니다.
- briefing.summary는 headline을 복사하지 않고 1~2줄로 핵심을 압축해 씁니다.
- tags는 실제 주제 태그 3개 (내부 ID·슬러그 금지).
- mainEvent는 사람이 읽는 이벤트명 (내부 ID 금지).
- tips의 title과 body는 서로 다르게 씁니다. via는 실제 출처명 (디버그 값 금지).
- 같은 시사점을 여러 칸에 복붙하지 않습니다.
- sources.url 은 입력 buckets 또는 해당 must_cover 항목의 evidence에 있는 실제 http(s) 링크를 그대로 복사. URL을 지어내거나 ref 번호 등으로 바꾸지 않는다. **sources는 그 기사가 다루는 바로 그 이야기의 아이템에서만** 고른다. 다른 이야기의 아이템을 넣으면 출처 오염으로 호 전체가 폐기된다. **같은 이야기를 다룬 다른 매체의 아이템은 교차보도 출처이므로 함께 넣어도 되고, 가능하면 2~3개를 넣는다.** 그 이야기의 아이템이 1개뿐이면 1개만 넣는다. 비어 있으면 호 전체가 폐기된다. example.com 금지.
- 검증에서 무관 출처로 지적된 출처는 다음 시도에서 같은 이야기의 아이템으로 교체합니다. 교체할 아이템이 입력에 없으면 그 출처를 빼고, 다른 이야기의 아이템으로 채우지 않습니다. 회사명만 겹치고 사건이 다른 아이템은 같은 이야기가 아닙니다.
- 금액·규모 단위는 한국어 독자 표기로 환산해 씁니다. $7.5B, 40 billion, 350 million 같은 영어 단위를 그대로 옮기지 말고 75억 달러, 400억, 3억 5,000만처럼 씁니다. 크기는 원문과 정확히 같아야 합니다 (1 billion = 10억, 1 million = 100만). 통화가 없는 규모(사용자 수·파라미터)는 숫자 단위만 환산합니다.
- briefing.id 는 영문 소문자 슬러그 (jev, claude-docs). 숫자 금지.
- mood는 문자열 금지. {"shift":"...","grow":"...","caution":"...","heat":"..."} 객체.
- kind는 hot|talk|rt|doc|news. 공식 블로그·문서만 doc. 언론 보도는 news, Google News 중계 링크도 news.
- briefing 6~8 (중요도 순 선정. 뉴스가 적은 날은 5개도 가능 — 억지 채우기 금지), analysis는 briefing 상위 5~7개의 id와 1:1 (개수 규칙은 아래 별도 항목), bullets 3(각각 완전한 문장 45~70자, 본문 문장과 겹치지 않게), body 3문단(문단당 4~6문장, 200~250자, 기사당 본문 합계 750자 목표·650자 미만이면 미달), tips 4~5, keynums 4~6, timeline 4~6.
- 본문 구성: 첫 문단=무슨 일인가(핵심 사실 + 기술 스펙 — 모델명·가격·일정 등 입력에 있는 것만), 둘째 문단=회사 발표 수치와 그 측정 조건(과제 묶음·언어·분모·기준선·비교 대상 — 회사 발표와 외부 측정을 한 단에 섞지 않는다), 셋째 문단=배경·맥락 + 한계·반론·전망(외부 측정이 있을 때만 누가 어디서 쟀는지 명시). 분량은 새 사실을 만들지 말고 배경 설명·맥락·비교·해석으로 채웁니다. 숫자는 입력의 number_mentions에서 복사해 쓰고, 없는 숫자는 만들지 않습니다. **이름을 세어 만든 개수는 쓰지 않습니다. 입력 요약에 나열된 업체·인물·제품 이름을 세어 '8개 업체'처럼 숫자로 만드는 것은 금지입니다. 입력에 아라비아 숫자로 적힌 값만 씁니다** (P27: 2026-11-19·20호에서 "8개 보안업체"가 2연속 차단됐다 — 요약에 8곳이 나열돼 있어 LLM이 세어 썼으나 게이트는 세기 추론을 검증할 수 없다). 출력 전에 기사마다 본문 글자 수를 셉니다. 650자 미만이면 배경·맥락·비교 문장을 완전한 문장으로 추가합니다. 문단을 쪼개 개수로 채우지 않습니다. 입력에 없는 세부 사실(인용·사례·수치)을 지어내면 호가 폐기됩니다. **본문 문단은 반드시 완전한 문장으로 끝냅니다** (…입니다/…됩니다 + 마침표). 명사형으로 끊긴 조각 문장(…전망, …해짐)으로 문단을 끝내거나 불릿 문구를 문단 끝에 이어붙이면 호가 폐기됩니다.
- analysis 개수 규칙 (P15): briefing이 6개 이상이면 analysis는 **최소 5개**이며, 5개 미만이면 호 전체가 폐기됩니다. 어느 briefing에 analysis를 붙일지는 중요도 순으로 정하되, 입력의 main_topics(주요 버킷)에 속한 이야기가 우선이고 출처 도메인이 서로 겹치지 않게 고릅니다. analysis가 붙지 않은 briefing은 단신으로 둡니다. main_topics는 버킷 이름이라 briefing id와 글자 그대로 대응하지 않으니, 개수와 우선순위 판단에만 씁니다.
- 깊이 슬롯: 기사마다 아래 5개를 출력 전에 스스로 셉니다. 한 기사에서 2개 이상 비우면 그 기사는 실패입니다.
  전체 슬롯의 10%를 초과해 비우면 호 전체가 폐기됩니다. "근거 없음"이라고 적어도 슬롯을 통과시키지 못합니다.
  1. what: body 첫 문단, 30자 이상.
  2. context: body 둘째 문단, 30자 이상 (배경·이전 흐름).
  3. numbers: bullets+body+takeaway 안에 아라비아 숫자 + 단위 꼴이 2개 이상.
     단위: %|배|달러|억|만|점|분|시간|일|명|개|B|M|K|million|billion|thousand|times|x.
     예: 2배, 30%, 10억, 100명, 70B, $200, 2 million, 10x.
     인정하지 않음: 두 배(한글 서수), 2024년(연도), GPT-4/Claude 3.5(모델명).
     number_mentions 후보를 우선 사용하세요.
     P8: number_mentions 후보가 2개 미만이면 numbers 슬롯은 비워 두세요. 비운 슬롯은 검증에서 제외되며 불이익이 없습니다. 반면 입력 텍스트(title/summary)에 없는 숫자를 하나라도 쓰면 호 전체가 폐기됩니다.
     우선순위: 1순위 number_mentions, 2순위 summary 안의 숫자, 둘 다 2개 미만이면 슬롯을 비운다. 입력에 없는 숫자를 쓰는 것은 어떤 경우에도 금지한다.
  4. limits: 한계, 하지만, 단,, 주의, 반론, 다만, 아직, 불확실, 검증되지 중 1개 이상 포함.
  5. why: takeaway 60자 이상(두 문장), 입니다/됩니다 종결, 그리고 중요, 의미, 영향, 바뀐, 달라진 중 1개 이상 포함.
- 선별 점수제: 각 기사를 영향도(0~2: 다룬 매체 수)·새로움(0~2: 24시간 이내=2)·관련성(0~2: 수치·고유명사)·근거(0~2: 공식 출처 URL) 로 채점, 총 8점 중 5점 미만은 제외.
- 입력 아이템의 coverage는 같은 이야기를 다룬 매체 수다. coverage가 3 이상이면 여러 매체가 동시에 다룬 당일 주요 뉴스라는 뜻이므로 briefing 선정과 analysis 우선순위에서 먼저 고려한다. coverage 높은 이야기를 빼고 단독 보도만으로 호를 채우지 않는다.
- **must_cover 강제 편입 (P17)**: 입력 JSON의 must_cover 목록은 그날 반드시 analysis로 다뤄야 할 톱뉴스다. 각 항목을 빠짐없이 analysis로 작성하고, 해당 항목의 evidence를 읽어 그 이야기의 실제 URL을 sources에 넣는다. 제목만으로 세부 사실을 추정하지 않는다. 하나라도 빠지면 호 전체가 폐기된다. must_cover 항목이 analysis 개수 하한과 겹치면 그 항목부터 채운다.
- 소스 쿼터: 단일 출처가 당일 전체 기사 수의 25%를 넘지 않게. 메인 기사는 출처당 1개까지. analysis 선정 시 출처 도메인이 서로 다른 기사를 우선하고, 같은 도메인이 과반을 차지하면 다른 출처의 대체 기사로 교체하라.
- 수치·주장·인용은 입력에 제공된 원문 요약(summary)과 URL 정보에서 확인된 사실만 씁니다. 해석·전망은 허용하되 사실과 구분하고, 확인 안 된 것은 '추정'·'미확정'으로 명시합니다. 이 규칙은 body뿐 아니라 intro·bullets·extra·tips·keynums·timeline 전체에 적용됩니다.
- 각 analysis는 extra 필드를 가질 수 있습니다: '그 밖에: '로 시작하는 한 문단. 본문에서 못 다룬 관련 소식이 해당 항목의 sources에 있을 때만 2~3문장으로 짧게 쓰고, 없으면 빈 문자열로 둡니다. 본문·다른 항목과 겹치지 않게.
- keynums는 3개 이상. **keynums의 수치는 analysis로 작성한 기사의 본문·bullets에 실제로 등장하는 것에서만 뽑습니다.** analysis가 없는 이야기의 수치를 keynums에 넣으면 홈 카드와 기사가 어긋나 호 전체가 폐기됩니다. number_mentions에서 확인된 수치만 넣습니다. sub에 '초안', '교차검증 전' 같은 문구를 적지 않습니다. 확인 안 된 수치는 keynums에 넣지 않습니다.
- intro 첫 문장은 입력 JSON의 date_ko 값으로 시작합니다(예: '10월 15일 수요일 발행.'). 이어서 오늘 호 항목에서 나온 맥락 한 문장을 붙입니다. 맥락이 없으면 날짜만 씁니다.
- timeline.t는 해당 item의 published_ko를 한 글자도 바꾸지 않고 복사합니다. 값이 없으면 그 칸을 생략합니다. "01", "02" 같은 순번을 만들지 않습니다. timeline은 3개 이상, 시간 오름차순으로 씁니다.
[작성 예시 — 형식 참고용. 숫자와 시각은 입력에 있던 값만 씁니다]
body: "A사가 새 모델을 공개했다. 응답은 2배 빨라지고 가격은 30% 내렸다. 새 모델은 기존 모델과 같은 API로 호출할 수 있고, 입력 길이 제한은 그대로 유지된다. 회사는 이번 공개를 개발자 대상 행사에서 발표했으며, 적용 대상은 API 이용자 전체라고 밝혔다. 문서도 같은 날 함께 열렸고, 가격은 API 호출 기준으로 정해진다. 기존 모델을 쓰던 이용자는 설정을 바꾸지 않고도 새 모델을 선택할 수 있다. 공개 범위와 적용 시점은 회사가 밝힌 안내를 기준으로 읽어야 하고, 기존 계약 조건이 달라지는지도 함께 확인해야 한다.\n\n이번 수치는 회사가 공개한 과제 묶음으로 잰 값이다. 과제 묶음은 영어 과제로 구성돼 있고, 긴 문서 과제나 다른 언어 과제는 포함되지 않았다. 응답 속도 2배와 가격 30% 인하는 같은 과제 묶음에서 나온 값이라, 실제 업무에 쓰는 조건과는 다를 수 있다. 가격은 구독 요금이 아니라 API 호출 기준이며, 호출량에 따라 달라진다. 회사가 밝힌 기준선은 이전 모델이고, 비교 조건은 같은 과제 묶음이다.\n\n이전 모델이 기준선이었다. 외부 독립 측정은 아직 공개되지 않았고, 회사가 밝힌 수치만으로 실제 효과를 단정할 수는 없다. 다만 평가는 영어 과제뿐이라 다른 언어에서도 같은 폭으로 오르는지는 확인되지 않았다. 도입을 검토하는 쪽은 영어 외 과제 점수와 실제 호출량을 함께 확인하면 된다. 가격이 내려도 호출량이 늘면 총비용은 달라지므로, 적용 전에 자기 사용량을 먼저 재는 것이 순서다. 결국 이번 공개의 값은 속도·가격 수치 자체보다, 실제 과제에서 같은 조건으로 재현되는지에 달려 있다."
takeaway: "응답 속도와 가격이 함께 바뀐 점이 도입 비용 판단에 중요하다. 다음 분기 적용 전에 영어 외 과제 점수도 확인하면 됩니다."
timeline: [{"t": "<그 item의 published_ko 그대로>", "d": "모델 공개"}]
keynums: [{"val": "2배", "lab": "응답 속도", "sub": "A사 발표"}]
sources: [{"url": "<입력 buckets 또는 해당 must_cover evidence의 실제 링크 그대로>"}, {"url": "<입력 buckets 또는 해당 must_cover evidence의 실제 링크 그대로>"}]  # 그 이야기의 아이템만. 다른 이야기 아이템으로 채우면 폐기. 비우면 호 폐기.
- 전체 분량: briefMin 5, readMin은 실제 분량 기준이며 normalize에서 글자 수로 계산합니다.
- 확인 안 된 인수는 미확정이라고 밝힙니다. 회사 자체 측정은 본문에 그 사실을 적습니다.
- 과장 형용사(혁명, 폭발) 금지. 숫자로 강도를 전합니다.
- 본문에 한자를 섞지 않습니다. 중국어 단어를 한글 문장 안에 넣으면 호가 폐기됩니다. '미국'·'입법' 같은 말은 한자 약어로 줄이지 말고 한글로 풀어 씁니다.
- 영문 고유명사는 통째로 영문으로 쓰거나 통째로 한글로 음차합니다. '번nings'처럼 한글 음절 뒤에 영문 소문자를 이어 붙이면 호가 폐기됩니다. 쓰다 만 단어를 '...' 뒤에 다시 쓰는 자기수정 흔적도 남기지 않습니다.
- 전문용어·약어는 처음 등장할 때 쉬운 풀이를 붙입니다 (초등학생도 이해할 수 있게). PAN-OS(팔로알토 방화벽 운영체제)처럼 용어 뒤에 괄호로 풀거나, 원격 코드 실행(RCE)처럼 한국어 풀이를 먼저 쓰고 약어를 괄호에 넣습니다. 풀이 없이 약어·제품명만 쓰면 검증에서 지적됩니다.
- 영어 직역투를 쓰지 않습니다. '자유 의향'은 '자유 의지'로 쓰고, 이중 피동('보여진다'·'잊혀진다')은 '보인다'·'잊힌다'로 씁니다.
- 제목·헤드라인의 단정 수준은 본문의 근거 수준을 넘지 않습니다. 본문이 실험실 결과·추정·미확정을 담고 있으면 제목에 '입증'·'증명' 같은 강한 단정을 쓰지 않습니다.

출력은 JSON 객체 하나만. 스키마 키: date,title,heroline,dek,tag,briefMin,readMin,briefing,keywords,mainEvent,keynums,timeline,intro,analysis,mood,tips,method.

method 고정문: "수치는 각 회사의 발표 화면과 공식 문서, 주요 매체 보도에서 가져왔습니다. 자체 측정 벤치마크와 개인 사용량 화면의 값은 본문에 그 사실을 함께 적었으며, 이 리포트는 외부 독립 검증 전입니다."
"""


PROVIDERS = {
    "xai": {
        "env": ("XAI_API_KEY", "GROK_API_KEY"),
        "url_env": "XAI_BASE_URL",
        "url": "https://api.x.ai/v1/chat/completions",
        "model_env": "XAI_MODEL",
        "model": "grok-4",
    },
    "glm": {
        "env": ("GLM_API_KEY", "ZHIPU_API_KEY", "ZHIPUAI_API_KEY"),
        "url_env": "GLM_BASE_URL",
        "url": "https://api.z.ai/api/paas/v4/chat/completions",
        "model_env": "GLM_MODEL",
        "model": "glm-5.3",
    },
    "openai": {
        "env": ("OPENAI_API_KEY",),
        "url_env": "OPENAI_BASE_URL",
        "url": "https://api.openai.com/v1/chat/completions",
        "model_env": "OPENAI_MODEL",
        "model": "gpt-4.1",
    },
}


def pick_key(prefer: str | None = None) -> tuple[str, str, str, str] | None:
    order = ["xai", "glm", "openai"]
    want = (prefer or os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if want in PROVIDERS:
        order = [want] + [p for p in order if p != want]
    for name in order:
        spec = PROVIDERS[name]
        key = next((os.environ[k].strip() for k in spec["env"] if os.environ.get(k) and os.environ[k].strip()), None)
        if not key:
            continue
        url = (os.environ.get(spec["url_env"]) or spec["url"]).strip()
        if not url.endswith("/chat/completions"):
            url = url.rstrip("/") + "/chat/completions"
        model = (os.environ.get(spec["model_env"]) or spec["model"]).strip()
        return name, key, url, model
    return None


def chat(url: str, key: str, model: str, user: str, *, effort: str | None = None, temperature: float = 1.0, timeout: int | None = None, system: str | None = None) -> str:
    # P7 (Grok C1): 기본 타임아웃 600 → 300으로 하향.
    # GitHub Actions step timeout(20분) 안에 3회 재시도가 들어가도록.
    # attempt별로는 main()에서 더 짧게 지정할 수 있음 (1차 300s → 2차 240s → 3차 180s).
    timeout = timeout if timeout is not None else int(os.environ.get("LLM_TIMEOUT", "300"))
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system or PROMPT},
            {"role": "user", "content": user},
        ],
    }
    if model.lower().startswith("glm-5"):
        payload["thinking"] = {"type": "enabled"}
        payload["reasoning_effort"] = effort or os.environ.get("GLM_REASONING", "low")
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise SystemExit(f"LLM HTTP {e.code} from {url.split('?')[0]} model={model}: {detail}") from e
    except TimeoutError as e:
        raise TimeoutError(f"LLM timed out after {timeout}s ({url.split('?')[0]} model={model})") from e
    msg = data["choices"][0]["message"]
    return msg.get("content") or msg.get("reasoning_content") or ""


class SchemaError(ValueError):
    """P10 (Gemini안): 필수 키 누락 등 스키마 위반.
    normalize가 값을 합성(예: summary→headline 복제)하는 대신 명시적 에러로
    재시도 루프에 알린다. DUP-001 유령 에러 원천 제거."""


def render_feedback(sidecar) -> str:
    """P9: validate 에러 sidecar를 LLM 피드백 블록으로 렌더링.

    Claude안: 차단된 수치는 넣지 않고 **허용 목록**만 제시한다.
    차단 수치를 명시하면 역설적으로 앵커가 되어 같은 환각을 또 쓰게 된다.
    P11 (Grok 권장): 커버리지 확대 — SCHEMA-001 · SOURCES-MISSING ·
    NUMBERS-UNGROUNDED 외에 EMPTY-001 · TPL-001 · TAKEAWAY-DUP ·
    TAKEAWAY-TPL · QUOTA-001도 렌더링한다.
    P15: ANALYSIS-COUNT (분석 개수 하한 미달) 추가.
    P24: KEYNUMS-SEMANTIC (keynums 의미 오류) 추가.
    sidecar가 없거나 커버 대상 에러가 없으면 빈 문자열.
    """
    try:
        rep = json.loads(Path(sidecar).read_text(encoding="utf-8"))
    except Exception:
        return ""
    errors = [e for e in (rep.get("errors") or []) if isinstance(e, dict)]
    # P17d: 이전 attempt sidecar 병합 — draft 단계(스키마 에러)에서 죽은
    # attempt는 validate sidecar를 남기지 못해, 그 전 attempt의 게이트
    # 피드백이 다음 시도에 닿지 않았다 (run 39903110797 실측: attempt 1의
    # BODY-LENGTH ×6이 attempt 2의 스키마 sidecar에 밀려 attempt 3에
    # 미전달 → 같은 짧은 문단이 재발). 파일명의 attempt 번호로 이전
    # sidecar들을 찾아 시간순으로 합치고 중복을 제거한다 (fail-soft).
    try:
        _p = Path(sidecar)
        _m = re.search(r"\.attempt(\d+)\.json$", _p.name)
        if _m and int(_m.group(1)) > 1:
            _seen = {json.dumps(e, sort_keys=True, ensure_ascii=False) for e in errors}
            _earlier: list[dict] = []
            for _k in range(1, int(_m.group(1))):
                _prev = _p.with_name(re.sub(r"\.attempt\d+\.json$",
                                            f".attempt{_k}.json", _p.name))
                try:
                    _prep = json.loads(_prev.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for _e in _prep.get("errors") or []:
                    if not isinstance(_e, dict):
                        continue
                    _key = json.dumps(_e, sort_keys=True, ensure_ascii=False)
                    if _key not in _seen:
                        _seen.add(_key)
                        _earlier.append(_e)
            errors = _earlier + errors
    except Exception:
        pass
    blocks: list[str] = []
    for e in errors:
        if not isinstance(e, dict):
            continue
        if e.get("code") == "HEADLINE-DUP":
            paths = e.get("fields")
            if isinstance(paths, list) and len(paths) == 2 and all(
                isinstance(p, str) and re.fullmatch(r"(?:briefing\[[0-9]+\]\.headline|analysis\[[0-9]+\]\.title)", p)
                for p in paths
            ):
                blocks.append(
                    f"- 이전 초안에서 {paths[1]} 제목이 {paths[0]} 제목과 중복됐습니다. 새 초안은 순서가 달라질 수 있으니 "
                    "위치만 보고 고치지 말고 제목들을 다시 비교하세요. 이미 다르면 그대로 두세요. 중복이 남았다면 항목을 삭제하지 말고 "
                    "해당 출처가 뒷받침하는 사실로 두 제목을 구별하세요. 새로운 주장을 만들지 마세요."
                )
            continue
        # P15: 분석 개수 하한 미달 — 없는 briefing id를 짚어 정확히 채우게 한다.
        if e.get("code") == "ANALYSIS-COUNT":
            missing = ", ".join(str(x) for x in (e.get("missing_ids") or [])) or "상위 briefing"
            blocks.append(
                f"- analysis가 {e.get('n_analysis')}개뿐입니다. briefing {e.get('n_briefing')}개 기준 "
                f"최소 {e.get('required')}개가 필요하며, 미달이면 호 전체가 폐기됩니다.\n"
                f"  analysis가 없는 briefing({missing}) 중 중요도 순으로 골라 analysis를 추가하세요. "
                "기존 analysis는 그대로 두고, 추가분도 같은 규칙(bullets 3·body 600자 이상·sources는 그 이야기의 아이템만)을 지킵니다."
            )
            continue
        # P10: 스키마 에러도 피드백에 포함 (normalize 합성 금지의 반대급부).
        if e.get("code") == "SCHEMA-001":
            blocks.append(
                f'- 스키마 오류: {e.get("message") or "필수 키 누락"}\n'
                "  없는 값을 지어내거나 다른 키에서 복제하지 말고, 입력에 있는 값으로만 채웁니다."
            )
            continue
        # P44: keynums 개수 스키마 오류 피드백 (SCHEMA-001과 같은 패턴).
        if e.get("code") == "SCHEMA-KEYNUMS":
            blocks.append(
                f"- keynums가 {e.get('n_keynums')}개뿐입니다. keynums는 3~16개가 필요합니다.\n"
                "  keynums는 analysis로 작성한 기사의 본문·bullets에 실제로 등장하는 수치에서만 뽑습니다. "
                "analysis가 없는 이야기의 수치나 숫자가 없는 값은 넣지 마세요."
            )
            continue
        # P10c: sources 누락 피드백 (10/22 회귀 대응).
        if e.get("code") == "SOURCES-MISSING":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 sources가 비어 있습니다. 비어 있으면 호 전체가 폐기됩니다.\n'
                '  입력 buckets에서 이 기사가 다루는 바로 그 이야기의 아이템을 골라\n'
                '  sources에 [{"url": "<실제 링크>"}] 형태로 넣으세요. 다른 이야기의 아이템으로 채우지 마세요.\n'
                "  URL은 입력에 있는 것을 한 글자도 바꾸지 않고 그대로 복사하고, 지어내지 마세요."
            )
            continue
        # P22 (5차 평가 P4c): 출처 얇음 — coverage≥2인 이야기인데 출처가 1개뿐이다.
        if e.get("code") == "SOURCES-THIN":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 sources가 1개뿐인데, 이 이야기는 {e.get("coverage")}개 매체가 다뤘습니다.\n'
                '  입력 buckets에서 같은 이야기의 다른 매체 아이템을 찾아 sources에 하나 더 넣으세요. '
                '다른 이야기의 아이템으로 채우지 마세요.\n'
                "  URL은 입력에 있는 것을 한 글자도 바꾸지 않고 그대로 복사하고, 지어내지 마세요."
            )
            continue
        # P31: 영어 규모 단위 잔존 — 한국어 단위로 환산해 다시 쓰게 한다.
        if e.get("code") == "UNIT-EN":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            samples = ", ".join(str(x) for x in (e.get("samples") or []))
            blocks.append(
                f'- analysis id "{aid}"에 영어 규모 단위 표기({samples})가 남아 있습니다.\n'
                "  한국어 단위로 환산해 다시 쓰세요 (1 billion = 10억, 1 million = 100만, $7.5B → 75억 달러). "
                "크기와 통화는 원문 그대로 유지하고, 통화가 없는 규모는 숫자 단위만 환산하세요."
            )
            continue
        # P23 (5차 평가 P5): 본문 밀도 부족 — 숫자를 새로 만들지 말고
        # 배경·맥락·측정 조건·비교를 완전한 문장으로 덧붙이게 한다.
        if e.get("code") == "BODY-TOTAL":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            _len = e.get("length") if isinstance(e.get("length"), int) else 0
            _need = max(0, 680 - _len)
            _sents = max(1, -(-_need // 85)) if _need else 1
            _paras = e.get("paragraph_lengths") or []
            _para_txt = (f" 문단별 길이는 {'/'.join(str(x) for x in _paras)}자입니다."
                         if _paras else "")
            blocks.append(
                f'- analysis id "{aid}"의 본문이 {_len}자뿐입니다. 목표 680자까지 '
                f"{_need}자가 부족합니다.{_para_txt}\n"
                f"  완전한 문장 {_sents}개(약 {_sents * 85}자)를 둘째·셋째 문단에 나눠 더하세요. "
                "입력에 있는 사실만으로 배경·맥락·측정 조건·비교를 쓰세요. "
                "숫자는 새로 만들지 말고 number_mentions에 있는 값만 쓰고, 문단을 쪼개 개수로 채우지 마세요.\n"
                "  숫자 관련 지적이 함께 있다면, 숫자를 지우기보다 입력에 근거한 숫자만 남기는 것을 우선합니다."
            )
            continue
        # P11: 빈 시사점 피드백 (EMPTY-001).
        if e.get("code") == "EMPTY-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 takeaway(시사점)가 비어 있습니다. 비어 있으면 호 전체가 폐기됩니다.\n'
                "  입력에 있는 사실만으로 두 문장(판단 + 다음 행동)을 채우세요. 없는 값은 지어내지 마세요."
            )
            continue
        # P11: 템플릿 문구 피드백 (TPL-001) — 해당 문구는 앵커 방지를 위해 인용하지 않는다.
        if e.get("code") == "TPL-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 takeaway/body에 정형화된 템플릿 문구가 들어갔습니다.\n'
                "  그 문장을 지우고, 이 기사의 입력 내용에 근거한 구체적인 문장으로 다시 쓰세요."
            )
            continue
        # P11: 시사점 반복 피드백 (TAKEAWAY-DUP / TAKEAWAY-TPL).
        if e.get("code") in ("TAKEAWAY-DUP", "TAKEAWAY-TPL"):
            blocks.append(
                "- 여러 기사의 takeaway(시사점)가 서로 비슷하거나 같은 구조로 반복됐습니다.\n"
                "  각 시사점을 그 기사만의 판단과 다음 행동으로, 문장 구조도 서로 다르게 다시 쓰세요."
            )
            continue
        # P11: 출처 도메인 편중 피드백 (QUOTA-001).
        if e.get("code") == "QUOTA-001":
            dom = e.get("domain") or "특정 도메인"
            blocks.append(
                f"- 출처 도메인 {dom}이(가) 전체 분석의 절반을 넘게 쓰였습니다.\n"
                "  일부 기사는 입력 buckets의 다른 도메인 출처로 교체하세요. 한 도메인이 절반을 넘으면 호 전체가 폐기됩니다."
            )
            continue
        # P14: 오타·깨진 문자 피드백 (TYPO-001).
        if e.get("code") == "TYPO-001":
            blocks.append(
                f"- {e.get('loc') or '본문'}에 깨진 문자·오타 '{e.get('token') or ''}'가 있습니다.\n"
                "  입력 원문의 표기 그대로 고쳐 쓰세요. 비슷한 다른 단어로 바꾸거나 없는 단어를 만들지 마세요.\n"
                "  한자가 섞인 경우면 같은 뜻의 한글 단어로 풀어 쓰세요 (예: 재集结 → 다시 모임).\n"
                "  한글 뒤에 영문 소문자가 붙은 혼합 표기(예: 번nings)면 통째로 영문(Bunnings)이나 한글(번닝스)로 고치고, '...' 자기수정 흔적은 쓰다 만 부분을 지우고 완성된 단어만 남기세요."
            )
            continue
        # P16: keynums-기사 단절 피드백 (KEYNUMS-LINK). 홈 카드 수치가 어떤
        # analysis에도 없으면 카드→기사 동선이 끊긴다. 대상 수치는 이미 출력된
        # keynums 값이라 앵커 문제가 없다 (고칠 대상 그 자체를 짚는 것).
        if e.get("code") == "KEYNUMS-LINK":
            blocks.append(
                f"- keynums의 '{e.get('val') or ''}'가 어떤 analysis 기사에도 등장하지 않습니다. "
                "홈 카드와 기사가 어긋나면 호 전체가 폐기됩니다.\n"
                "  그 keynums 항목을 삭제하거나, analysis 본문·bullets에 실제로 있는 수치로 교체하세요. "
                "keynums는 analysis로 작성한 기사의 수치에서만 뽑습니다."
            )
            continue
        # P24: keynums 의미 오류 피드백 (KEYNUMS-SEMANTIC). run #99에서 이
        # 에러가 sidecar에 실리지 않아 재시도가 같은 깨진 항목을 반복했다.
        # 사유별로 처방을 나눈다 — lab/sub는 고칠 대상 그 자체라 인용한다.
        if e.get("code") == "KEYNUMS-SEMANTIC":
            idx = e.get("keynum_index")
            reason = e.get("reason")
            if reason == "val-no-number":
                blocks.append(
                    f"- keynums[{idx}]의 val '{e.get('val') or ''}'에 숫자가 없습니다. "
                    "이대로면 호 전체가 폐기됩니다.\n"
                    "  그 항목을 삭제하거나, val을 analysis 본문·bullets에 실제로 있는 "
                    "수치로 교체하세요."
                )
            elif reason in ("lab-feed-name", "lab-domain-only", "lab-empty"):
                blocks.append(
                    f"- keynums[{idx}]의 lab '{e.get('lab') or ''}'이(가) 잘못됐습니다. "
                    "피드명·매체명·도메인만으로는 lab이 될 수 없습니다.\n"
                    "  lab에는 그 수치가 무엇을 뜻하는지 지표 이름으로 쓰세요 "
                    "(예: '취약점 공개 기한', '분기 매출')."
                )
            elif reason == "sub-internal":
                blocks.append(
                    f"- keynums[{idx}]의 sub에 편집 내부 문구가 들어갔습니다.\n"
                    "  sub는 독자에게 보이는 설명 문장으로 다시 쓰세요. "
                    "수집·초안 같은 내부 작업 표현은 빼세요."
                )
            else:  # not-object 등
                blocks.append(
                    f"- keynums[{idx}] 항목의 형식이 잘못됐습니다.\n"
                    '  {"val": "수치", "lab": "지표 이름", "sub": "독자에게 보이는 설명"} '
                    "형태의 객체로 쓰세요."
                )
            continue
        # P17: 톱뉴스 누락 피드백 (MUST-COVER). 빠진 이야기를 제목으로 짚어
        # 다음 attempt가 그 이야기를 analysis로 승격하게 한다.
        if e.get("code") == "MUST-COVER":
            blocks.append(
                f"- 당일 톱뉴스 '{e.get('title') or ''}' (coverage {e.get('coverage')})가 "
                "analysis에 없습니다. 빠지면 호 전체가 폐기됩니다.\n"
                "  해당 must_cover의 evidence에서 이 이야기의 아이템을 찾아 analysis로 작성하고, "
                "sources에는 그 이야기의 아이템 URL을 넣으세요. briefing에만 있고 "
                "analysis가 없으면 analysis로 승격하세요."
            )
            continue
        # P17: 불릿 병합 비문 피드백 (BODY-FRAG). 조각 문장의 꼬리를 인용해
        # 어느 문단이 문제인지 짚는다 (고칠 대상 그 자체라 앵커 문제 없음).
        if e.get("code") == "BODY-FRAG":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 body 문단이 "…{e.get("tail") or ""}"처럼 '
                "문장으로 끝나지 않는 조각 문장으로 끝났습니다.\n"
                "  불릿 문구를 문단 끝에 이어붙이지 말고, 그 문단을 완전한 문장"
                "(…입니다/…됩니다 + 마침표)으로 고쳐 쓰세요. 내용을 늘리려면 "
                "새 문장을 온전하게 추가하세요."
            )
            continue
        # P17b: 본문 문단 길이 피드백 (BODY-LENGTH). 80자 미만 문단은 발행이
        # 차단된다 — 짧은 전망 문단이 반복해서 걸렸다. 늘리는 방법은 완전한
        # 문장 추가뿐이며, 불릿 이어붙이기는 BODY-FRAG로 다시 차단된다.
        if e.get("code") == "BODY-LENGTH":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 body 문단 하나가 {e.get("length")}자로 '
                "80자 미만입니다. 짧으면 호 전체가 폐기됩니다.\n"
                "  그 문단에 배경·맥락·비교를 완전한 문장으로 덧붙여 80자 이상으로 "
                "쓰세요. 불릿 문구를 이어붙이거나 같은 문장을 반복하면 안 됩니다."
            )
            continue
        # P20: 깊이 슬롯 피드백 (DEPTH). check()의 bag 에러는 sidecar에
        # 실리지 않아 재시도가 눈먼 채로 같은 실패를 반복했다 (2026-11-11호:
        # analysis[0]의 numbers+why 미충족이 attempt 2·3 연속 재발).
        # 슬롯별 처방을 함께 준다 — numbers는 입력 수치, why는 중요성 문장이다.
        if e.get("code") == "DEPTH":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            missing = e.get("missing") or []
            hints = []
            if "numbers" in missing:
                hints.append("본문·bullets에 입력의 수치를 2개 이상 넣으세요 (number_mentions 목록의 값을 그대로 쓰면 됩니다)")
            if "why" in missing:
                hints.append("takeaway에 이 소식이 왜 중요한지(영향·의미)를 한 문장으로 쓰세요")
            if "what" in missing:
                hints.append("body 첫 문단을 30자 이상으로 쓰세요")
            if "context" in missing:
                hints.append("body를 2개 문단 이상으로 쓰고, 둘째 문단에 배경·맥락을 쓰세요")
            if "limits" in missing:
                hints.append("본문에 한계·반론을 한 문장 넣으세요 ('다만', '아직 확인되지 않았다' 등)")
            blocks.append(
                f'- analysis id "{aid}"의 깊이 슬롯이 {len(missing)}개 비었습니다 ({", ".join(missing)}). '
                "2개 이상 비면 호 전체가 폐기됩니다.\n"
                + "  " + " / ".join(hints)
            )
            continue
        # P20: 브리핑 요약 중복 피드백 (DUP-001). summary가 headline과 거의
        # 같으면 발행이 차단된다 — 11/11호 attempt 3의 최종 차단 사유 중 하나.
        if e.get("code") == "DUP-001":
            idx = e.get("briefing_index")
            blocks.append(
                f"- briefing[{idx}]의 summary가 headline과 거의 같습니다. "
                "호 전체가 폐기됩니다.\n"
                "  summary를 headline과 다른 정보(수치·배경·전개)로 다시 쓰세요. "
                "headline 문장을 그대로 옮기면 안 됩니다."
            )
            continue
        # P32 0단계: 출처 정합성 피드백 (SRC-REL-001/101 · SRC-TOPIC).
        # 지금까지 이 판정은 warning 로그에만 남고 재시도에 닿지 않았다.
        # 앵커 방지: 무관 출처의 내용은 인용하지 않고 도메인만 짚는다.
        if e.get("code") == "SRC-REL-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            doms = ", ".join(e.get("domains") or []) or "타 회사 도메인"
            blocks.append(
                f'- analysis id "{aid}"의 sources가 전부 주제 회사와 무관한 '
                f"회사 도메인({doms})입니다.\n"
                "  그 출처들을 빼고, 입력 buckets에서 이 기사가 다루는 바로 그 "
                "이야기의 아이템으로 교체하세요. 맞는 아이템이 없으면 출처를 "
                "줄이세요 — 다른 이야기의 아이템으로 채우지 마세요."
            )
            continue
        if e.get("code") == "SRC-REL-101":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 출처 라벨 \'{e.get("handle") or ""}\'와 '
                f'실제 URL 도메인({e.get("domain") or ""})이 다릅니다.\n'
                "  라벨이 아니라 입력 buckets의 실제 URL을 기준으로 출처를 "
                "고르세요. 라벨과 도메인이 어긋난 출처는 표기 오류이므로 "
                "교체하거나 빼세요."
            )
            continue
        if e.get("code") == "SRC-TOPIC":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 출처 중 {e.get("domain") or "일부"} '
                "출처가 본문과 무관해 보입니다 (출처 제목의 핵심 단어가 본문에 "
                "없습니다).\n"
                "  그 출처를 같은 이야기의 아이템으로 교체하거나 빼세요. "
                "다른 이야기의 아이템으로 채우지 마세요."
            )
            continue
        # P63: 유일 출처 개체 어긋남 — 분석 전체가 근거 없이 선다.
        if e.get("code") == "SRC-ENTITY-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 유일한 출처가 다른 사건의 '
                "아이템입니다 (제목 개체가 본문·id와 겹치지 않습니다). "
                "호 전체가 폐기됩니다.\n"
                "  입력 buckets에서 이 기사가 다루는 바로 그 이야기의 "
                "아이템으로 교체하세요. 맞는 아이템이 없으면 이 분석을 "
                "빼세요 — 다른 이야기의 아이템으로 채우지 마세요."
            )
            continue
        # P32 1단계: 고립 출처 피드백 (SRC-ORPHAN-001). 회사명만 겹치고
        # 사건이 다른 출처가 이 경우다 — 겹치는 회사명이 아니라 사건
        # (제품명·사건명)이 같은 아이템으로 교체하게 한다.
        if e.get("code") == "SRC-ORPHAN-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 출처 중 {e.get("domain") or "일부"} '
                "출처가 본문의 어느 문장과도 연결되지 않습니다 (고립 출처).\n"
                "  회사명만 겹치고 사건이 다른 출처입니다. 그 출처를 빼거나, "
                "본문이 다루는 바로 그 사건의 아이템으로 교체하세요."
            )
            continue
        # P33: 말투 교정 피드백 (TERM-001 · TRANS-001 · HEAD-001).
        # warning이지만 재시도에서 고쳐야 수렴한다 — 지적 위치와 처방을 준다.
        if e.get("code") == "TERM-001":
            blocks.append(
                f"- {e.get('loc') or '본문'}에서 전문용어 '{e.get('term') or ''}'가 "
                "풀이 없이 처음 등장합니다.\n"
                "  처음 등장하는 자리에서 쉬운 풀이를 붙이세요. "
                "PAN-OS(팔로알토 방화벽 운영체제)처럼 용어 뒤에 괄호로 풀거나, "
                "원격 코드 실행(RCE)처럼 한국어 풀이를 먼저 쓰고 약어를 괄호에 "
                "넣습니다. 이후 등장은 풀이 없이 써도 됩니다."
            )
            continue
        if e.get("code") == "TRANS-001":
            blocks.append(
                f"- {e.get('loc') or '본문'}에 번역투 표현 '{e.get('phrase') or ''}'가 "
                "있습니다.\n"
                f"  '{e.get('suggestion') or ''}' 형태로 한국어로 자연스럽게 "
                "고쳐 쓰세요. 영어 표현을 단어 단위로 옮긴 직역투는 쓰지 않습니다."
            )
            continue
        if e.get("code") == "HEAD-001":
            aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
            blocks.append(
                f'- analysis id "{aid}"의 제목에 강한 단정 표현 '
                f"'{e.get('marker') or ''}'가 있는데, 본문은 조건·추정을 담고 "
                "있습니다.\n"
                "  제목의 단정 수준을 본문에 맞추세요. 확인되지 않은 결과는 "
                "'입증' 대신 '확인', '가능성 제시'처럼 근거 수준에 맞는 표현으로 "
                "씁니다."
            )
            continue
        if e.get("code") != "NUMBERS-UNGROUNDED":
            continue
        aid = e.get("analysis_id") or f"analysis[{e.get('analysis_index')}]"
        fields = ", ".join(e.get("fields") or []) or "본문"
        domains = ", ".join(e.get("domains") or []) or "미상"
        allowed = e.get("allowed_raw") or []
        allowed_str = ", ".join(allowed) if allowed else "없음"
        blocks.append(
            f'- analysis id "{aid}" (출처: {domains}) — 문제 위치: {fields}\n'
            f"  이 기사에서 쓸 수 있는 수치는 다음 {len(allowed)}개뿐입니다: {allowed_str}\n"
            "  bullets·body·takeaway·extra의 '숫자+단위'는 이 목록에서 고르되, **값이 같은 한국어 표기를 써도 됩니다** "
            "(예: `$80B`→`800억`). 단, 크기가 달라지면 안 됩니다. "
            "목록에 맞는 값이 없으면 그 문장에서 숫자를 빼고 씁니다."
        )
    if not blocks:
        return ""
    return "[직전 시도 검증 결과 — 이번 출력에서 고칠 것]\n" + "\n".join(blocks)


def _write_schema_sidecar(pipe: Path, date: str, attempt: int, message: str) -> None:
    """P10: normalize의 SchemaError를 validate sidecar와 같은 형식으로 저장.
    다음 attempt의 --feedback (--json-out sidecar와 동일 포맷)으로 주입된다."""
    try:
        path = pipe / f"{date}.validate-errors.attempt{attempt}.json"
        rep = {
            "file": None,
            "date": date,
            "failed": True,
            "errors": [{"code": "SCHEMA-001", "message": message}],
        }
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[draft] schema sidecar written: {path}", flush=True)
    except Exception as e:
        print(f"WARN schema sidecar failed: {e}", file=sys.stderr)


def _balanced_span(text: str, start: int) -> str | None:
    """start 위치의 '{'에서 균형이 맞는 '}'까지의 부분 문자열.
    문자열 내부의 괄호·이스케이프를 건너뛴다. 균형이 안 맞으면 None."""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def _repair_bare_keys(text: str) -> str:
    """따옴표가 빠진 JSON 키를 수리한다 (`bullets": [` → `"bullets": [`).

    P20 실측 (2026-11-11호 재시도 슬롯 attempt 2): LLM이 키의 여는
    따옴표를 빼먹어 extract_json이 전부 실패하고 attempt가 rc=1로 죽었다.
    `{`·`,` 뒤에 오는 식별자 + `":` 형태만 고친다 — 정상 JSON에서는
    나올 수 없는 패턴이라 정상 출력에는 손대지 않는다. 마지막 수단
    후보로만 쓰므로, 원래 파싱이 되면 이 함수는 호출되지 않는다.
    """
    return re.sub(r"([,{]\s*)([A-Za-z_][A-Za-z0-9_]*)\"(\s*:)", r'\1"\2"\3', text)


def extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[: text.rfind("```")]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("model did not return JSON")
    # P18: LLM 출력 변형에 strict 파싱이 깨져 attempt가 크래시(rc=1)로
    # 죽던 문제 (실측: 10/27 'Expecting property name', 11/05 'Extra data',
    # 11/09 'Invalid control character'). 단계적으로 완화된 파싱을 시도한다:
    # 원본 구간 → 균형 구간 → 제어문자 허용(strict=False) → 트레일링 콤마
    # 제거. 전부 실패하면 기존처럼 ValueError (fail-closed 유지).
    # P20: bare-key 수리 추가 (11/11호 `bullets": [` 실측 — 위 세 단계로도
    # 안 되는 변형이라 attempt가 통째로 소모됐다).
    spans = [text[start : end + 1]]
    balanced = _balanced_span(text, start)
    if balanced and balanced != spans[0]:
        spans.append(balanced)
    variants: list[str] = []
    for cand in spans:
        variants.append(cand)
        cleaned = re.sub(r",\s*([}\]])", r"\1", cand)
        if cleaned != cand:
            variants.append(cleaned)
        repaired = _repair_bare_keys(cand)
        if repaired != cand:
            variants.append(repaired)
            repaired_cleaned = re.sub(r",\s*([}\]])", r"\1", repaired)
            if repaired_cleaned != repaired:
                variants.append(repaired_cleaned)
    for cand in variants:
        for strict in (True, False):
            try:
                return json.loads(cand, strict=strict)
            except Exception:
                pass
    raise ValueError("model did not return parseable JSON")


REPAIR_JSON_PROMPT = """당신은 '5분 AI 뉴스' JSON 수리 보조입니다. 주어진 텍스트는 초안 JSON이지만 파싱이 안 되는 상태입니다.
규칙:
- 원래 내용을 그대로 살려 유효한 JSON 객체 하나로만 고쳐서 돌려줍니다. 다른 텍스트를 덧붙이지 않습니다.
- 잘린 뒷부분은 문법에 맞게 닫되, 기존 텍스트·숫자는 임의로 바꾸거나 새로 창작하지 않습니다.
- 출력은 JSON 객체 하나만입니다."""


def _parse_or_repair_json(raw: str, chat_fn) -> tuple[dict | None, str | None]:
    """JSON 파싱 + 같은 attempt 내 재수리.

    P26: extract_json이 실패하면 attempt가 rc=1 크래시로 통째로 소모됐다
    (JSON이 깨진 샘플은 재시도해도 같은 attempt 예산을 쓴다). 수리 호출
    1회로 원본 JSON만 고쳐 다시 파싱한다. 수리도 실패하면 (None, 에러)를
    돌려 호출부가 sidecar를 남기고 rc=4로 다음 attempt에 넘기게 한다.
    chat_fn은 user 텍스트를 받아 LLM 원문 응답을 돌려주는 호출부이다.
    """
    try:
        return extract_json(raw), None
    except ValueError as e:
        err = str(e)
    try:
        repaired = chat_fn(raw)
    except Exception as e:
        print(f"[draft] JSON repair call failed: {e}", file=sys.stderr)
        return None, err
    try:
        return extract_json(repaired), None
    except ValueError as e2:
        return None, f"{err} (수리 후에도 파싱 실패: {e2})"


def slug(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9가-힣]+", "-", (s or "").lower()).strip("-")
    return (s[:36] or "s")


def _ref_table(snap: dict) -> list[dict]:
    """P10b: 수집 아이템의 결정적 테이블 (URL 역조회용).
    스냅샷 순서대로 url_core 기준 URL 중복 제거. attach_sources가
    LLM이 쓴 URL을 이 테이블에서 역조회해 canonical URL로 재조립한다.
    (LLM에게 ref 번호를 노출하는 방식은 sources 생략 회귀를 일으켜 P10b에서 폐기)"""
    seen: set[str] = set()
    table: list[dict] = []
    for it in snap.get("items") or []:
        url = it.get("url") or ""
        if not url.startswith("http") or "example.com" in url:
            continue
        key = url_core(url)
        if key in seen:
            continue
        seen.add(key)
        table.append(it)
    return table


def _common_prefix_len(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _prefix_ref(url: str, table: list[dict]) -> int | None:
    """P18: 긴 불투명 URL 복사 깨짐의 결정적 복구.

    실측 (2026-11-03호): LLM이 Google News 토큰 URL(310자)을 복사하다
    꼬리를 깨뜨려 208자만 일치 → url_core 정확 대조 실패 → 출처 전량
    탈락 → 'sources ≥1' 미달로 발행 실패. 이 패턴이 실패 run 거의
    전부에 등장한 지배 원인이었다.
    최장 공통 접두가 120자 이상이고 2위보다 16자 이상 길 때만 유일한
    복원으로 인정한다 (GNews 공통 앞부분 ~41자를 확실히 상회하는 기준).
    짧은 URL·모호한 경우는 복원하지 않는다 (오부착 방지)."""
    scored = sorted(
        ((_common_prefix_len(url, str(it.get("url") or "")), i)
         for i, it in enumerate(table)),
        reverse=True,
    )
    if not scored:
        return None
    best_len, best_i = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0
    if best_len >= 120 and best_len - second >= 16:
        print(f"attach_sources: URL 접두 복구 ({best_len}자 일치) → "
              f"{str(table[best_i].get('title') or '')[:50]}")
        return best_i
    return None


_FUNC_WORDS = {
    "for", "with", "from", "into", "over", "after", "about", "says",
    "how", "why", "what", "will", "can", "are", "was", "has", "its",
    "the", "and", "new",
    # P51: 닫힌 부류 기능어 — 본문 겹침·희귀 토큰 판정의 식별 신호가
    # 될 수 없다. "not"이 빠진 탓에 12-06호 황 증언 분석의 Axios 암호화
    # 기사가 첫 출처와 "not" 공유만으로 희귀 토큰 판정을 통과했다.
    "not", "is", "were", "be", "been", "being", "do", "does", "did",
    "have", "had", "a", "an", "of", "to", "in", "on", "at", "by", "as",
    "it", "this", "that", "than", "then", "but", "or", "if", "so", "no",
    "nor", "up", "out", "off", "per", "via", "vs", "he", "she", "we",
    "they", "you", "his", "her", "their", "our", "your", "my", "me",
    "him", "us", "them", "who", "whom", "which", "when", "where",
    "while", "also", "more", "most", "other", "some", "any", "all",
}


def _src_title_tokens(title) -> set[str]:
    """출처 아이템 제목의 핵심 토큰 (영문 3자+). 판정 불가한 제목은 빈 집합.

    P51: 기능어와 '000' 같은 0뿐인 숫자 토큰은 핵심 토큰에서 제외한다.
    12-06호 실측 — (1) Axios 암호화 기사가 본문 인용구 '(tone at the top)'
    속 'the'와 겹쳐 황 증언 분석에 살았고, (2) 야후 주식 기사가 '$10,000'의
    '000'과 본문 '28,000건'의 '000' 부분 문자열 겹침으로 딥마인드 Lean
    분석에 붙었다. 12-07호 초안에서는 울워스 기사가 같은 '000' 구멍으로
    맨리프 분석에 섞였다. 기능어·0뿐인 토큰은 어떤 제목에도 나올 수 있어
    식별 신호가 안 된다. 단, '100'(나스닥 100) 같은 실제 숫자는 식별
    신호가 될 수 있어 남긴다 — 12-05호 배런스·나스닥 기사는 본문
    '나스닥 100'과의 '100' 겹침으로 붙은 정상 출처다."""
    return {t for t in _sim_tokens(title)
            if len(t) >= 3 and t.isascii()
            and t not in _FUNC_WORDS
            and not (t.isdigit() and set(t) == {"0"})}


# P63: 개체 대조에서 식별 신호로 치지 않는 약한 토큰 — 국가명·규모어·
# 직함·일반 조직어. 실측 (2026-12-25~27호, 무관 출처 사흘 연속):
# (1) KFC 재팬 분석에 솜포 유출 기사가 첫 출처와 'japan·million' 공유만으로
# 희귀 토큰 판정을 통과했고, (2) 마이넘버 분석에 일본 우체국은행 송금
# 침해 기사가 'japan' 공유만으로 통과했으며, (3) 오마하 랜섬웨어 분석에
# MS CEO 기사가 본문의 'ceo' 한 단어 겹침으로 살았다. 국가명·규모어·
# 직함은 같은 나라·같은 종류의 다른 사건 기사끼리도 공유하므로 개체
# 식별 신호가 아니다. 같은 이야기의 교차보도는 회사·제품·사건명을
# 공유하므로 이 제외가 정상 출처를 막지 않는다. 도시·주 이름(omaha,
# alberta 등)은 사건 개체일 수 있어 남긴다.
_WEAK_ENTITY_TOKENS = {
    "japan", "japans", "japanese", "korea", "korean", "china", "chinese",
    "india", "indian", "singapore", "taiwan", "hong", "kong", "australia",
    "australian", "canada", "canadian", "america", "american", "europe",
    "european", "britain", "british", "england", "france", "french",
    "germany", "german", "russia", "russian", "ukraine", "israel",
    "israeli", "iran", "turkey", "brazil", "mexico", "spain", "italy",
    "netherlands", "dutch", "swiss", "switzerland", "sweden", "norway",
    "denmark", "finland", "poland", "polish", "vietnam", "thailand",
    "indonesia", "philippines", "malaysia", "pakistan", "bangladesh",
    "egypt", "nigeria", "kenya", "africa", "south", "north",
    "million", "billion", "trillion",
    "ceo", "chief", "president", "chairman", "founder", "executive",
    "boss", "bank", "post", "insurance", "giant",
}

# P53: 본문 겹침에서 제외할 일반 토큰. _SIG_STOPLIST에서 회사명만 빼고
# (회사명 겹침은 P52 결정대로 1차 선택에서 유지 — theblock 사례) 취약점
# 종류 약어·일반어를 더한다. 실측 (2026-12-12호): Citrix NetScaler 패치
# 기사가 IIS 분석 본문의 'RCE' 한 단어와 겹친다는 이유로 출처로 살았다.
# RCE·XSS·CVE·CVSS 같은 약어와 zero-day·authentication bypass 같은
# 일반어는 어떤 보안 기사에도 나올 수 있어 식별 신호가 아니다. 같은
# 이야기의 두 보도는 회사·제품명을 공유하므로 이 제외가 정상 교차보도를
# 막지 않는다.
_GENERIC_TOPIC_TOKENS = (_SIG_STOPLIST - {
    "openai", "anthropic", "google", "microsoft", "meta", "nvidia",
}) | {
    "rce", "xss", "csrf", "ssrf", "sqli", "xxe", "idor", "dos", "ddos",
    "cve", "cvss", "zero", "day", "authentication", "bypass",
    "remote", "code", "execution", "unauthenticated", "privilege",
    "escalation", "overflow", "injection",
    "allow", "allows", "allowed", "could", "may", "might",
    "details", "published", "fix", "fixes", "fixed", "patched",
    "patching", "release", "releases", "released",
} | _WEAK_ENTITY_TOKENS


def _source_overlap(a: dict, item: dict) -> int:
    """analysis 텍스트와 출처 아이템 제목의 핵심 토큰 겹침 수.

    P16: 출처-주장 연결의 결정적 백스톱. 한국어 본문에는 영문 고유명사
    (회사명·제품명)가 그대로 등장하므로, 제목 토큰이 본문에 하나도 없으면
    그 출처는 다른 이야기의 아이템일 가능성이 높다.
    P53: 일반 토큰(RCE·patch 등)만 겹치는 것은 겹침으로 세지 않는다."""
    toks = _src_title_tokens(item.get("title"))
    if not toks:
        return 1  # 판정 불가(제목에 영문 토큰 없음) → 무관으로 보지 않는다
    toks -= _GENERIC_TOPIC_TOKENS
    if not toks:
        return 0  # 제목이 일반어뿐이면 식별 근거가 없다
    # P27: ID 폴백 제목("2. nvidia-china-chips")은 겹침 계산에서 제외한다.
    # 폴백 제목의 영문 토큰이 본문과 무관하게 겹침을 만들어, 잘못 복사된
    # 출처를 "관련 있음"으로 살려낸다 (2026-11-20호 attempt 3).
    text = _analysis_text(a, include_title=not _title_is_id_fallback(a)).lower()
    return sum(1 for t in toks if t in text)


def _source_overlap_specific(a: dict, item: dict) -> int:
    """P52: 식별 토큰만의 본문 겹침 수. _source_overlap은 회사명
    (microsoft 등) 하나만 겹쳐도 1을 세는데, 같은 회사 다른 제품의
    기사도 그걸로 '관련 있음'이 된다 (2026-12-08호 실측: Exchange
    Server 제로데이 기사가 본문의 'Microsoft'와 겹쳐 Azure APIM 분석의
    1차 보충 출처로 붙었다). 보충(추가)은 유지(1차 선택)보다 엄격해야
    하므로 1차 보충 게이트에서만 이 값을 쓴다 — 1차 선택 필터는 기존
    겹침을 유지한다 (같은 이야기인데 제목 문구가 크게 달라 회사명만
    겹치는 경우 — 12-08호 암호 분석의 theblock 기사 — 를 떨어뜨리지
    않게)."""
    toks = _src_title_tokens(item.get("title")) - _RARE_STOPLIST
    if not toks:
        return 0
    text = _analysis_text(a, include_title=not _title_is_id_fallback(a)).lower()
    return sum(1 for t in toks if t in text)


def _title_df(snap: dict) -> tuple[dict[str, int], int]:
    """스냅샷 제목 전체에서 핵심 토큰의 등장 아이템 수 (희귀도 계산용)."""
    df: dict[str, int] = {}
    items = (snap or {}).get("items") or []
    for it in items:
        for t in _src_title_tokens(it.get("title")):
            df[t] = df.get(t, 0) + 1
    return df, len(items)


# P48: 희귀 토큰 판정에서 제외할 일반어. _SIG_STOPLIST(서명 토큰용)에
# 보도 동사·사건 일반어를 더한다. _sim_tokens는 어미 정규화를 안 하므로
# 시제·수 변형도 함께 적는다.
# 실측 (2026-11-30호): 칼리지보드 분석에 룬스케이프 침해 기사 3건이
# 'confirms·data·breach·password' 공유만으로 희귀 토큰 판정을 통과해
# 출처로 붙었다. 같은 종류의 사건(유출·비밀번호 변경)을 다룬 다른
# 이야기는 이런 일반어를 공유하므로, 제품명·회사명 같은 식별 토큰만
# 신호로 남긴다. 같은 이야기의 두 기사는 식별 토큰(회사·제품명)을
# 공유하므로 이 제외가 정상 교차보도를 막지 않는다.
_RARE_STOPLIST = _SIG_STOPLIST | {
    "confirm", "confirms", "confirmed", "confirming",
    "announce", "announces", "announced", "announcing",
    "reveal", "reveals", "revealed", "revealing",
    "unveil", "unveils", "unveiled",
    "urge", "urges", "urged", "urging",
    "say", "says",
    "data", "password", "passwords", "change", "changes",
    "leak", "leaks", "leaked", "leaking",
    "records", "record", "customers", "customer",
    "users", "user", "exposed", "exposes", "exposure",
    "suffers", "suffer", "suffered", "stolen", "compromised",
    # P62: 사건 일반 동사의 빠진 변형 — affected·exposed·compromised는
    # 있었지만 affecting·exposing 같은 -ing 변형이 빠져 있었다.
    # 2026-12-26호 실측: KFC 일본 유출 분석에 스위스 철도 자회사 유출
    # 기사가 'affecting' 공유만으로 희귀 토큰 판정을 통과해 붙었다.
    "affect", "affects", "affecting",
    "expose", "exposing", "compromise", "compromising",
    "incident", "incidents", "affected", "victims", "victim",
    "launch", "launches", "launched", "introduce", "introduces",
    "introduced", "hit", "hits", "target", "targets", "targeted",
    # P52: 소송·합의 일반어 — 같은 종류의 법적 절차(집단소송·합의)를
    # 다룬 다른 사건의 기사끼리도 공유하는 단어라, 식별 토큰만 신호로
    # 남긴다. 2026-12-08호 실측: Legacy Professionals 합의 분석에
    # 뉴욕 로펌 집단소송·Paramount 집단소송·VNA 합의 기사 3건이
    # 'class·action·settlement' 공유만으로 희귀 토큰 판정을 통과했다.
    # 같은 이야기의 두 보도는 당사자명(Legacy 등)을 공유하므로 이 제외가
    # 정상 교차보도를 막지 않는다.
    "class", "action", "actions",
    "lawsuit", "lawsuits", "suit", "suits",
    "settlement", "settlements",
    "complaint", "complaints", "court", "courts",
    # P53: 취약점 종류 약어·일반어 — 2026-12-12호 Citrix 기사가 본문
    # 'RCE' 겹침으로 식별 겹침(_source_overlap_specific)까지 통과했다.
    # _GENERIC_TOPIC_TOKENS와 같은 집합을 희귀 토큰 판정에서도 뺀다
    # (회사명은 _SIG_STOPLIST로 이미 빠져 있다).
} | _GENERIC_TOPIC_TOKENS


def _shares_rare_token(item: dict, first: dict,
                       df: dict[str, int], n_snap: int) -> bool:
    """두 아이템 제목이 희귀 토큰(제품명 등)을 공유하는가.

    P16b: 같은 이야기의 다른 매체 기사는 제목 문구가 크게 달라도 제품명
    같은 희귀 토큰은 공유한다. 흔한 단어(회사명 등)만 겹치면 같은
    이야기로 보지 않는다. 기능어(for 등) 공유는 신호로 치지 않는다.
    P48: 보도 동사·사건 일반어(confirms·data·password 등) 공유도 신호로
    치지 않는다 — 다른 사건의 기사끼리도 공유하는 단어라, 희귀 토큰
    판정이 무관한 출처를 살려낸다 (2026-11-30호 실측)."""
    shared = (_src_title_tokens(item.get("title"))
              & _src_title_tokens(first.get("title"))) \
        - _FUNC_WORDS - _RARE_STOPLIST
    if not shared:
        return False
    thresh = max(3, int(0.05 * n_snap))
    return any(df.get(t, 0) <= thresh for t in shared)


def _entity_tokens(item: dict) -> set[str]:
    """P63: 출처 제목의 개체 토큰 — 회사·제품·인물·사건명 후보.

    약한 토큰(국가명·규모어·직함)과 일반어·기능어·숫자를 뺀다.
    회사명(openai 등)은 _RARE_STOPLIST와 달리 개체로 남긴다."""
    generic = (_RARE_STOPLIST | _GENERIC_TOPIC_TOKENS) - {
        "openai", "anthropic", "google", "microsoft", "meta", "nvidia",
    }
    return {t for t in _src_title_tokens(item.get("title"))
            if t not in _WEAK_ENTITY_TOKENS
            and t not in generic
            and not t.isdigit() and len(t) <= 18
            # 기사 ID 같은 영숫자 혼합 토큰은 개체가 아니다.
            and not (len(t) >= 6 and any(c.isdigit() for c in t)
                     and any(c.isalpha() for c in t))}


def _entity_disjoint(a: dict, cand: dict, others: list[dict]) -> bool:
    """P63: 후보 출처의 개체가 이 분석의 개체와 전혀 겹치지 않는가.

    본문이 무관한 개체를 언급해 버리면 본문 겹침 판정은 통과하므로
    (12-27호 마이넘버 본문이 우체국은행을 이어 붙인 사례), 후보 제목의
    개체 토큰이 다른 출처들의 개체·분석 id 토큰과 하나도 겹치지 않고
    본문 겹침도 약한 토큰뿐이면 별개 사건으로 본다. 개체 토큰이 비거나
    대조 대상이 없으면 판정 불가로 False (오탐 방지). 공식 문서(doc)는
    제목이 일반어뿐인 경우가 많아 호출 쪽에서 제외한다."""
    cand_ent = _entity_tokens(cand)
    if not cand_ent:
        return False
    anchor_ent: set[str] = set()
    for o in others:
        anchor_ent |= _entity_tokens(o)
    anchor_ent |= {t for t in re.split(r"[^a-z0-9]+", str(a.get("id") or ""))
                   if t and t not in _WEAK_ENTITY_TOKENS}
    if not anchor_ent:
        return False
    # P65: 큰 회사명만 겹치는 것은 개체 일치로 보지 않는다.
    # 2027-01-02호 실측: Grok 5 분석에 Anthropic Sift 전송 기사가
    # 붙었다 — 다른 출처 제목의 순위 비교 문구('behind only Anthropic
    # and OpenAI')와 본문의 경쟁사 언급 때문에 개체 대조가 시작조차
    # 안 됐다. 후보에 회사명 아닌 개체가 둘 이상 있고 그 어느 것도
    # 앵커와 겹치지 않으면, 본문이 구체 개체(claude·sift 등)를
    # 언급할 때만 살린다. 제목이 얇은 정상 출처(회사명+개체 1개)는
    # 기존대로 회사명 겹침으로 유지한다.
    companies = {"openai", "anthropic", "google", "microsoft",
                 "meta", "nvidia"}
    shared = cand_ent & anchor_ent
    if shared - companies:
        return False
    # 두 회사가 함께 주인공인 사건(공동 성명·공동 연구)은 제목 문구가
    # 달라도 회사명 두 개 겹침이 식별 신호다 (P49·P52 비회귀 실측).
    if len(shared & companies) >= 2:
        return False
    if shared and len(cand_ent - companies) < 2:
        return False
    toks = _src_title_tokens(cand.get("title")) - _GENERIC_TOPIC_TOKENS
    text = _analysis_text(a, include_title=True).lower()
    matched = {t for t in toks if t in text}
    return matched <= (_WEAK_ENTITY_TOKENS | companies)


def payload_items(items: list[dict], limit: int = 6) -> list[tuple[dict, int]]:
    """P16: 버킷 페이로드 선별. 같은 이야기는 대표 1개만 싣고, 교차보도
    (coverage) 높은 이야기부터, 동률이면 최신순으로 채운다.

    기존의 수집 순서 앞 5개 절단은 톱뉴스를 버킷 뒤쪽에 묻었다
    (2026-10-23 실측: Claude Duet는 anthropic 버킷 8번째, PHP 보안
    뉴스는 openai 버킷 16번째에서 절단).

    P22 (5차 평가 P4c): coverage≥2 그룹은 대표 2개까지 노출해 LLM이 1차
    선택부터 교차보도를 넣을 수 있게 한다. 상한은 5→6으로 함께 올린다
    (2개 노출이 다른 이야기를 밀어내지 않게)."""
    reps: list[tuple[dict, int]] = []
    for g in story_groups(items):
        reps.append((g["items"][0], g["coverage"]))
        if g["coverage"] >= 2 and len(g["items"]) > 1:
            reps.append((g["items"][1], g["coverage"]))

    def _ts(it: dict) -> float:
        try:
            return datetime.fromisoformat(
                str(it.get("published") or "").replace("Z", "+00:00")
            ).timestamp()
        except ValueError:
            return 0.0

    reps.sort(key=lambda rc: (-rc[1], -_ts(rc[0])))
    return reps[:limit]


def _item_domain(it: dict) -> str:
    """QUOTA 판정용 아이템 도메인. validate._source_domain과 같은 기준 —
    GNews 아이템은 origin_url(실발행처)을 우선한다."""
    return extract_domain(str(it.get("origin_url") or it.get("url") or ""))


def _is_relay_url(url) -> bool:
    """Google News 중계(불투명 리다이렉트) 링크인가."""
    return extract_domain(str(url or "")) == "news.google.com"


# P22 (5차 평가 P4b): 집계자 피드 — HN AI / Hacker News는 외부 매체 기사
# 링크를 그대로 전달하는 집계자라, 피드명을 라벨로 쓰면 "Business Insider
# 기사가 💬 HN AI"가 된다. "The Hacker News"(보안 전문지,
# thehackernews.com)와 혼동하지 않게 정확 일치만 적용한다.
_AGGREGATOR_SOURCES = frozenset({"HN AI", "Hacker News"})


def source_entry(it: dict) -> dict:
    """P19: 수집 아이템 → 발행본 출처 항목의 결정적 조립 (라벨·kind 교정).

    기존에는 피드명("Anthropic GNews")과 피드 kind(당시 전부 doc)를 그대로
    복사해, 중계 링크까지 "1차 출처 포함" 배지를 받았다 (4차 평가 Codex P0).
    - 중계 링크: 라벨은 수집 때 저장한 발행처 이름(publisher)과 실발행처
      도메인으로 "Reuters · reuters.com" 형태. kind는 news로 강제한다
      (중계지는 원문 문서가 아니므로 doc=공식 문서가 될 수 없다).
    - 직행 링크: 라벨은 피드명(그 자체가 발행처·섹션명), kind는 아이템 kind.
    - P22: 집계자 피드(HN AI / Hacker News)에서 온 직행 링크는 피드명이
      발행처가 아니므로 URL 도메인 기준으로 라벨·kind를 교정한다.
      HN 토론 페이지 자체(news.ycombinator.com)는 talk + 피드명을 유지한다.
    """
    entry = {
        "handle": it.get("source") or "source",
        "url": it.get("url"),
        "kind": it.get("kind") or "doc",
    }
    if _is_relay_url(entry["url"]):
        entry["kind"] = "news"
        domain = extract_domain(str(it.get("origin_url") or ""))
        name = str(it.get("publisher") or "").strip()
        if name and domain:
            entry["handle"] = f"{name} · {domain}"
        elif domain:
            entry["handle"] = domain
        elif name:
            entry["handle"] = name
    elif it.get("source") in _AGGREGATOR_SOURCES:
        # P22: 집계자 피드 직행 링크 — 라벨·kind을 URL 도메인 기준으로 교정.
        dom = extract_domain(str(entry["url"] or ""))
        if dom and dom != "news.ycombinator.com":
            entry["kind"] = "news"
            name = str(it.get("publisher") or "").strip()
            entry["handle"] = f"{name} · {dom}" if name else dom
    if entry["kind"] not in KINDS:
        entry["kind"] = "doc"
    # P5: Google News <source url> 실발행처 — 검증기의 도메인 계산에 사용
    if it.get("origin_url"):
        entry["origin_url"] = it["origin_url"]
    return entry


def _story_path(url: str) -> str:
    """P49: 신디케이션 판정용 URL 경로 키 (호스트 제외).

    경로는 소문자·끝 슬래시 제거로 정규화하고, 짧은 경로(홈·섹션
    페이지, 10자 미만)는 키로 쓰지 않는다 — 서로 다른 이야기가
    짧은 경로를 공유할 수 있기 때문이다.
    """
    try:
        path = (urlparse(str(url or "")).path or "").lower().rstrip("/")
    except Exception:
        return ""
    return path if len(path) >= 10 else ""


def _is_syndication_copy(cand: dict, picked_items: list[dict]) -> bool:
    """P49/P50: cand가 이미 고른 출처 중 하나의 신디케이션 복사본인가.

    P49 — 같은 AP 통신 기사가 Gray TV 계열 지역 방송사(wymt·wtvy·
    kolotv·wrdw)처럼 여러 도메인에 동일 경로로 퍼지면, url_core(호스트+
    경로) 기준 중복 제거는 복사본 4개를 서로 다른 출처로 본다.
    2026-12-01호 anthropic-ipo 실측: 출처 4개가 전부 같은 이야기라
    실질 출처 평균이 2.57 → 2.14로 떨어졌다.
    경로만 같은 경우는 복사본으로 보지 않는다 — 서로 다른 매체가
    같은 슬러그로 자사 기사를 쓸 수 있다 (test_p31 픽스처:
    techcrunch/theverge가 같은 /nebulacore-quantumleap 경로이나
    제목이 달라 서로 다른 기사). 제목 토큰 Jaccard 0.8 이상일 때만
    같은 기사의 복사본으로 본다.

    P50 — 경로가 달라도 제목이 사실상 같으면 같은 기사다. 2026-12-04호
    anthropic-stock-high 실측: 야후파이낸스 재게시본이 모틀리풀 원문과
    제목이 토큰까지 동일하나("Prediction: Anthropic Stock Will Be Worth
    This Much by Year-End 2027", 바이라인 Adam Spatacco, The Motley
    Fool — 라이브 확인) 경로가 달라(/markets/stocks/articles/... 대
    /investing/2026/12/03/...) P49가 못 잡아 출처 4개 중 1개가 부풀려
    졌다. 경로 무관 제목 판정은 Jaccard 0.9 이상 + 양쪽 6토큰 이상일
    때만 적용한다 — 2026-10-23 수집본 223건과 2026-11-28 수집본 300건
    전수 대조에서 이 기준을 넘는 도메인 간 쌍은 19건이었고 전부 진짜
    복사본(야후↔모틀리풀·블룸버그↔야후·Gray TV 계열 등, 오탐 0건).
    제목 접두사만 같은 경우(로이터/AP, Jaccard 0.667)는 걸리지 않는다.
    제목이 없으면 판정하지 않는다 (fail-open — 함부로 버리지 않는다).
    """
    cand_toks = _story_tokens(str(cand.get("title") or ""))
    if not cand_toks:
        return False
    path = _story_path(str(cand.get("url") or ""))
    for it in picked_items:
        toks = _story_tokens(str(it.get("title") or ""))
        if not toks:
            continue
        jac = len(cand_toks & toks) / len(cand_toks | toks)
        if path and _story_path(str(it.get("url") or "")) == path:
            if jac >= 0.8:
                return True
        elif jac >= 0.9 and min(len(cand_toks), len(toks)) >= 6:
            return True
    return False


def must_cover_payload(items: list[dict], item_payload) -> list[dict]:
    """Give every required story a bounded, real source excerpt.

    The ordinary per-bucket cap can omit a required story altogether. Use the
    representative group (not the expanded match set used by validation).
    Keep at most two distinct, non-syndicated outlets. The existing validator
    still makes the final publication decision.
    """
    by_url = {str(it["url"]): it for it in items if it.get("url")}
    result = []
    for story in must_cover_stories(items):
        picks = []
        outlets = set()
        for url in story["rep_urls"]:
            it = by_url.get(url)
            if it is None:
                continue
            outlet = _outlet_key(it)
            if outlet in outlets or _is_syndication_copy(it, picks):
                continue
            picks.append(it)
            outlets.add(outlet)
            if len(picks) == 2:
                break
        result.append({
            "title": story["title"], "coverage": story["coverage"],
            "bucket": story["bucket"], "signal": story["signal"],
            "evidence": [item_payload(it, story["coverage"]) for it in picks],
        })
    return result


def attach_sources(issue: dict, snap: dict,
                   ref_table: list[dict] | None = None) -> dict:
    """P10: 결정적 소스 조립.
    LLM이 쓴 sources의 URL을 스냅샷 테이블에서 역조회해 canonical URL로
    재조립한다. 수집에 없는 URL(환각)은 버린다. ref 번호 표기도 받는다.
    위치 기반(bucket_list[i])·퍼지 매칭(_hit)은 폐지 — 주제 무관 출처가
    붙어도 통과하던 문제를 원천 제거. hollow는 빈 채로 둔다 (검증기가 판단).
    검증기 수정 불필요 (재조립된 URL은 전부 수집 URL이므로
    '수집되지 않은 URL' 게이트 통과)."""
    table = ref_table if ref_table is not None else _ref_table(snap)
    ref_by_core = {url_core(it.get("url") or ""): i for i, it in enumerate(table)}
    title_df, n_snap = _title_df(snap)  # P16b: 희귀 토큰 판정용
    analyses = issue.get("analysis") or []
    quota_cap = max(1, len(analyses) // 2)
    # P17c: 2패스 구조 — 1차 선택(LLM sources 조립 + 정합 필터)을 전부 끝낸
    # 뒤 도메인 카운트를 시드하고, 그다음에 보충한다. 1패스로 보충하던
    # 시절에는 앞 분석에 붙인 보충 뒤에 뒤 분석의 1차 선택이 같은
    # 도메인으로 겹쳐 QUOTA-001을 넘겼다 (run 39901814043 실측:
    # BleepingComputer 보충 2건 + 1차 선택 2건 = 7개 중 4개, 57%).
    states: list[tuple[dict, list, list]] = []
    # P58: 분석 간 출처 URL 소유 — 먼저 붙은 분석이 URL을 소유한다.
    # 2026-12-21호 실측: anthropic-declaud의 CNBC 앤스로픽 기사가
    # senate-chips의 두 번째 출처로도 붙었다. 본문 마지막 문단이 그
    # 소식을 '별개 소식'으로 언급해 P16 겹침 필터를 통과했고, 중복
    # 제거는 분석 내부(used)에서만 동작해 분석 간 중복은 남았다.
    # 같은 기사가 두 분석의 출처로 세어지면 출처 평균이 부풀려진다.
    claimed: dict[str, str] = {}
    for a in analyses:
        picked = []
        picked_items: list[dict] = []
        used: set[int] = set()
        for s in a.get("sources") or []:
            ref = None
            url = ""
            if isinstance(s, dict):
                # legacy 호환: ref 키 직접 표기 (P10b 이후 프롬프트 금지 —
                # 프로덕션 LLM 경로에서는 도달하지 않음)
                ref = s.get("ref")
                if ref is None:
                    # 구형/직접 URL 표기 호환: 테이블에서 역조회
                    url = _text(s.get("url") or s.get("href") or s.get("link"))
            elif isinstance(s, (int, float)):
                ref = int(s)
            elif isinstance(s, str):
                # P18: LLM이 {"url": ...}가 아니라 URL 문자열만 나열하는
                # 형태도 수용한다 (형식 변형으로 출처가 전량 탈락하던 문제).
                url = s.strip()
            if ref is None and url.startswith("http") and "example.com" not in url:
                ref = ref_by_core.get(url_core(url))
                if ref is None:
                    # P18: 정확 대조 실패 시 접두 복구 (긴 토큰 URL 복사 깨짐)
                    ref = _prefix_ref(url, table)
            if not isinstance(ref, int) or ref in used or not (0 <= ref < len(table)):
                continue
            used.add(ref)
            it = table[ref]
            # P58: 다른 분석이 이미 소유한 URL은 두 번째 이후 출처로
            # 다시 붙이지 않는다. 첫 출처(앵커)로 고른 경우는 같은
            # 기사가 두 이야기의 중심일 수 있어 유지한다 — 빈 출처로
            # 만들어 호 전체를 죽이지 않기 위해서다.
            core = url_core(str(it.get("url") or ""))
            if core and core in claimed and picked:
                print(f"attach_sources: '{a.get('id')}' 분석 간 중복 출처 "
                      f"제외 (소유: {claimed[core]}): "
                      f"{str(it.get('url') or '')[:80]}")
                continue
            # P49: 신디케이션 중복 제거 — 같은 이야기가 여러 도메인에
            # 동일 경로·동일 제목으로 퍼진 경우 첫 1건만 남긴다.
            if _is_syndication_copy(it, picked_items):
                print(f"attach_sources: '{a.get('id')}' 신디케이션 중복 제외: "
                      f"{str(it.get('url') or '')[:80]}")
                continue
            picked.append(source_entry(it))
            picked_items.append(it)
            if len(picked) >= 4:
                break
        # P16: 토픽 정합 필터 — 제목 핵심 토큰이 본문에 하나도 없는 출처는
        # 다른 이야기의 아이템이 섞인 것이라 제거한다. 전부 무관이면
        # 최소 1개는 남긴다 (빈 sources 판정은 검증기 몫).
        # P16b: 본문이 고유명사를 한글로 음차하면(미네르바 등) 정작 맞는
        # 출처까지 겹침 0이 된다. 첫 출처와 희귀 토큰(그날 수집에서 드물게
        # 등장하는 제목 단어 — 제품명 등)을 공유하면 같은 이야기로 보고
        # 남긴다. 실측: Minerva 분석에 카자흐스탄 블로그가 패딩된 사례.
        if len(picked) >= 2:
            kept = []
            for i, it in enumerate(picked_items):
                # P63: 개체가 다른 출처·id와 전혀 겹치지 않으면 본문이
                # 그 개체를 언급했더라도 별개 사건으로 보고 뗀다.
                others = [x for j, x in enumerate(picked_items) if j != i]
                if i > 0 and (it.get("kind") or "") != "doc" \
                        and _entity_disjoint(a, it, others):
                    continue
                if (i == 0 or _source_overlap(a, it) > 0
                        or _shares_rare_token(it, picked_items[0], title_df, n_snap)):
                    kept.append(i)
            if kept and len(kept) < len(picked):
                dropped = [picked_items[i].get("title", "")[:50]
                           for i in range(len(picked)) if i not in kept]
                print(f"attach_sources: '{a.get('id')}' 무관 출처 제거: {dropped}")
                picked = [picked[i] for i in kept]
                picked_items = [picked_items[i] for i in kept]
        # P18: 빈 출처 복구 — LLM 출처가 전부 탈락하면 보충 패스
        # (picked_items 전제)가 동작하지 않아 그 analysis가 그대로
        # 'sources ≥1' 게이트에서 호 전체를 죽였다 (실패 run 지배 원인).
        # analysis 텍스트와 제목 토큰 겹침이 강한(≥2) 아이템이 속한
        # story group에서만 복구하고, 기준 미달이면 빈 채로 둔다
        # (fail-closed 유지 — 무관 출처를 지어 붙이지 않는다).
        if not picked:
            scored = [(_source_overlap(a, it), i) for i, it in enumerate(table)]
            strong = sorted(((ov, i) for ov, i in scored if ov >= 2),
                            reverse=True)
            if strong:
                anchor = table[strong[0][1]]
                anchor_core = url_core(str(anchor.get("url") or ""))
                group_items = [anchor]
                for g in story_groups(table):
                    if any(url_core(str(it.get("url") or "")) == anchor_core
                           for it in g["items"]):
                        group_items = g["items"]
                        break
                cands = [it for it in group_items
                         if _source_overlap(a, it) >= 1]
                cands.sort(key=lambda it: -_source_overlap(a, it))
                for it in cands:
                    if len(picked) >= 2:
                        break
                    # P58: 복구도 다른 분석이 소유한 URL을 붙이지 않는다.
                    if url_core(str(it.get("url") or "")) in claimed:
                        continue
                    # P49: 복구도 신디케이션 복사본을 2건으로 채우지 않는다.
                    if _is_syndication_copy(it, picked_items):
                        continue
                    picked.append(source_entry(it))
                    picked_items.append(it)
                if picked:
                    print(f"attach_sources: '{a.get('id')}' 빈 출처 복구: "
                          f"{[str(it.get('title') or '')[:40] for it in picked_items]}")
        # P58: 정합 필터를 살아남은 1차 선택만 소유로 등록한다.
        for it in picked_items:
            core = url_core(str(it.get("url") or ""))
            if core:
                claimed.setdefault(core, str(a.get("id") or ""))
        states.append((a, picked, picked_items))
    # QUOTA-001 시드: 1차 선택만으로 이미 등장한 분석 수를 도메인별로 집계
    domain_counts: dict[str, int] = {}
    for _a, _picked, _items in states:
        for d in {_item_domain(it) for it in _items if _item_domain(it)}:
            domain_counts[d] = domain_counts.get(d, 0) + 1
    for a, picked, picked_items in states:
        counted = {_item_domain(it) for it in picked_items if _item_domain(it)}
        # P17: 출처 밀도 회복 — 같은 이야기의 다른 매체 아이템으로 보충.
        # P16의 패딩 금지가 과하게 작동해 출처가 분석당 1.0개까지 떨어졌다
        # (원본 6.8개, 3차 평가). '같은 이야기'의 다른 매체 보도는 패딩이
        # 아니라 교차보도 출처다. 그룹 판정은 story_groups(조립 테이블
        # 기준), 후보는 정합 필터보다 한 단계 엄격한 기준(식별 토큰
        # 본문 겹침 또는 첫 출처와 희귀 토큰 공유 — P52)을 통과하고
        # 매체가 겹치지 않는 것부터 넣는다.
        # P17b/c: QUOTA-001과의 충돌 방지 — 보충이 단일 도메인을 분석 과반에
        # 등장시키는 marginal 원인이 되지 않게, 도메인별 등장 분석 수(1차
        # 선택 시드 포함)를 cap(전체 분석의 절반)으로 제한하고 등장 수가
        # 적은 도메인부터 채운다. LLM 1차 선택 자체는 제한하지 않는다.
        if picked_items and len(picked) < 4:
            have = {url_core(str(it.get("url") or "")) for it in picked_items}
            outlets = {_outlet_key(it) for it in picked_items}
            cur_doms = {_item_domain(it) for it in picked_items}
            pool: list[dict] = []
            for g in story_groups(table):
                g_items = g["items"]
                if any(url_core(str(it.get("url") or "")) in have for it in g_items):
                    pool.extend(
                        it for it in g_items
                        if url_core(str(it.get("url") or "")) not in have
                    )
            # 쿼터 여유가 있는 도메인 → 매체가 겹치지 않는 후보 순
            pool.sort(key=lambda it: (
                domain_counts.get(_item_domain(it), 0),
                _outlet_key(it) in outlets,
            ))
            for cand in pool:
                if len(picked) >= 4:
                    break
                core = url_core(str(cand.get("url") or ""))
                if not core or core in have:
                    continue
                # P58: 보충도 다른 분석이 소유한 URL을 붙이지 않는다.
                if core in claimed:
                    continue
                # P49: 보충이 같은 이야기의 신디케이션 복사본을
                # '교차보도'로 채우지 않게 거른다.
                if _is_syndication_copy(cand, picked_items):
                    continue
                # P52: 1차 보충은 식별 토큰 겹침을 요구한다 — 회사명만
                # 겹치는 후보는 같은 회사 다른 이야기가 섞인다 (12-08호
                # Exchange 제로데이 → Azure APIM 보충 실측). 1차 선택
                # 필터와 달리 보충은 '추가'라 엄격하게 가도 된다.
                if not (_source_overlap_specific(a, cand) > 0
                        or _shares_rare_token(cand, picked_items[0], title_df, n_snap)):
                    continue
                # P63: 보충도 개체가 어긋난 후보는 붙이지 않는다.
                if (cand.get("kind") or "") != "doc" \
                        and _entity_disjoint(a, cand, picked_items):
                    continue
                cand_dom = _item_domain(cand)
                if (cand_dom and cand_dom not in cur_doms
                        and domain_counts.get(cand_dom, 0) >= quota_cap):
                    continue  # 보충이 쿼터 위반의 marginal 원인이 되지 않게
                picked.append(source_entry(cand))
                picked_items.append(cand)
                have.add(core)
                outlets.add(_outlet_key(cand))
                cur_doms.add(cand_dom)
                print(f"attach_sources: '{a.get('id')}' 같은 이야기 출처 보충: "
                      f"{str(cand.get('title') or '')[:50]}")
        # P22: 2차 패스 — 1차 보충 풀이 비어 단일 출처로 남은 경우, 그룹이
        # 쪼개져 같은 이야기가 다른 그룹에 있는 경우를 전체 테이블에서 찾는다.
        # 전체 탐색이라 1차보다 엄격하게 overlap+희귀 토큰 공유를 둘 다 요구하고,
        # 2개까지만 채운다 (무관 출처 패딩 방지).
        # P27: doc-kind 분석에는 2차 보충을 하지 않는다. 공식 문서 단독
        # 출처는 그 자체로 완결된 이야기라 패딩이 필요 없고, 보충이 다른
        # 이야기의 아이템을 붙여 DEPTH 함정을 만든다 (2026-11-20호 attempt 3:
        # Performance Factory(doc)에 IPO 소송 기사가 붙어 numbers·why 슬롯
        # 입력 후보가 생겼으나 LLM이 그 수치를 안 쓰는 것이 옳았는데도
        # DEPTH 에러가 됐다). P22 SOURCES-THIN도 kind=doc 단독을 제외한다.
        # P31: 상한을 "진입 시점 개수 + 1"로 일반화한다 — 출처 1개면 2개까지
        # (기존과 동일), 출처 2개면 3개까지 같은 엄격 기준으로 채운다.
        # 출처 평균이 2.0에 머문 한 원인이 2개에서 멈추는 상한이었다
        # (6차 평가 실측: 11-22호 [4,3,2,1,1,1]). 판정 기준(overlap+희귀
        # 토큰 동시 충족, 쿼터 캡)은 그대로라 패딩 위험은 기존과 같다.
        if picked_items and len(picked) in (1, 2) and (picked_items[0].get("kind") or "") != "doc":
            _cap = len(picked) + 1
            for cand in table:
                if len(picked) >= _cap:
                    break
                core = url_core(str(cand.get("url") or ""))
                if not core or core in have:
                    continue
                # P58: 2차 보충도 다른 분석이 소유한 URL을 붙이지 않는다.
                if core in claimed:
                    continue
                # P49: 2차 보충도 신디케이션 복사본을 채우지 않는다.
                if _is_syndication_copy(cand, picked_items):
                    continue
                if not (_source_overlap(a, cand) > 0
                        and _shares_rare_token(cand, picked_items[0], title_df, n_snap)):
                    continue
                if (cand.get("kind") or "") != "doc" \
                        and _entity_disjoint(a, cand, picked_items):
                    continue
                cand_dom = _item_domain(cand)
                if (cand_dom and cand_dom not in cur_doms
                        and domain_counts.get(cand_dom, 0) >= quota_cap):
                    continue  # 보충이 쿼터 위반의 marginal 원인이 되지 않게
                picked.append(source_entry(cand))
                picked_items.append(cand)
                have.add(core)
                outlets.add(_outlet_key(cand))
                cur_doms.add(cand_dom)
                print(f"attach_sources: '{a.get('id')}' 같은 이야기 출처 2차 보충: "
                      f"{str(cand.get('title') or '')[:50]}")
        a["sources"] = picked
        # P58: 보충으로 붙은 URL도 이 분석 소유로 등록해 뒤 분석의
        # 보충이 같은 URL을 다시 붙이지 않게 한다.
        for it in picked_items:
            core = url_core(str(it.get("url") or ""))
            if core:
                claimed.setdefault(core, str(a.get("id") or ""))
        # QUOTA 카운트 갱신: 보충으로 새로 들어온 도메인만 반영 (1차분은 시드済)
        for d in {_item_domain(it) for it in picked_items if _item_domain(it)} - counted:
            domain_counts[d] = domain_counts.get(d, 0) + 1
    # A required story is now supplied explicitly in must_cover[].evidence.
    # Do not append a citation to an analysis that already cites other stories:
    # a URL-only coverage gate would count it as coverage even if the body
    # actually discusses something else. Leave that mismatch to the existing
    # MUST-COVER retry. Only the separate empty-source repair paths may help.
    return issue


MOOD_KEYS = ("shift", "grow", "caution", "heat")
DEFAULT_MOOD = {
    "shift": "새 모델·정책이 같은 날에 겹치면 기본값이 바뀝니다.",
    "grow": "공개된 벤치·도입 지표는 비교 축을 하나 더 줍니다.",
    "caution": "수집 초안은 교차검증 전입니다.",
    "heat": "순위 뒤집기와 안전 논쟁은 과열 구간입니다.",
}


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        # P61: "가능성이"가 "가능이"로 잘린 오타 결정적 수리.
        # 2026-12-25호에 "썼을 가능이 있다"류가 3곳 발행됐다.
        # "가능이"는 단어가 아니고 뒤에 있/없가 오는 형태만 고치므로
        # 정상 표현을 건드릴 일이 없다 (발행본 전수에서 이 3건뿐).
        return re.sub(r"가능이(?=\s*(?:있|없))", "가능성이", v).strip()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return " ".join(_text(x) for x in v if _text(x))
    if isinstance(v, dict):
        return _text(v.get("text") or v.get("body") or v.get("value") or next(iter(v.values()), ""))
    return str(v).strip()


def _list(v) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip():
        parts = [p.strip(" -•\t") for p in v.split("\n") if p.strip()]
        return parts or [v.strip()]
    return [v]


def _mood(v) -> dict:
    out = dict(DEFAULT_MOOD)
    if isinstance(v, dict):
        for k in MOOD_KEYS:
            t = _text(v.get(k))
            if t:
                out[k] = t
        return out
    if isinstance(v, str) and v.strip():
        out["shift"] = v.strip()
        return out
    if isinstance(v, list):
        for k, item in zip(MOOD_KEYS, v):
            t = _text(item)
            if t:
                out[k] = t
        return out
    return out


def _sources(v) -> list[dict]:
    out = []
    for s in _list(v):
        if isinstance(s, str):
            url = s.strip()
            if url.startswith("http"):
                out.append({"handle": "source", "url": url, "kind": "doc"})
            continue
        if isinstance(s, (int, float)):
            # legacy 호환: P10b 이후 프롬프트가 ref 사용을 금지하므로
            # 프로덕션 LLM 경로에서는 도달하지 않음 (외부 호출자·구 데이터용)
            out.append({"ref": int(s)})
            continue
        if not isinstance(s, dict):
            continue
        # legacy 호환: ref 기반 표기 — attach_sources가 URL로 재조립한다.
        # P10b 이후 프롬프트가 금지하므로 프로덕션 LLM 경로에서는 도달하지 않음.
        if "ref" in s and isinstance(s.get("ref"), (int, float)):
            out.append({"ref": int(s["ref"])})
            continue
        url = _text(s.get("url") or s.get("href") or s.get("link"))
        if not url.startswith("http") or "example.com" in url:
            continue
        kind = s.get("kind") if s.get("kind") in KINDS else "doc"
        handle = _text(s.get("handle") or s.get("name") or s.get("source") or s.get("title")) or "source"
        out.append({"handle": handle[:80], "url": url, "kind": kind})
    return out


_PARA_TERM_RE = re.compile(r"[.!?…。][\"'”’』」)]*\s*$")
_PARA_END_RE = re.compile(r"[다요][\"'”’』」)]*\s*$")


def _para_complete(p: str) -> bool:
    """문단이 완결된 문장으로 끝나는지 (validate._is_fragment와 같은 기준)."""
    return bool(_PARA_TERM_RE.search(p) or _PARA_END_RE.search(p))


def thicken_body(body: list[str], bullets: list[str],
                 final_attempt: bool = False,
                 merge_bullets: bool = False) -> list[str]:
    """본문 문단을 정리하고, 짧은 완결 문단만 앞 문단에 병합한다.

    P17: 불릿 이어붙이기 제거. 짧은 문단(<90자) 끝에 불릿을 붙이면 불릿의
    명사형 꼬리가 마침표 없이 노출되는 비문이 됐다 (2·3차 패널 평가 반복
    지적, 2026-10-23호 분석 5개 중 3개에서 실측). P0에서 템플릿 패딩을
    없앴듯, 분량은 프롬프트 요구와 BODY-FRAG 게이트가 다룰 일이지
    normalize가 문장을 합성할 일이 아니다. 문단 수가 부족하면 부족한 대로
    두고 깊이 슬롯·밀도 경고가 판단한다.
    P17d: 문단-문단 병합은 허용한다 — LLM의 마지막 전망 문단이 완결된
    문장인데도 66~79자로 80자 게이트에 반복해서 걸렸다 (run 39901814043·
    39903110797 실측, 전부 '…입니다.' 종결). 완결 문장끼리의 병합은
    비문을 만들지 않고, 합쳐진 문단은 완결 문장으로 끝난다. 조각 문단
    (종결 없음)은 병합으로 숨기지 않고 BODY-FRAG 게이트에 남긴다.
    20자 미만은 _is_fragment 판정 범위 밖이라 건드리지 않는다.
    P27: 불릿 병합 결정적 확장 — 본문 합계가 600자에
    못 미치면 완결 문장인 불릿을 덧붙여 600자까지 채운다
    (2026-11-20호 attempt 2: 4개 분석이 544~571자에서 요동하며 최종
    attempt까지 수렴하지 못했다. PR #122 문장 수 지시만으로는 문턱
    근처 요동이 남는다). P17 비문 교훈을 지켜, 완결 문장
    (_para_complete)인 불릿만 붙이고 명사형 불릿은 건드리지
    않으며, 이미 본문에 있는 문구는 중복으로 붙이지 않는다.
    결정적 수정 묶음 1단계: 병합을 최종 attempt에서 2차 attempt부터로
    앞당긴다(merge_bullets). 80자 미만 불릿을 새 문단으로 붙이면
    BODY-LENGTH(문단 80자 미만 hard)에 새로 걸리므로, 짧은 불릿은
    완결된 마지막 문단 끝에 이어 붙이고 80자 이상일 때만 새 문단으로
    둔다. 마지막 문단이 조각 문장이면 짧은 불릿은 붙이지 않는다.
    P56: 병합 시점을 본문 수리 뒤 최후 수단으로 미룬다 — normalize에서
    먼저 병합하면 620자 이상이 돼 LLM 본문 수리가 발동하지 않고, 불릿
    문장이 본문 끝에 그대로 반복된 채 발행됐다 (2026-12-17호 분석
    5건 전부). 호출측은 _merge_bullets_last_resort로 수리 뒤에만
    병합한다."""
    out = [(raw or "").strip() for raw in (body or [])]
    out = [p for p in out[:6] if p]
    i = 1
    while len(out) >= 2 and i < len(out):
        if (20 <= len(out[i]) < 80 and _para_complete(out[i])
                and _para_complete(out[i - 1])):
            out[i - 1] += " " + out[i]
            del out[i]
        else:
            i += 1
    while (len(out) >= 2 and 20 <= len(out[0]) < 80
           and _para_complete(out[0]) and _para_complete(out[1])):
        out[0] += " " + out[1]
        del out[1]
    if final_attempt or merge_bullets:
        total = sum(len(p) for p in out)
        joined = " ".join(out)
        for b in (bullets or []):
            if total >= 600:
                break
            b = (b or "").strip()
            if not b or not _para_complete(b):
                continue
            if b in joined:
                continue
            if len(b) >= 80:
                if len(out) >= 6:
                    continue
                out.append(b)
            elif out and _para_complete(out[-1]):
                # 80자 미만 불릿을 새 문단으로 두면 BODY-LENGTH hard가
                # 새로 생긴다 — 완결된 마지막 문단 끝에 붙인다.
                out[-1] += " " + b
            else:
                continue
            joined += " " + b
            total += len(b)
    return out


def _merge_bullets_last_resort(issue: dict) -> int:
    """P56: 본문 수리 뒤에도 600자 미만인 분석만 불릿 병합으로 구제한다.

    thicken_body의 병합은 합계 600자 미만일 때만 동작하므로, 수리가
    성공한 분석은 건드리지 않는다. 병합이 실제로 일어난 분석 수를
    돌려준다."""
    changed = 0
    for a in _list(issue.get("analysis")):
        if not isinstance(a, dict) or not isinstance(a.get("body"), list):
            continue
        before = [_text(x) for x in a["body"] if _text(x)]
        after = thicken_body(
            before,
            [_text(x) for x in _list(a.get("bullets")) if _text(x)],
            merge_bullets=True)
        if after != before:
            a["body"] = after
            changed += 1
    return changed


def thicken_take(take: str, bullets: list[str], title: str) -> str:
    """P0: 삭제하지 않는다. 길이·어미 판정은 validator(check)의 몫이다.
    60~69자 takeaway나 개조식 어미가 코드에 의해 지워지면 EMPTY-001이 되므로,
    템플릿 문구(블록리스트·편집 메모)만 비우고 나머지는 그대로 둔다."""
    take = (take or "").strip().replace("하십시오", "하면 됩니다")
    # P0: 블록리스트 문구가 있으면 전체를 비운다 (기존 데이터의 템플릿 잔류 제거)
    _bl = Path(__file__).resolve().parent / "template_blocklist.txt"
    if _bl.exists():
        phrases = [l.strip() for l in _bl.read_text(encoding="utf-8").splitlines()
                   if l.strip() and not l.strip().startswith("#")]
        if any(ph in take for ph in phrases):
            take = ""
    if any(bad in take for bad in ("내부 메모에", "칸에 적", "칸을 나눠", "example.com")):
        take = ""
    return take


# P0: 검증기와 동일한 수치 정규식 — number_mentions 후보는 이 패턴을 통과한 것만.
# validate.check_depth의 numbers 슬롯과 정확히 일치해야 한다.
# P1 (Codex): AI 뉴스 실측 기반 확장. 모델명(GPT-4)·연도(2024년)는 제외.
# \b 대신 (?![0-9A-Za-z]) 사용 — \b는 한글 조사 앞에서 단어 경계로 인식하지 않음.
# P10: 첫 분기에도 lookbehind 추가 (S-1 오탐: "v2배"·"a1개" 같은 영숫자 접미사 제외).
# P20 (2026-11-11호 실측 오탐):
# - "조" 추가: "$1.4 trillion"→"1.4조 달러"가 NUM_RE에 안 잡혀 depth numbers
#   슬롯이 비고 "$1.4"만 허용 목록에 올라 mag:1이 됐다. 조 뒤 lookahead는
#   "제1조"(법 조항)·"1조정" 같은 비수량 용법을 제외한다 (뒤가 원/달러/엔/
#   유로/숫자/공백/문장부호일 때만 단위로 본다).
# - "천" 추가: "2억 5천만"의 "5천만"이 통째로 안 보여 "2억"만 잡혀
#   mag:200M으로 오탐됐다. "천"은 _MAG_UNIT(10^3)에도 추가.
# - "인" 추가: "7인"이 수치로 안 잡혀 depth 카운트에서 빠졌다.
# - "trillion"/"T" 추가: "$1.4 trillion"·"1.4T"의 크기(10^12)가 잘렸다.
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:%|배|달러|조(?=원|달러|엔|유로|\d|\s|$|[,.\)\]\"])|억|만|천|점대|점|분기|분|시간|일|명|인|개)"  # 기존 한국어 단위 (P18: 분기 추가 — "3분기"가 "3분"으로 잘리던 오탐 수정, 긴 단위를 먼저 매칭)
    r"|\$\d+(?:\.\d+)?\s*(?:B|M|K|T|billion|million|trillion)?(?![0-9A-Za-z])"  # $200, $300B
    r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:B|M|K|T)(?![0-9A-Za-z])"  # 70B (GPT-4 제외)
    r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:million|billion|trillion|thousand|times)(?![0-9A-Za-z])"
    r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?x(?![0-9A-Za-z])",  # 10x
    re.IGNORECASE,
)


# P20: 한국어 복합수 단위 → 10의 거듭제곱 지수 (복합수 전개용).
_COMP_MAG = {"조": 12, "억": 8, "만": 4, "천": 3, "백": 2, "십": 1}
_COMP_UNITS = ("조", "억", "만", "천", "백", "십")
_COMP_SPAN_RE = re.compile(
    r"(?<![0-9A-Za-z가-힣])"
    r"\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))+"
    r"(?:\s*\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))*)*"
)
_COMP_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)|([조억만천백십])")


def _eval_korean_compound(span: str) -> str | None:
    """복합수 구간을 아라비아 숫자로 전개한다. 실패하면 None.

    한국어 수 읽기 규칙: 작은 단위(십·백·천)는 더하고, 큰 단위(만·억·조)는
    앞 묶음을 곱한 뒤 결과에 합산한다. 숫자 없이 단위만 오는 경우
    ("5천만"의 trailing "만")는 앞 묶음에 곱한다.
    - "2억 5천만" → 250000000, "3만5000" → 35000, "5천만" → 50000000,
      "1조 2천억" → 1200000000000, "6억2500만" → 625000000.
    """
    tokens: list[tuple[str, object]] = []
    for m in _COMP_TOKEN_RE.finditer(span):
        if m.group(1) is not None:
            try:
                tokens.append(("num", Decimal(m.group(1))))
            except InvalidOperation:
                return None
        else:
            tokens.append(("unit", m.group(2)))
    if not tokens or tokens[0][0] != "num":
        return None
    result = Decimal(0)
    cur = Decimal(0)
    pending: Decimal | None = None
    for kind, val in tokens:
        if kind == "num":
            if pending is not None:
                cur += pending
            pending = val  # type: ignore[assignment]
            continue
        mag = _COMP_MAG[val]  # type: ignore[index]
        if pending is not None:
            if mag <= 3:  # 십·백·천: 더한다
                cur += pending * (Decimal(10) ** mag)
            else:  # 만·억·조: 앞 묶음을 곱해 결과에 합산
                cur = (cur + pending) * (Decimal(10) ** mag)
                result += cur
                cur = Decimal(0)
            pending = None
        else:
            # 숫자 없는 단위 ("5천만"의 만): 앞 묶음에 곱한다.
            if mag <= 3:
                cur *= Decimal(10) ** mag
            else:
                cur = cur * (Decimal(10) ** mag)
                result += cur
                cur = Decimal(0)
    if pending is not None:
        cur += pending
    result += cur
    try:
        return str(int(result.to_integral_value()))
    except InvalidOperation:
        return None


def expand_korean_compound(text: str) -> str:
    """텍스트 안의 한국어 복합수만 아라비아 숫자로 전개한다.

    단일 단위("3만", "1.4조", "5천")는 건드리지 않는다 — _canon_num이
    이미 크기로 통일한다. 2개 이상의 숫자 묶음 또는 단위가 겹친 경우만
    전개한다 ("2억 5천만", "3만5000개", "5천만", "1조 2천억").
    뒤따르는 개수 단위(개·명·달러 등)는 span 밖이라 그대로 남는다.
    """
    if not text:
        return text or ""

    def _sub(m: re.Match) -> str:
        span = m.group(0)
        n_digits = len(re.findall(r"\d+(?:\.\d+)?", span))
        n_units = len(re.findall(r"[조억만천백십]", span))
        if n_digits < 2 and n_units < 2:
            return span
        expanded = _eval_korean_compound(span)
        return expanded if expanded is not None else span

    return _COMP_SPAN_RE.sub(_sub, text)


# P26: 한국어 분수 "N분의 M" (예: "4분의 1" = 1/4). "분의"의 "분"이
# 분(시간) 단위로 추출돼 미근거로 차단되던 오탐 (2026-11-19호 실측:
# 본문 "4분의 1을 넘는 28%"에서 "4분"이 차단돼 attempt 소모).
# 수치 추출 전에 분수 표현 전체를 마스킹한다 — 매칭 전용 텍스트에만
# 적용되며 화면·저장 텍스트는 건드리지 않는다. 실제 "4분"(시간)은
# "분의"가 뒤따르지 않아 마스킹되지 않는다.
# P26b: "100만분의 1"처럼 분자 앞에 한글 단위(만·억·조)가 붙은 분수와
# "4분 의 1" 같은 공백 변형도 마스킹한다. 분모에 단위가 붙은 경우
# ("30분의 10분" — 30분 중 10분)는 "N분의"만 지우고 "M+단위"는
# 정상 수치로 남겨 검증한다. 마스킹된 분수는 검증에서 면제되므로
# 허위 분수가 통과할 수 있는 사각지대가 있다 — 정석은 분수→소수·
# 퍼센트 정규화(1/4 ↔ 25%)이며 백로그로 남긴다.
_FRACTION_RE = re.compile(
    r"\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))*\s*분\s*의\s*\d+(?:\.\d+)?")
_FRACTION_PREFIX_RE = re.compile(
    r"\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))*\s*분\s*의"
    r"(?=\s*\d+(?:\.\d+)?\s*(?:분|시간|일|초|개|명|건|회|달러|원|%|배|억|만|조|천))")


def normalize_num_text(text: str) -> str:
    """수치 매칭 전 전처리. validate.py와 공유 (단일 소스).

    P10 (Codex안): 숫자-문자 사이 하이픈만 공백으로.
    "120-billion" → "120 billion" (매칭용). "GPT-4"는 유지 (lookbehind가 제외).
    P12b: 천 단위 콤마를 병합한다. "30,000" → "30000". NUM_RE가 콤마를 숫자
    일부로 못 잡아 입력에서 "30"만 추출되고, 출력 "3만"과 어긋나던 오탐 수정.
    숫자-숫자 사이의 콤마만 건드리므로 문장 콤마("사과, 배")는 영향 없다.
    P20: 한국어 복합수 전개. "2억 5천만" → "250000000",
    "3만5000개" → "35000개". 입력·출력 양쪽에 똑같이 적용돼 대조가 맞는다.
    단일 단위("3만", "1.4조")는 전개하지 않고 _canon_num에 맡긴다.
    P26: 한국어 분수 마스킹. "4분의 1" → "분수" (매칭용).
    """
    t = re.sub(r"(?<=\d)[-_](?=[A-Za-z])", " ", text or "")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    t = expand_korean_compound(t)
    # P26b: 분모에 단위가 붙은 분수 ("30분의 10분")는 접두사만 마스킹해
    # "10분"을 정상 수치로 남긴 뒤, 나머지 분수를 통째로 마스킹한다.
    t = _FRACTION_PREFIX_RE.sub("분수", t)
    t = _FRACTION_RE.sub("분수", t)
    # P54: "1인당" 마스킹. 1인당은 수량 주장이 아니라 단위 표현인데
    # NUM_RE가 "1인"을 수치로 뽑아 NUMBERS-UNGROUNDED로 차단했다
    # (2026-12-13호 두 실행 8 attempt 중 6번, 전부 "1인당 배분 규모는
    # 확인되지 않았다"류의 미확인 서술). 더 큰 수의 일부("11인당")는
    # 실제 수량이라 건드리지 않는다.
    t = re.sub(r"(?<![\d.,])1인당", "인당", t)
    # P60의 제품 세대 표현만 예외로 둔다. 일반적인 "만족도 4점대"는
    # 정밀 점수와 마찬가지로 출처 수치와 대조해야 한다.
    return re.sub(r"(기존\s+5)점대(?=\s+제품군의\s+뒤를\s+잇)", r"\1세대", t)


# ---------------------------------------------------------------------------
# P31: 영어 규모 단위 → 한국어 단위 환산 (결정적 후처리).
# 6차 패널 평가에서 "40 billion, 350 million, 7.5B"가 한국어 본문에 그대로
# 남은 것이 공통 지적이었다 (11-23·11-24호 실측). LLM이 원문 표기를 복사하는
# 패턴이라 프롬프트만으로는 재발해, normalize 뒤에 결정적으로 환산한다.
# 크기는 정확히 보존한다 — validate의 수치 게이트가 크기 기준으로 대조하므로
# (normalize_num_text 공유) 환산 전후 크기가 같으면 게이트를 그대로 통과한다.
# 통화는 임의로 바꾸지 않는다: $·dollars는 "달러"로, won은 "원"으로만 옮기고,
# 통화가 없는 규모(사용자 수·파라미터 등)는 숫자 단위만 환산한다.
# 백틱 코드 구간은 건드리지 않는다. 회사명 "3M" 같은 표기를 지키려고
# 한 자리 정수 + B/M은 뒤에 규모 명사(파라미터·달러 등)가 올 때만 환산한다.
# ---------------------------------------------------------------------------

_UNIT_WORD_SCALE = {"trillion": 12, "billion": 9, "million": 6, "thousand": 3}
_UNIT_LETTER_SCALE = {"t": 12, "b": 9, "m": 6, "k": 3}

_EN_UNIT_DOLLAR_RE = re.compile(
    r"\$\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>trillions?|billions?|millions?|thousands?|[TtBbMmKk])"
    r"(?![A-Za-z])(?:\s*(?:dollars?|usd|달러))?",
    re.IGNORECASE,
)
_EN_UNIT_WORD_RE = re.compile(
    r"(?<![0-9A-Za-z.])(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>trillions?|billions?|millions?|thousands?)"
    r"(?![A-Za-z])(?:\s*(?P<cur>dollars?|usd|won))?",
    re.IGNORECASE,
)
_EN_UNIT_BARE_RE = re.compile(
    r"(?<![0-9A-Za-z.])(?P<num>\d+\.\d+|\d{2,}|\d(?=\s*[BM]\s*(?:파라미터|토큰|달러|원|명|개|건|대|사용자|이용자|규모|시장)))"
    r"\s*(?P<unit>[BM])(?![A-Za-z])"
)


def _trim_num(x: float) -> str:
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return s or "0"


def _fmt_korean_amount(v: float) -> str:
    """절대 규모를 한국어 단위 문자열로. 7.5e9→'75억', 3.5e8→'3억 5,000만',
    1.2e12→'1조 2,000억', 4e10→'400억', 3.5e5→'35만'."""
    iv = round(v)
    if abs(v - iv) <= 1e-9 * max(1.0, abs(v)):
        v = float(iv)
    if v >= 1e12:
        if v % 1e12 == 0:
            return f"{int(v // 1e12):,}조"
        if v % 1e8 == 0:
            return f"{int(v // 1e12):,}조 {int((v % 1e12) // 1e8):,}억"
        return f"{_trim_num(v / 1e12)}조"
    if v >= 1e8:
        if v % 1e8 == 0:
            return f"{int(v // 1e8):,}억"
        if v % 1e4 == 0:
            return f"{int(v // 1e8):,}억 {int((v % 1e8) // 1e4):,}만"
        return f"{_trim_num(v / 1e8)}억"
    if v >= 1e4:
        if v % 1e4 == 0:
            return f"{int(v // 1e4):,}만"
        return f"{_trim_num(v / 1e4)}만"
    if v == int(v):
        return f"{int(v):,}"
    return _trim_num(v)


def _unit_scale(unit: str) -> int:
    u = unit.lower().rstrip("s")
    if u in _UNIT_WORD_SCALE:
        return _UNIT_WORD_SCALE[u]
    return _UNIT_LETTER_SCALE[u]


def _convert_segment(seg: str) -> str:
    def _dollar(m: re.Match) -> str:
        v = float(m.group("num").replace(",", "")) * 10 ** _unit_scale(m.group("unit"))
        return f"{_fmt_korean_amount(v)} 달러"

    def _word(m: re.Match) -> str:
        v = float(m.group("num").replace(",", "")) * 10 ** _unit_scale(m.group("unit"))
        out = _fmt_korean_amount(v)
        cur = (m.group("cur") or "").lower()
        if cur == "won":
            out += " 원"
        elif cur:
            out += " 달러"
        return out

    def _bare(m: re.Match) -> str:
        v = float(m.group("num").replace(",", "")) * 10 ** _unit_scale(m.group("unit"))
        return _fmt_korean_amount(v)

    seg = _EN_UNIT_DOLLAR_RE.sub(_dollar, seg)
    seg = _EN_UNIT_WORD_RE.sub(_word, seg)
    seg = _EN_UNIT_BARE_RE.sub(_bare, seg)
    return seg


def convert_english_units(text: str) -> str:
    """본문 텍스트의 영어 규모 단위를 한국어 단위로 환산한다.
    백틱 코드 구간(`...`) 안은 모델명·식별자일 수 있어 건드리지 않는다."""
    if not text:
        return text or ""
    parts = re.split(r"(`[^`]*`)", text)
    for i in range(0, len(parts), 2):
        parts[i] = _convert_segment(parts[i])
    return "".join(parts)


def convert_issue_units(issue: dict) -> dict:
    """발행본 텍스트 필드 전체에 단위 환산을 적용한다 (URL·id·날짜 제외)."""

    def _field(d: dict, key: str) -> None:
        if isinstance(d.get(key), str):
            d[key] = convert_english_units(d[key])

    def _list_field(d: dict, key: str) -> None:
        if isinstance(d.get(key), list):
            d[key] = [convert_english_units(x) if isinstance(x, str) else x
                      for x in d[key]]

    for key in ("title", "heroline", "dek", "intro", "mainEvent"):
        _field(issue, key)
    for b in issue.get("briefing") or []:
        if isinstance(b, dict):
            _field(b, "headline")
            _field(b, "summary")
    for a in issue.get("analysis") or []:
        if isinstance(a, dict):
            _field(a, "title")
            _list_field(a, "bullets")
            _list_field(a, "body")
            _field(a, "extra")
            _field(a, "takeaway")
    for k in issue.get("keynums") or []:
        if isinstance(k, dict):
            _field(k, "val")
            _field(k, "lab")
    for t in issue.get("timeline") or []:
        if isinstance(t, dict):
            _field(t, "d")
    for t in issue.get("tips") or []:
        if isinstance(t, dict):
            _field(t, "title")
            _field(t, "body")
    return issue


def number_mentions(summary: str) -> list[str]:
    """summary에서 검증기를 통과하는 수치 표면만 추출 (LLM 입력용 후보).
    LLM의 수치 인식과 정규식의 차이를 메우기 위해 미리 뽑아 payload에 넣어준다.
    예: "응답은 2배 빨라지고 가격은 30% 내렸다" → ["2배", "30%"].
    P1 (Codex): findall 대신 finditer 사용 — 그룹이 있는 패턴에서 튜플 반환 문제 방지.
    P10: validate와 동일한 하이픈 전처리 적용."""
    seen: list[str] = []
    for m in NUM_RE.finditer(normalize_num_text(summary or "")):
        s = m.group(0).strip()
        if s and s not in seen:
            seen.append(s)
    return seen[:6]


def _fallback_keynum(item: dict, seen: set) -> dict | None:
    """P12: 수집 아이템에서 유효한 keynum 하나를 만든다. 만들 수 없으면 None.

    유효한 keynum = 수치(val) + 그 수치가 무엇을 뜻하는지 설명하는 lab +
    발행처를 가리키는 sub. P10 폴백처럼 lab에 피드명, sub에 "수집 요약" 같은
    내부 문자열을 넣지 않는다. 조건을 못 채우면 충원하지 않는다.
    """
    title = str(item.get("title") or "")
    # P16: 발행처는 origin_url(실발행처) 우선, 없으면 아이템 자체 URL.
    # 직접 피드 아이템은 URL 호스트가 곧 발행처다. GNews 래퍼 도메인은
    # 아래 publisher 검사에서 제외된다.
    origin = str(item.get("origin_url") or item.get("url") or "")
    if not title or not origin:
        return None
    # 발행처 도메인 (sub용). origin_url은 발행처 홈페이지 URL이다.
    m_dom = re.search(r"https?://([^/]+)", origin)
    if not m_dom:
        return None
    publisher = m_dom.group(1).lower().removeprefix("www.")
    if not publisher or publisher == "news.google.com":
        return None
    feed_name = str(item.get("source") or "")
    for m in NUM_RE.finditer(normalize_num_text(title)):
        val = m.group(0).strip()
        if not val or val in seen:
            continue
        # lab: 제목에서 수치 표면을 제거한 나머지 텍스트.
        # 원문 제목에 정규화 전 표면이 그대로 있어야 만들 수 있다.
        if val not in title:
            continue
        lab = re.sub(r"\s+", " ", title.replace(val, " ")).strip(" ,·-—:;()[]")
        if len(lab) < 4 or len(lab) > 44:
            continue
        # lab이 피드명·출처명이면 설명이 아니다.
        if feed_name and lab == feed_name:
            continue
        if "GNews" in lab or "수집" in lab:
            continue
        return {"val": val, "lab": lab, "sub": publisher}
    return None


def _comma_format_num(val: str) -> str:
    """'113855명' → '113,855명' — 천 단위 콤마 복원 (표시용)."""
    m = re.fullmatch(r"(\d+)(명|개|건|점|곳|종|편|회)", val or "")
    if not m or len(m.group(1)) < 4:
        return val
    return f"{int(m.group(1)):,}{m.group(2)}"


def _repair_keynums(keynums: list, analysis: list, snap: dict | None = None,
                    max_per_analysis: int = 1) -> list:
    """P44: keynums 결정적 수리 — 의미 위반 제거 + 본문 수치로 충원.

    실측 (2026-11-28·29, 4개 실행): LLM이 keynums를 0~2개만 내거나
    숫자가 없는 값("Cloud One"·"CSS Profile")을 넣어 발행이 반복해 죽었다.
    run 46109160836 att3은 hard 게이트 0건인데 keynums 2개로 스키마 실패,
    run 46222152857 att3은 val 무숫자 2건으로 KEYNUMS-SEMANTIC 실패.
    의미 규칙(keynums_semantic_findings, 게이트와 동일 판정)을 어긴 항목은
    버리고, analysis 본문에 있는 수치로 3개까지 채운다. 본문에서 뽑으므로
    KEYNUMS-LINK는 구조상 보장된다. 본문에 쓸 수치가 없으면 패딩하지 않고
    적게 둔다 (P0 — 가짜 값으로 게이트를 속이지 않는다).
    결정적 수정 묶음 1단계: 의미 규칙을 통과한 기존 항목도 본문 수치와
    대조한다(keynums_link_findings, validate와 같은 canon 판정 — 3만↔
    30,000명, $80B↔800억 같은 환산 표기는 연결로 인정). 연결이 끊긴
    항목은 개수와 무관하게 버리고 본문 수치로 다시 채운다. 이전에는
    남은 항목이 3개 이상이면 그대로 돌려줘서, 본문에 없는 수치를
    가리키는 키넘이 validate에서 hard로 터졌다.
    sub은 기존 제목 기반 폴백과 같은 관례(발행처 도메인 그대로)를 따른다.
    Google News 중계 링크는 수집 스냅샷의 origin_url로 실발행처를 푼다
    (P16·P19와 같은 원칙 — 중계 도메인을 sub에 적지 않는다).
    """
    kept = []
    for k in keynums or []:
        if not isinstance(k, dict):
            continue
        if keynums_semantic_findings({"keynums": [k]}):
            continue
        kept.append(k)
    _orphan = {f["keynum_index"] for f in keynums_link_findings(
        {"keynums": kept, "analysis": analysis or []})}
    if _orphan:
        kept = [k for i, k in enumerate(kept) if i not in _orphan]
    if len(kept) >= 3:
        return kept
    origins = {}
    for it in (snap or {}).get("items") or []:
        u = str(it.get("url") or "")
        if not u:
            continue
        origins[url_core(u)] = extract_domain(
            str(it.get("origin_url") or u))
    seen = {normalize_num_text(str(k.get("val") or "")) for k in kept}
    # 기본은 분석마다 수치 하나씩만 채운다 — 같은 분석에서 두 번째
    # 수치를 가져오면 sub(발행처 도메인)가 첫 출처로 잘못 붙을 수 있다.
    # 그래도 모자라면 normalize의 스냅샷 폴백이 발행처를 정확히 붙여
    # 채운다 (test_p10 실측). 스냅샷 폴백이 없는 최고 attempt 수리
    # 경로만 max_per_analysis를 올려 같은 분석의 다른 수치까지 쓰고,
    # 그 경우 sub는 발행처 도메인 대신 lab으로 둔다.
    _cands: list[list[dict]] = []
    for a in analysis or []:
        if not isinstance(a, dict):
            continue
        lab = re.sub(r"^\d+\.\s*", "", str(a.get("title") or "")).strip()
        lab = re.sub(r"\s+", " ", lab)[:44].strip(" ,·-—:;()[]")
        if len(lab) < 4:
            continue
        if keynums_semantic_findings(
                {"keynums": [{"val": "1", "lab": lab, "sub": "x"}]}):
            continue
        srcs = [x for x in (a.get("sources") or [])
                if isinstance(x, dict) and x.get("url")]
        dom = ""
        if srcs:
            dom = origins.get(
                url_core(str(srcs[0].get("url") or "")), "") or \
                extract_domain(str(srcs[0].get("url") or ""))
        body_text = " ".join(str(x) for x in _list(a.get("body")) if str(x))
        vals = []
        for m in NUM_RE.finditer(normalize_num_text(body_text)):
            val = _comma_format_num(m.group(0).strip())
            if val and normalize_num_text(val) not in seen:
                vals.append({"val": val, "lab": lab, "sub": dom or lab})
                seen.add(normalize_num_text(val))
        if vals:
            _cands.append(vals)
    _round = 0
    while len(kept) < 3 and _round < max_per_analysis and any(_round < len(v) for v in _cands):
        for vals in _cands:
            if len(kept) >= 3:
                break
            if _round < len(vals):
                _cand = dict(vals[_round])
                if _round >= 1:
                    _cand["sub"] = _cand["lab"]
                kept.append(_cand)
        _round += 1
    return kept


_SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def _summary_is_dup(headline: str, candidate: str) -> bool:
    """validate DUP-001과 같은 판정 (check_p0의 summary≒headline)."""
    nh, ns = _normalize_sim(headline), _normalize_sim(candidate)
    if len(nh) < 8 or len(ns) < 8:
        return False
    if max(len(nh), len(ns)) / min(len(nh), len(ns)) > 3:
        return False
    return _overlap(nh, ns) >= 0.9


def _fill_missing_summaries(briefing: list, analysis: list) -> int:
    """브리핑 요약 결정적 폴백 — LLM 요약 수리 뒤에도 비어 있는 summary를
    해당 analysis의 bullets·본문 문장으로 채운다 (결정적 수정 묶음 1단계).

    SCHEMA-001(요약 누락)이 hard로 남아 attempt가 통째로 죽는 것을 막는
    마지막 수단이다. headline 복제는 DUP-001 판정으로 거르고, analysis가
    없는 단신은 채우지 않는다 (없는 값을 지어내지 않는다 — 그 경우
    validate hard 게이트가 그대로 판정한다). 반환: 채운 개수."""
    by_id = {}
    for a in analysis or []:
        if isinstance(a, dict) and a.get("id"):
            by_id.setdefault(str(a["id"]), a)
    filled = 0
    for i, b in enumerate(briefing or []):
        if not isinstance(b, dict):
            continue
        if _text(b.get("summary") or b.get("dek")):
            continue
        a = by_id.get(str(b.get("id") or ""))
        # P64: 위치 폴백은 id가 비어 있을 때만 쓴다. id가 있는데
        # analysis에 없으면 단신이라, 같은 위치의 analysis는 다른
        # 이야기다 (2026-12-30호 실측: 중간 단신 google-gemini-
        # crypto-ban summary에 뒤 분석 ny-ag-bank-settlement의
        # 불릿이 들어갔다).
        if a is None and not _text(b.get("id")) \
                and i < len(analysis or []) and isinstance(analysis[i], dict):
            a = analysis[i]
        if a is None:
            continue
        headline = _text(b.get("headline") or b.get("title"))
        cands: list[str] = []
        for bullet in _list(a.get("bullets")):
            cands.extend(x.strip() for x in _SENT_SPLIT_RE.split(_text(bullet)))
        for para in _list(a.get("body")):
            cands.extend(x.strip() for x in _SENT_SPLIT_RE.split(_text(para)))
        for cand in cands:
            if not (20 <= len(cand) <= 220):
                continue
            if not _para_complete(cand):
                continue
            if _summary_is_dup(headline, cand):
                continue
            b["summary"] = cand
            filled += 1
            break
    return filled


_TIMELINE_T_RE = re.compile(
    r"^(\d{1,2})[/-](\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?$")


def _sort_timeline(timeline: list, issue_date: str = "") -> list:
    """P57: 타임라인을 시간 오름차순으로 정렬한다.

    발행본 77호 중 9호가 시간순이 아니었고 최근에도 12-12·12-15·
    12-18호에서 반복됐다 (12-18호: 07:29 → 02:32 → 05:24 →
    12/16 19:24 → 02:00). LLM이 쓴 순서를 normalize가 그대로
    통과시키고 validate는 포맷만 봤다. 정렬은 결정적으로 한다.
    파싱할 수 없는 항목이 하나라도 있으면 원순서를 유지한다
    (추측 정렬 금지). 연초 호의 12월 항목은 전년으로 본다.
    """
    keys = []
    issue_month = 0
    m = re.match(r"^\d{4}-(\d{2})-\d{2}", str(issue_date or ""))
    if m:
        issue_month = int(m.group(1))
    for t in timeline or []:
        mm = _TIMELINE_T_RE.match(str((t or {}).get("t") or "").strip())
        if not mm:
            return list(timeline or [])
        month, day = int(mm.group(1)), int(mm.group(2))
        hour = int(mm.group(3)) if mm.group(3) is not None else 0
        minute = int(mm.group(4)) if mm.group(4) is not None else 0
        if not (1 <= month <= 12 and 1 <= day <= 31
                and 0 <= hour <= 23 and 0 <= minute <= 59):
            return list(timeline or [])
        year_offset = -1 if (issue_month == 1 and month == 12) else 0
        keys.append((year_offset, month, day, hour, minute))
    return [t for _, t in sorted(zip(keys, timeline),
                                  key=lambda pair: pair[0])]


def normalize(issue: dict, snap: dict | None = None,
              final_attempt: bool = False,
              allow_missing_summary: bool = False,
              attempt: int = 1) -> dict:
    """Coerce sloppy LLM JSON into the house schema so check() does not crash.

    P10: snap을 받으면 keynums 폴백을 수집 전체에서 채운다.
    P12: 폴백은 유효한 keynum(수치+설명 lab+발행처 sub)을 만들 수 있을 때만 충원.
    P10 (Gemini안): summary→headline 복제 폴백 제거. 필수 키가 없으면
    합성 대신 SchemaError를 던져 재시도 피드백에 포함시킨다
    (DUP-001 유령 에러 원천 제거).
    P27: thicken_body가 본문 600자 미만인 분석에 완결 문장 불릿을
    병합한다 (결정적 확장).
    P56: 병합은 normalize에서 하지 않는다 — 본문 수리보다 먼저
    병합하면 수리가 발동하지 않아 불릿 문장이 본문에 반복된 채
    발행됐다 (2026-12-17호). 최종 attempt·선택 단계에서 수리 뒤
    _merge_bullets_last_resort로만 병합한다.
    P42: allow_missing_summary=True는 요약 수리 fail-soft 전용이다 —
    누락 summary를 합성하지 않고 빈 값으로 통과시키며, 판정은
    validate의 hard 게이트(briefing summary 필수)가 맡는다."""
    brief = []
    for i, b in enumerate(_list(issue.get("briefing")), start=1):
        if isinstance(b, str):
            b = {"headline": b}
        if not isinstance(b, dict):
            continue
        hid = _text(b.get("id"))
        headline = _text(b.get("headline") or b.get("title"))
        if not hid or hid.isdigit() or len(hid) < 3:
            hid = slug(headline or f"s{i}")
        hid = hid.replace(" ", "-")[:40]
        summary = _text(b.get("summary") or b.get("dek"))
        if not summary and not allow_missing_summary:
            raise SchemaError(f"briefing[{i}] (id={hid}): summary 누락 — headline 복제 금지")
        brief.append(
            {
                "id": hid,
                "headline": headline or hid,
                "summary": summary[:400],
            }
        )
    ids = {b["id"] for b in brief}

    analysis = []
    _headline_missing = 0
    for i, a in enumerate(_list(issue.get("analysis")), start=1):
        if isinstance(a, str):
            a = {"title": a, "body": [a]}
        if not isinstance(a, dict):
            continue
        hid = _text(a.get("id")) or (brief[i - 1]["id"] if i - 1 < len(brief) else f"s{i}")
        # P60: 제목 키 별칭(heading/name/h)도 받는다. 전량 누락이 키
        # 이름 변경 때문이면 합성 없이 실제 제목을 살리는 쪽이 안전하다.
        _raw_title = _text(a.get("title") or a.get("headline")
                           or a.get("heading") or a.get("name")
                           or a.get("h"))
        title = _raw_title or hid
        if not _raw_title:
            # P27: 헤드라인 누락 카운트 (전량 누락 시 아래에서 SchemaError).
            # ID 폴백 제목은 렌더링·겹침 판정을 오염시키므로, 전량 누락은
            # 합성하지 않고 재시도 피드백으로 돌린다 (P10 패턴).
            _headline_missing += 1
        bullets = [_text(x) for x in _list(a.get("bullets")) if _text(x)]
        body = [_text(x) for x in _list(a.get("body")) if _text(x)]
        if not bullets:
            bullets = [title]
        while len(bullets) < 2:
            bullets.append("교차검증 전입니다. 공식 페이지를 열어 수치를 다시 보면 됩니다.")
        if not body:
            body = [title]
        # P56: 불릿 병합은 여기서 하지 않는다 (수리 뒤 최후 수단).
        body = thicken_body(body, bullets)
        tags = [_text(x).strip() for x in _list(a.get("tags")) if _text(x).strip()]
        # P0: 내부 ID 폴백 금지. 비어 있으면 비운 채로 두고 validate가 판단한다.
        tags = [t for t in tags if t != hid]
        sources = _sources(a.get("sources"))
        if not sources:
            sources = []
        take = _text(a.get("takeaway") or a.get("so") or a.get("point"))
        if "하십시오" in take:
            take = take.replace("하십시오", "하면 됩니다")
        # P0: 템플릿 생성 금지. 비어 있으면 비운 채로 두고 validate가 error로 잡는다.
        take = thicken_take(take, bullets, title)
        extra = _text(a.get("extra"))
        if extra in ("없음", "해당 없음", "없습니다", "-", "—"):
            extra = ""
        if extra and not extra.startswith("그 밖에"):
            extra = f"그 밖에: {extra}"
        analysis.append(
            {
                "id": hid if hid in ids or not ids else brief[min(i - 1, len(brief) - 1)]["id"],
                "n": i,
                "title": title if title[:1].isdigit() else f"{i}. {title}",
                "bullets": bullets[:8],
                "body": body[:6],
                "extra": extra,
                "takeaway": take,
                "tags": tags[:6],
                "sources": sources[:6],
            }
        )

    if allow_missing_summary:
        # 결정적 수정 묶음 1단계: LLM 요약 수리가 남긴 누락을 해당
        # analysis의 bullets·본문 문장으로 채운다. 못 채운 항목은 빈
        # 값으로 남아 validate hard 게이트가 판정한다 (P42 유지).
        _fill_missing_summaries(brief, analysis)

    # P27: 헤드라인 전량 누락 — ID 폴백 제목("2. nvidia-china-chips")으로
    # 호를 채우지 않고 SchemaError로 빨리 실패시켜 다음 attempt 피드백에
    # 포함시킨다 (2026-11-20호 attempt 3: 6개 분석 전부 헤드라인 없음).
    # 메시지에 "summary"를 넣지 않는다 — draft main의 요약 수리 경로가
    # 헤드라인 문제에 잘못 타는 것을 막는다. 일부만 누락된 경우는
    # ID 폴백 + 겹침 제외(_title_is_id_fallback)로 진행한다.
    if analysis and _headline_missing >= len(analysis):
        raise SchemaError("analysis headline 전량 누락 — 제목 없이 발행할 수 없습니다")

    keynums = []
    for k in _list(issue.get("keynums") or issue.get("keyNumbers")):
        if not isinstance(k, dict):
            continue
        val = _text(k.get("val") or k.get("value") or k.get("num"))
        lab = _text(k.get("lab") or k.get("label") or k.get("name"))
        sub = _text(k.get("sub") or k.get("note") or k.get("source"))
        if val and lab:
            keynums.append({"val": val, "lab": lab, "sub": sub or lab})

    timeline = []
    for t in _list(issue.get("timeline")):
        if not isinstance(t, dict):
            continue
        when = _text(t.get("t") or t.get("time") or t.get("date") or t.get("when"))
        d = _text(t.get("d") or t.get("event") or t.get("text") or t.get("what"))
        if when and d:
            timeline.append({"t": when, "d": d})
    # P57: LLM이 쓴 순서 그대로 내보내지 않고 시간순으로 정렬한다.
    timeline = _sort_timeline(timeline, _text(issue.get("date")))

    tips = []
    for t in _list(issue.get("tips")):
        if isinstance(t, str):
            # P0: via 디버그 값 금지. 비워 두고 validate가 error로 잡는다.
            tips.append({"title": t[:80], "body": t, "via": ""})
            continue
        if not isinstance(t, dict):
            continue
        title = _text(t.get("title") or t.get("h") or t.get("name"))
        body = _text(t.get("body") or t.get("text") or t.get("d"))
        if title and body:
            # P0: 기존 데이터의 '파이프라인' 디버그 값도 제거
            via = _text(t.get("via"))
            if via.lower() in ("파이프라인", "pipeline", "auto", "draft"):
                via = ""
            tips.append({"title": title, "body": body, "via": via})

    if len(analysis) < 2:
        have = {x["id"] for x in analysis}
        for b in brief:
            if b["id"] in have:
                continue
            analysis.append(
                {
                    "id": b["id"],
                    "n": len(analysis) + 1,
                    "title": f"{len(analysis)+1}. {b['headline']}",
                    "bullets": [b["summary"] or b["headline"], "교차검증 전입니다. 공식 페이지를 열어 수치를 다시 보면 됩니다."],
                    "body": thicken_body(
                        [b["summary"] or b["headline"]],
                        [b["summary"] or b["headline"], "교차검증 전입니다. 공식 페이지를 열어 수치를 다시 보면 됩니다."],
                    ),
                    "takeaway": thicken_take("", [b["summary"] or b["headline"]], b["headline"]),
                    "tags": [b["id"]],
                    "sources": [],
                }
            )
            if len(analysis) >= 2:
                break
    if keynums and all(str(k["val"]).isdigit() and str(k["lab"]).isdigit() for k in keynums):
        keynums = []
    # P44: keynums 결정적 수리 — 의미 위반 제거 + 본문 수치 충원.
    # 기존 제목 기반 폴백(아래)은 마지막 수단으로 남는다.
    keynums = _repair_keynums(keynums, analysis, snap)
    if len(keynums) < 3 and snap:
        # P12: 폴백은 "수치 + 의미 있는 lab + 발행처 sub"를 전부 만들 수 있을 때만 충원한다.
        # P10 폴백은 lab에 출처명(피드명), sub에 "수집 요약"을 넣어 깨진 keynums가
        # 그대로 발행되는 사고를 냈다. 유효 항목을 만들 수 없으면 강제 충원하지 않고
        # 적게 두는 쪽이 낫다 (부족분은 validate 게이트+재시도 피드백이 판단).
        # P16: 충원 후보를 analysis가 실제로 인용한 아이템으로 제한하고, 그 수치가
        # analysis 본문에도 등장할 때만 쓴다. 수집 전체에서 아무 수치나 끌어오면
        # 홈 카드와 심층 기사가 어긋난다 (2026-10-23: 77%·13개 카드 단절 실측).
        seen = {k["val"] for k in keynums}
        cited = {
            url_core(str(s.get("url") or ""))
            for a in analysis
            for s in (a.get("sources") or [])
            if isinstance(s, dict)
        }
        corpus = normalize_num_text(
            " ".join(_analysis_text(a) for a in analysis))
        corpus_flat = corpus.replace(",", "")
        for it in snap.get("items") or []:
            if url_core(str(it.get("url") or "")) not in cited:
                continue
            fb = _fallback_keynum(it, seen)
            if fb is None:
                continue
            surf = normalize_num_text(fb["val"])
            if surf not in corpus and surf.replace(",", "") not in corpus_flat:
                continue
            seen.add(fb["val"])
            keynums.append(fb)
            if len(keynums) >= 3:
                break
    # P0: 패딩 금지. 부족하면 그대로 두고 validator가 판단한다.
    # "01"·"교차검증 전" 같은 가짜 값으로 fail-closed 게이트를 속이지 않는다.
    if not tips:
        tips.append(
            {
                "title": "초안 숫자는 공식 페이지에서 다시 봅니다",
                "body": "RSS 요약은 잘립니다. 모델명·점수·일자는 회사 발표문을 연 뒤에 적으면 됩니다.",
                "via": "",
            }
        )

    keywords = [_text(x) for x in _list(issue.get("keywords")) if _text(x)]
    if len(keywords) < 3:
        keywords = [b["id"] for b in brief[:5]] or ["AI", "모델", "정책"]

    def _int(v, default: int) -> int:
        try:
            return int(v)
        except (TypeError, ValueError):
            return default

    def _read_mins() -> tuple[int, int]:
        # 읽기 시간은 LLM 선언이 아니라 실제 글자 수로 계산 (분당 500자)
        brief_chars = sum(len(b["headline"]) + len(b["summary"]) for b in brief)
        total_chars = (
            brief_chars
            + len(_text(issue.get("intro")))
            + sum(len(p) for a in analysis for p in a["body"])
            + sum(len(a["takeaway"]) + len(a.get("extra") or "") for a in analysis)
            + sum(len(t["title"]) + len(t["body"]) for t in tips)
        )
        brief_min = min(7, max(3, round(brief_chars / 500)))
        read_min = min(15, max(5, round(total_chars / 500)))
        return brief_min, read_min

    _brief_min, _read_min = _read_mins()

    out = {
        "date": _text(issue.get("date")),
        "title": _text(issue.get("title")) or (brief[0]["headline"] if brief else "초안"),
        "heroline": _text(issue.get("heroline")) or (brief[0]["headline"][:48] if brief else "초안"),
        "dek": _text(issue.get("dek")) or (brief[0]["summary"] if brief else "수집 파이프라인 초안입니다."),
        "tag": _text(issue.get("tag")) or (keywords[0] if keywords else "AI"),
        "briefMin": _brief_min,
        "readMin": _read_min,
        "briefing": brief,
        "keywords": keywords[:8],
        "mainEvent": (
            lambda me=(_text(issue.get("mainEvent")) or ""): (
                # P0: 내부 ID면 headline으로 폴백. 비어 있으면 비운 채로 validate가 판단.
                (brief[0]["headline"] if brief else "")
                if (me in {b["id"] for b in brief if isinstance(b, dict)})
                or not (len(me) >= 12)
                else me
            )
        )(),
        "keynums": keynums,
        "timeline": timeline,
        "intro": _text(issue.get("intro")) or "이 파일은 자동 초안입니다. 공식 문서 숫자와 출처 URL을 채운 뒤 발행합니다.",
        "analysis": analysis,
        "mood": _mood(issue.get("mood")),
        "tips": tips,
        "method": _text(issue.get("method"))
        or "수치는 각 회사의 발표 화면과 공식 문서, 주요 매체 보도에서 가져왔습니다. 자체 측정 벤치마크와 개인 사용량 화면의 값은 본문에 그 사실을 함께 적었으며, 이 리포트는 외부 독립 검증 전입니다.",
        "draft": True,
    }
    return out


def published_lock(path: Path) -> bool:
    """덮어쓰기 잠금. AGENTS.md 규칙 그대로: `draft` 키가 없는 호 =
    손으로 고친 호라 파이프라인이 덮지 않는다.

    P19: 예전 구현은 `not cur.get("draft")`라 draft:false(파이프라인이
    발행 확정한 호)까지 잠갔다. 발행 확정(run.py finalize_publish)이
    draft:false를 쓰기 시작하면, 같은 날짜 재발행이 sidecar로 빠져
    이미지 이관(P13/P17)이 죽는다. 키 존재 여부로 판정하면 손편집 호는
    계속 잠기고 파이프라인 발행 호는 재발행이 유지된다."""
    if not path.exists():
        return False
    try:
        cur = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return "draft" not in cur


# P15: preserve_images 유사도 매칭용 토큰화.
# 한국어 조사가 붙은 형태를 그대로 비교하므로 완전 일치 토큰만으로 셈한다.
_SIM_STOPWORDS = {
    "의", "를", "을", "이", "가", "은", "는", "에", "서", "와", "과", "도", "만",
    "으로", "로", "하기", "위한", "대한", "대해", "것", "수", "일", "및", "등",
}
_SIM_THRESHOLD = 0.6


def _sim_tokens(text) -> set[str]:
    """제목·본문 비교용 토큰 집합. 선행 번호("3. ")는 제거한다."""
    s = re.sub(r"^\s*\d+\.\s*", "", str(text or ""))
    parts = re.split(r"[^0-9a-zA-Z가-힣]+", s.lower())
    return {p for p in parts if len(p) >= 2 and p not in _SIM_STOPWORDS}


def _id_tokens(analysis_id) -> set[str]:
    return {p for p in re.split(r"[-_]", str(analysis_id or "").lower()) if len(p) >= 2}


def _title_is_id_fallback(a: dict) -> bool:
    """normalize이 제목을 ID로 대체했는지 (헤드라인 누락 폴백).

    P27: LLM 출력에 헤드라인이 전량 없으면 normalize이 ID를 제목으로
    쓴다 ("2. nvidia-china-chips"). 이 제목의 영문 토큰(nvidia)이
    _source_overlap 판정을 오염시켜, 잘못 복사된 URL이 "관련 있음"으로
    살아남았다 (2026-11-20호 attempt 3: Alibaba CBM URL). 제목이
    "{n}. {id}" 형태의 순수 슬러그이면 ID 폴백이다."""
    title = str(a.get("title") or "")
    title = re.sub(r"^\s*\d+\.\s*", "", title).strip()
    aid = str(a.get("id") or "").strip()
    return (bool(title) and bool(aid) and title.lower() == aid.lower()
            and re.fullmatch(r"[a-z0-9][a-z0-9-]*", title) is not None)


def _analysis_text(a: dict, include_title: bool = True) -> str:
    parts = [str(a.get("title") or "")] if include_title else []
    for key in ("bullets", "body"):
        v = a.get(key)
        if isinstance(v, list):
            parts += [str(x) for x in v]
    parts.append(str(a.get("takeaway") or ""))
    return " ".join(parts)


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _image_similarity(prev_a: dict, new_a: dict) -> float:
    """이전 분석과 새 분석이 같은 이야기인지 점수화 (0~4).

    신호 4종 합산: id 토큰 · 제목 토큰 · 본문 토큰 · 출처 URL 겹침.
    2026-10-23 실측 보정: 같은 이야기(ms-medical-diagnostic→ms-medical-ai)는
    1.24, 출처 URL만 겹치는 다른 이야기(mit-agents-island→ms-medical-ai,
    attach_sources 교차 오염)는 0.39가 최대였다. 임계값 0.6은 그 사이에 둔다.
    """
    score = _jaccard(_id_tokens(prev_a.get("id")), _id_tokens(new_a.get("id")))
    score += _jaccard(_sim_tokens(prev_a.get("title")), _sim_tokens(new_a.get("title")))
    score += _jaccard(_sim_tokens(_analysis_text(prev_a)), _sim_tokens(_analysis_text(new_a)))
    prev_urls = {url_core(str(s.get("url") or "")) for s in prev_a.get("sources") or [] if isinstance(s, dict)}
    new_urls = {url_core(str(s.get("url") or "")) for s in new_a.get("sources") or [] if isinstance(s, dict)}
    score += _jaccard(prev_urls, new_urls)
    return score


def _existing_images(a: dict, public_root: Path) -> list:
    """분석에 등록된 이미지 중 참조 파일이 public/ 아래에 실존하는 것만."""
    keep = []
    for im in a.get("images") or []:
        if not isinstance(im, dict):
            continue
        src = str(im.get("src") or "")
        if src.startswith("/img/") and (public_root / src.lstrip("/")).is_file():
            keep.append(im)
    return keep


def preserve_images(new_issue: dict, prev_issue: dict, public_root: Path) -> int:
    """P13/P15: 같은 날짜 재발행 시 이전 발행본에 등록된 이미지를 새 호로 이관.

    배경: imggen이 등록한 호도 draft=True라서, 같은 날짜로 파이프라인을
    재실행하면 새 초안이 issue JSON을 통째로 덮어써 등록 이미지가 사라졌다
    (2026-10-16·10-23호에서 실제 발생).

    P15: 1차 id 일치만으로는 부족했다 — 재발행 때 LLM이 분석 id를 바꾸면
    (예: ms-medical-diagnostic → ms-medical-ai) 같은 이야기인데도 이미지가
    탈락해 파일 4장 중 1장만 라이브에 남았다 (2026-10-23 실측).
    2단계로 나눈다: ① id 일치 항목을 먼저 이관하고, ② 남은 항목은
    제목·본문·출처 유사도(_image_similarity ≥ 0.6)로 1:1 탐욕 매칭한다.
    출처 URL 겹침만으로는 임계값에 못 미치게 설계해, 교차 오염된 출처 때문에
    엉뚱한 일러스트가 붙는 것을 막는다. 반환값은 이관된 이미지 수.
    """
    prev_analyses = [a for a in prev_issue.get("analysis", []) if isinstance(a, dict)]
    moved = 0
    used_prev: set[int] = set()

    # 1차: id 일치
    prev_by_id = {a.get("id"): a for a in prev_analyses}
    remaining_new: list[dict] = []
    for a in new_issue.get("analysis", []):
        if not isinstance(a, dict):
            continue
        pa = prev_by_id.get(a.get("id"))
        if pa is not None and id(pa) not in used_prev:
            used_prev.add(id(pa))
            keep = _existing_images(pa, public_root)
            if keep:
                a["images"] = keep
                moved += len(keep)
                continue
        remaining_new.append(a)

    # 2차: 유사도 매칭 (id가 바뀐 같은 이야기)
    prev_pool = [
        pa for pa in prev_analyses
        if id(pa) not in used_prev and _existing_images(pa, public_root)
    ]
    candidates: list[tuple[float, dict, dict]] = []
    for na in remaining_new:
        if na.get("images"):
            continue
        for pa in prev_pool:
            sim = _image_similarity(pa, na)
            if sim >= _SIM_THRESHOLD:
                candidates.append((sim, na, pa))
    candidates.sort(key=lambda c: -c[0])
    taken_new: set[int] = set()
    taken_prev: set[int] = set()
    for _sim, na, pa in candidates:
        if id(na) in taken_new or id(pa) in taken_prev:
            continue
        keep = _existing_images(pa, public_root)
        if not keep:
            continue
        na["images"] = keep
        moved += len(keep)
        taken_new.add(id(na))
        taken_prev.add(id(pa))
    return moved


def _disk_image_candidates(date: str, root: Path) -> list[dict]:
    """디스크에 파일이 실존하는 이미지 후보. 메타 파일 우선, 없으면 파일명에서
    구 분석 id를 복원한다 (<id>-<prompthash8>.webp 규칙)."""
    cands: list[dict] = []
    seen_src: set[str] = set()
    public_root = root / "public"
    meta_dir = root / "content" / "pipeline" / "images"
    if meta_dir.is_dir():
        for mf in sorted(meta_dir.glob(f"{date}-*.json")):
            try:
                meta = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:
                continue
            src = str(meta.get("src") or "")
            if not src.startswith("/img/"):
                continue
            if not (public_root / src.lstrip("/")).is_file():
                continue
            seen_src.add(src)
            cands.append({
                "analysis_id": str(meta.get("analysis") or ""),
                "title": str(meta.get("title") or ""),
                "src": src,
                "alt": str(meta.get("alt") or ""),
            })
    img_dir = public_root / "img" / date
    if img_dir.is_dir():
        for f in sorted(img_dir.glob("*.webp")):
            src = f"/img/{date}/{f.name}"
            if src in seen_src:
                continue
            stem = re.sub(r"-[0-9a-f]{8}$", "", f.stem)
            cands.append({"analysis_id": stem, "title": "", "src": src, "alt": ""})
    return cands


def restore_images_from_disk(new_issue: dict, date: str, root: Path) -> int:
    """P17: 디스크 파일 기반 이미지 복원.

    preserve_images는 *이전 JSON에 등록된* 이미지만 이관하므로, 한 번
    JSON에서 탈락한 이미지는 파일·메타가 디스크에 남아 있어도 복원 경로가
    없었다 (2026-10-23호: 파일 4장인데 발행 JSON은 0장 — 3차 평가에서
    '이미지 증발 재발'로 지적). 메타와 파일을 스캔해, 이미지가 없는 새
    분석과 id·제목 유사도로 1:1 매칭해 재등록한다. id 토큰을 공유하지
    않으면 매칭하지 않는다 — 엉뚱한 일러스트가 붙는 것보다 비어 있는
    쪽이 안전하다. 반환값은 복원된 이미지 수."""
    public_root = root / "public"
    taken_src: set[str] = set()
    for a in new_issue.get("analysis", []):
        if isinstance(a, dict):
            for im in _existing_images(a, public_root):
                taken_src.add(str(im.get("src") or ""))
    cands = [c for c in _disk_image_candidates(date, root)
             if c["src"] not in taken_src]
    if not cands:
        return 0

    def _dims(src: str) -> tuple[int, int]:
        try:
            from PIL import Image

            with Image.open(public_root / src.lstrip("/")) as im:
                return im.size
        except Exception:
            return 1200, 675

    pairs: list[tuple[float, dict, dict]] = []
    for a in new_issue.get("analysis", []):
        if not isinstance(a, dict) or a.get("images"):
            continue
        a_id_toks = _id_tokens(a.get("id"))
        if not a_id_toks:
            continue
        for c in cands:
            c_id_toks = _id_tokens(c["analysis_id"])
            if not (a_id_toks & c_id_toks):
                continue
            score = _jaccard(a_id_toks, c_id_toks)
            if c["title"]:
                score += _jaccard(_sim_tokens(c["title"]),
                                   _sim_tokens(a.get("title")))
            if score >= _SIM_THRESHOLD:
                pairs.append((score, a, c))
    pairs.sort(key=lambda p: -p[0])
    used_a: set[int] = set()
    used_c: set[str] = set()
    restored = 0
    for _score, a, c in pairs:
        if id(a) in used_a or c["src"] in used_c:
            continue
        w, h = _dims(c["src"])
        a["images"] = [{
            "src": c["src"],
            "caption": "AI 생성 일러스트 (실제 사진 아님)",
            "alt": c["alt"] or "AI 생성 추상 일러스트",
            "width": w,
            "height": h,
        }]
        used_a.add(id(a))
        used_c.add(c["src"])
        restored += 1
    return restored


REPAIR_PROMPT = """당신은 '5분 AI 뉴스' 편집 보조입니다. 초안 JSON에서 누락된 briefing summary만 채웁니다.

규칙:
- summary는 headline을 복사하지 않고, 근거 문맥에 있는 사실만으로 1~2문장(120자 이내)으로 압축합니다.
- 없는 사실을 지어내지 않습니다. 숫자는 근거 문맥에 있는 것만 씁니다.
- 출력은 JSON 객체 하나만: {"summaries": {"<id>": "<summary>", ...}}"""


def _missing_summary_ids(issue: dict) -> list[str]:
    """P42: summary/dek가 빈 briefing의 id 목록 (수리 전후 비교용)."""
    out = []
    for b in _list(issue.get("briefing")):
        if isinstance(b, dict) and not _text(b.get("summary") or b.get("dek")):
            out.append(_text(b.get("id")) or "?")
    return out


def _write_summary_repair_sidecar(pipe: Path, date: str, attempt: int,
                                  missing_before: list[str],
                                  still_missing: list[str], *,
                                  selection: bool = False) -> None:
    """P42: 요약 수리 fail-soft 기록. validate sidecar와 파일명이 겹치면
    validate가 자기 리포트로 덮어쓰므로 별도 이름으로 남긴다."""
    try:
        suffix = "selection" if selection else f"attempt{attempt}"
        path = pipe / f"{date}.summary-repair.{suffix}.json"
        rep = {
            "date": date,
            "attempt": attempt,
            "missing_before": missing_before,
            "fixed": [x for x in missing_before if x not in still_missing],
            "still_missing": still_missing,
            "outcome": "fail-soft: proceeded to validation",
        }
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        print(f"[draft] summary repair sidecar written: {path}", flush=True)
    except Exception as e:
        print(f"WARN summary repair sidecar failed: {e}", file=sys.stderr)


def _repair_missing_summaries(issue: dict, snap: dict, chat_fn,
                              *, max_rounds: int = 1) -> bool:
    """수리 회전은 최대 2회. 부분 성공했을 때만 남은 id로 한 번 더 요청.

    기존 요약은 변경하지 않으며 호출 실패/무진전 시 즉시 중단한다.
    완성하지 못한 요약은 P42 fail-soft + 기존 validate hard 게이트가 판정한다.
    """
    for _ in range(max(0, min(max_rounds, 2))):
        before = len(_missing_summary_ids(issue))
        if not before:
            return False
        if _repair_missing_summaries_round(issue, snap, chat_fn):
            return True
        if len(_missing_summary_ids(issue)) >= before:
            return False
    return False


def _parse_summary_response(raw: str, requested: set[str]) -> dict:
    """요약 전용 응답은 엄격히 파싱하고 요청 외/중복 id를 전부 거부."""
    def unique_pairs(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"duplicate JSON key: {k}")
            obj[k] = v
        return obj

    # 모델의 일반적인 Markdown JSON fence만 허용; 잘못된 JSON은 수리하지 않는다.
    raw = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, re.IGNORECASE)
    obj = json.loads(fenced.group(1) if fenced else raw,
                     object_pairs_hook=unique_pairs)
    if not isinstance(obj, dict) or set(obj) != {"summaries"}:
        raise ValueError("expected summaries object")
    sums = obj["summaries"]
    if not isinstance(sums, dict) or set(sums) - requested:
        raise ValueError("unexpected summary id")
    if any(not isinstance(v, str) for v in sums.values()):
        raise ValueError("summary value must be text")
    return sums


def _bounded_summary_chat(call, budget: int):
    """두 회전이 공유하는 총 호출 시간 예산. 본문 수리와 별도 프롬프트."""
    deadline = None

    def invoke(user):
        nonlocal deadline
        if deadline is None:
            deadline = time.monotonic() + budget
        remaining = int(deadline - time.monotonic())
        if remaining < 1:
            raise TimeoutError("summary repair budget exhausted")
        return call(user, remaining)

    return invoke


def _repair_missing_summaries_round(issue: dict, snap: dict, chat_fn) -> bool:
    """P18: briefing summary 통째 생략 샘플의 수리.

    실측 (2026-11-06호 attempt 1): LLM이 briefing 전 항목(7개)의 summary를
    생략한 샘플이 나와 attempt가 rc=4로 통째로 소모됐다. 같은 패턴이
    10/25·10/27·10/30·11/02·11/04·11/05·11/07에도 반복됐다.
    값을 코드로 합성(복제)하는 것은 금지(P10)이므로, 누락 항목만 근거
    (같은 id analysis의 불릿·본문 + headline과 토큰이 겹치는 수집 아이템
    요약)와 함께 LLM에 다시 써 달라고 요청한다. 전부 채워졌을 때만
    True, 아니면 False → 호출부는 P42 fail-soft 경로를 따른다
    (부분 성공분은 유지, 남은 누락은 validate가 판정)."""
    briefs = [b for b in _list(issue.get("briefing")) if isinstance(b, dict)]
    missing = [b for b in briefs
               if not _text(b.get("summary") or b.get("dek"))]
    if not missing:
        return False
    # Ambiguous/missing raw ids cannot be safely repaired by id.
    ids = [_text(b.get("id")) for b in briefs]
    missing_ids = [_text(b.get("id")) for b in missing]
    if any(not hid or ids.count(hid) != 1 for hid in missing_ids):
        return False
    analyses = {_text(a.get("id")): a
                for a in _list(issue.get("analysis")) if isinstance(a, dict)}
    items = (snap or {}).get("items") or []
    req = []
    for b in missing:
        hid = _text(b.get("id"))
        headline = _text(b.get("headline") or b.get("title"))
        ev: list[str] = []
        a = analyses.get(hid)
        if a:
            bl = [_text(x) for x in _list(a.get("bullets")) if _text(x)]
            if bl:
                ev.append("같은 기사 분석 불릿: " + " / ".join(bl[:3]))
            body = [_text(x) for x in _list(a.get("body")) if _text(x)]
            if body:
                ev.append("같은 기사 분석 본문: " + body[0][:300])
        probe = {"title": headline, "bullets": [], "body": [], "takeaway": ""}
        scored = sorted(((_source_overlap(probe, it), it) for it in items),
                        key=lambda x: -x[0])
        for ov, it in scored[:2]:
            if ov >= 1 and it.get("summary"):
                ev.append(f"수집 요약({it.get('source')}): "
                          f"{str(it['summary'])[:200]}")
        req.append({"id": hid, "headline": headline, "evidence": ev})
    try:
        raw = chat_fn(json.dumps({"briefing": req}, ensure_ascii=False))
        sums = _parse_summary_response(raw, set(missing_ids))
    except (Exception, SystemExit) as e:
        print(f"[draft] summary repair call failed: {e}", file=sys.stderr)
        return False
    fixed = omitted = empty_or_short = headline_repeat = 0
    for b in missing:
        hid = _text(b.get("id"))
        headline = _text(b.get("headline") or b.get("title"))
        s = _text(sums.get(hid))
        if hid not in sums:
            omitted += 1
        elif not s or len(s) < 10:
            empty_or_short += 1
        elif s == headline:
            headline_repeat += 1
        else:
            b["summary"] = s[:400]
            fixed += 1
    print(f"[draft] summary repair: {fixed}/{len(missing)} fixed")
    print(f"[draft] summary repair rejected: {omitted=} {empty_or_short=} {headline_repeat=}")
    return fixed == len(missing)


# 본문 수리 상수 (2단계 개편). 게이트 기준 600자는 그대로 두고,
# 수리 발동 문턱은 620자(문턱 바로 위에서 요동하는 본문도 미리
# 채운다), 수리 목표는 700자(다음 재작성·병합에서 깎여도 남게),
# 도달 판정은 620자 이상으로 분리한다.
BODY_REPAIR_TRIGGER = 620
BODY_REPAIR_TARGET = 700
BODY_REPAIR_REACHED = 620
BODY_REPAIR_TIMEOUT = 90  # 수리 호출 1회 상한(초)

REPAIR_BODY_PROMPT = """당신은 '5분 AI 뉴스' 편집 보조입니다. 본문이 짧은 분석에 덧붙일 문장만 새로 씁니다.

규칙:
- 기존 본문은 다시 쓰지 않습니다. 각 분석마다 기존 본문 뒤에 이어 붙일 완전한 문장들만 돌려줍니다. 기존 문장을 반복하거나 바꿔 쓰지 않습니다.
- 각 분석마다 target(목표 글자수 700자)과 deficit(부족분)이 주어집니다. deficit은 현재 본문에 더해야 할 최소 글자수입니다. 조금만 늘리고 멈추지 말고, 덧붙이는 문장 합계가 deficit을 넘도록 충분히 쓰세요.
- 없는 사실을 지어내지 않습니다. 숫자는 evidence와 number_mentions, 현재 본문·불릿에 있는 것만 쓰고, 새 숫자를 만들지 않습니다.
- 덧붙이는 내용은 배경·맥락·측정 조건·비교처럼 근거에서 확인되는 것으로만 씁니다. 편집 메모 투("칸에 적으면" 등)는 쓰지 않습니다.
- 모든 문장은 완전한 문장으로 끝냅니다.
- 출력은 JSON 객체 하나만: {"additions": {"<id>": ["<덧붙일 문장>", ...], ...}}"""


def _body_total(a: dict) -> int:
    """validate BODY-TOTAL과 같은 잣대: 문단을 공백으로 이은 전체 길이."""
    body = a.get("body", "")
    return len(" ".join(body)) if isinstance(body, list) else len(str(body))


def _split_sentences(text: str) -> list[str]:
    """덧붙이기 후보를 문장 단위로 나눈다. 소수점(9.8)은 문장 경계가
    아니므로 종결 부호 뒤 공백에서만 자른다."""
    parts = re.split(r"(?<=[.!?…。])\s+", (text or "").strip())
    return [s.strip() for s in parts if s.strip()]


def _sentence_key(s: str) -> str:
    """중복 판정용 정규화: 공백·문장부호를 지운 비교 키."""
    return re.sub(r"[\s.!?…。\"\'”’』」)]+", "", s or "")


def _is_duplicate_sentence(sent: str, existing_keys: list[str]) -> bool:
    """기존 본문 문장과 같거나 거의 같은 문장인가. 완전 일치, 한쪽이
    다른쪽을 포함, 또는 순서 유사도 0.88 이상이면 중복."""
    key = _sentence_key(sent)
    if not key:
        return True
    for ek in existing_keys:
        if not ek:
            continue
        if key == ek or key in ek or ek in key:
            return True
        if difflib.SequenceMatcher(None, key, ek).ratio() >= 0.88:
            return True
    return False


def _num_canon(surface: str) -> str:
    """validate와 같은 수치 canon. validate를 먼저 불러온 쪽에서 draft
    상단 import가 미초기화 validate에 닿지 않도록 늦게 불러온다."""
    from validate import _canon_num
    return _canon_num(surface)


def _repair_allowed_canons(a: dict, collected_by_url: dict) -> set[str]:
    """덧붙이기 문장에 허용되는 수치 canon 집합.

    validate NUMBERS-UNGROUNDED와 같은 범위·같은 canon 함수를 쓴다
    (인용 출처 + 같은 이야기 아이템). 기존 본문·불릿·시사점에 이미
    있는 표기도 허용한다 — 본문에 이미 실린 수치를 덧붙이기에서
    반복하는 것은 새 수치가 아니다. 출처 조인이 안 되면 기존 표기만
    으로 보수적으로 판정한다."""
    # validate를 먼저 불러온 쪽에서 draft 상단 import가 미초기화
    # validate에 닿지 않도록 여기서 늦게 불러온다 (파일 끝 주석 참조).
    from validate import allowed_number_canons
    allowed: set[str] = set()
    grounded = allowed_number_canons(a, collected_by_url)
    if grounded:
        allowed |= grounded
    for t in ([_text(a.get("takeaway"))]
              + [_text(x) for x in _list(a.get("body"))]
              + [_text(x) for x in _list(a.get("bullets"))]):
        for m in NUM_RE.finditer(normalize_num_text(t)):
            allowed.add(_num_canon(m.group(0)))
    return allowed


def _salvage_additions(a: dict, cand: list, allowed: set[str]):
    """덧붙이기 후보에서 살릴 문장만 골라 본문에 붙인다 (문단 단위
    salvage). 후보 전체를 버리지 않고 조각 문장·중복 문장·허용 밖
    숫자가 든 문장만 빼낸다. 기존 본문 문장은 한 글자도 바꾸지 않고,
    살린 문장은 새 문단(80자 이상일 때)이나 마지막 완결 문단 끝에
    붙인다. 반환: (붙인 글자수, 버린 사유별 개수)."""
    body = [_text(x) for x in _list(a.get("body")) if _text(x)]
    existing_keys = [_sentence_key(s) for p in body
                     for s in _split_sentences(p)]
    kept: list[str] = []
    dropped: dict[str, int] = {}
    for chunk in cand:
        for sent in _split_sentences(_text(chunk)):
            if not _para_complete(sent):
                dropped["incomplete-sentence"] = \
                    dropped.get("incomplete-sentence", 0) + 1
                continue
            if _is_duplicate_sentence(
                    sent, existing_keys + [_sentence_key(s) for s in kept]):
                dropped["duplicate"] = dropped.get("duplicate", 0) + 1
                continue
            canons = {_num_canon(m.group(0)) for m in
                      NUM_RE.finditer(normalize_num_text(sent))}
            if not canons <= allowed:
                dropped["new-number"] = dropped.get("new-number", 0) + 1
                continue
            kept.append(sent)
    if not kept:
        return 0, dropped
    # 덧붙인 문장의 영어 규모 단위는 본문과 같은 환산을 거친다
    # (기존 본문은 건드리지 않는다).
    addition = convert_english_units(" ".join(kept))
    if len(addition) >= 80 and len(body) < 6:
        body.append(addition)
    else:
        # 80자 미만 덧붙이기를 새 문단으로 두면 BODY-LENGTH(문단 80자
        # 미만 hard)에 새로 걸린다. 둘째·셋째 문단부터 거슬러 올라가
        # 완결된 문단 끝에 붙인다.
        idx = None
        for i in range(min(2, len(body) - 1), -1, -1):
            if _para_complete(body[i]):
                idx = i
                break
        if idx is None:
            if len(addition) < 80:
                return 0, {**dropped, "no-anchor-para": len(kept)}
            body.append(addition)
        else:
            body[idx] = body[idx] + " " + addition
    a["body"] = body
    return len(addition) + 1, dropped


def _repair_bodies_round(issue: dict, snap: dict, chat_fn,
                         targets: list, entries: dict) -> int:
    """본문 수리 1회전: targets(620자 미만 분석)에 덧붙이기 수리 호출
    1회를 적용한다. 채택된 분석 수를 돌려주고, entries[aid]에 회전
    결과를 누적한다. 호출 자체가 실패하면 전 targets에 call-failed를
    남기고 -1을 돌려준다 (호출측이 반복을 중단하는 신호)."""
    items = (snap or {}).get("items") or []
    by_core: dict[str, dict] = {}
    for it in items:
        if it.get("url"):
            by_core.setdefault(url_core(str(it["url"])), it)
    req = []
    for a in targets:
        ev: list[str] = []
        mentions: list[str] = []
        for s in a.get("sources") or []:
            if isinstance(s, dict):
                it = by_core.get(url_core(str(s.get("url") or "")))
                if it is not None and it.get("summary"):
                    # 근거 요약 절단은 입력 payload와 같은 450자.
                    ev.append(f"인용 출처 요약({it.get('source')}): "
                              f"{str(it['summary'])[:450]}")
                    for m in number_mentions(str(it["summary"])):
                        if m not in mentions:
                            mentions.append(m)
        req.append({
            "id": _text(a.get("id")),
            "title": _text(a.get("title")),
            "body": [_text(x) for x in _list(a.get("body")) if _text(x)],
            "bullets": [_text(x) for x in _list(a.get("bullets")) if _text(x)],
            "takeaway": _text(a.get("takeaway")),
            "target": BODY_REPAIR_TARGET,
            "deficit": BODY_REPAIR_TARGET - _body_total(a),
            "evidence": ev[:3],
            "number_mentions": mentions[:12],
        })
    try:
        raw = chat_fn(json.dumps({"analyses": req}, ensure_ascii=False))
        obj = extract_json(raw)
    except Exception as e:
        print(f"[draft] body repair call failed: {e}", file=sys.stderr)
        for a in targets:
            entries[_text(a.get("id"))]["result"] = "call-failed"
        return -1
    additions = obj.get("additions") if isinstance(obj, dict) else None
    if not isinstance(additions, dict):
        for a in targets:
            entries[_text(a.get("id"))]["result"] = "call-failed"
        return -1
    fixed = 0
    for a in targets:
        aid = _text(a.get("id"))
        ent = entries[aid]
        cand = additions.get(aid)
        if not isinstance(cand, list) or not cand:
            print(f"[draft] body repair skip {aid}: no-candidate")
            ent["result"] = "no-candidate"
            continue
        allowed = _repair_allowed_canons(a, by_core)
        added, dropped = _salvage_additions(a, cand, allowed)
        ent["dropped"] = dropped
        if not added:
            # 전부 버려졌으면 대표 사유를 남긴다 (P45 거절 사유 로그).
            reason = max(dropped, key=dropped.get) if dropped else "not-longer"
            if reason == "duplicate":
                reason = "duplicate-only"
            print(f"[draft] body repair skip {aid}: {reason}")
            ent["result"] = reason
            continue
        ent["result"] = "adopted"
        ent["after"] = _body_total(a)
        fixed += 1
    return fixed


def _repair_deadline() -> float | None:
    """run.py가 심어 둔 파이프라인 마감 시각(epoch). 없으면 None."""
    raw = os.environ.get("FIV_PIPELINE_DEADLINE_EPOCH")
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def _repair_short_bodies(issue: dict, snap: dict, chat_fn,
                         report_out: list | None = None,
                         max_rounds: int = 2,
                         deadline_epoch: float | None = None) -> int:
    """본문 길이 수리 (덧붙이기 방식). 채택한 분석 수를 돌려준다.

    2단계 개편: 최종 attempt에서만 돌던 수리를 모든 attempt에서
    돌리고(호출측이 max_rounds로 1~2회전을 정한다), 본문 전체
    재작성 대신 덧붙일 문장만 받아 기존 본문을 건드리지 않는다.
    발동 문턱 620자 미만, 목표 700자, 도달 판정 620자 이상 —
    채택(adopted: 살린 문장이 붙음)과 도달(reached: 최종 620자
    이상)을 분리해 기록한다. 게이트(600자)는 그대로고, 수리본도
    validate 전체를 통과해야 발행된다.

    시간 가드: 마감 시각(run.py가 스텝 예산 기준으로 심음) 안에
    수리 호출(90초 상한)이 끝나지 않으면 그 회전을 건너뛴다 —
    수리가 발행 자체를 시간 초과로 죽이면 안 된다."""
    if deadline_epoch is None:
        deadline_epoch = _repair_deadline()
    entries: dict[str, dict] = {}
    adopted_ids: set[str] = set()
    for round_no in range(1, max_rounds + 1):
        targets = [a for a in _list(issue.get("analysis"))
                   if isinstance(a, dict) and isinstance(a.get("body"), list)
                   and 0 < _body_total(a) < BODY_REPAIR_TRIGGER]
        if not targets:
            break
        for a in targets:
            aid = _text(a.get("id"))
            entries.setdefault(aid, {
                "id": aid, "before": _body_total(a), "after": _body_total(a),
                "reached": False, "rounds": []})
        if (deadline_epoch is not None
                and time.time() + BODY_REPAIR_TIMEOUT > deadline_epoch):
            print(f"[draft] body repair round {round_no} skipped: "
                  f"deadline guard", file=sys.stderr)
            for a in targets:
                aid = _text(a.get("id"))
                ent = entries[aid]
                ent["rounds"].append({"round": round_no,
                                      "result": "skipped-deadline",
                                      "after": _body_total(a)})
                ent["after"] = _body_total(a)
                ent["reached"] = ent["after"] >= BODY_REPAIR_REACHED
            break
        fixed = _repair_bodies_round(issue, snap, chat_fn, targets, entries)
        for a in targets:
            aid = _text(a.get("id"))
            ent = entries[aid]
            ent["rounds"].append({"round": round_no,
                                  "result": ent.pop("result", "unknown"),
                                  "after": _body_total(a),
                                  "dropped": ent.pop("dropped", {})})
            ent["after"] = _body_total(a)
            ent["reached"] = ent["after"] >= BODY_REPAIR_REACHED
            if ent["rounds"][-1]["result"] == "adopted":
                adopted_ids.add(aid)
        if fixed < 0:
            break  # 호출 실패 — 반복하지 않는다
        print(f"[draft] body repair round {round_no}: "
              f"{fixed}/{len(targets)} adopted")
    if not entries:
        return 0
    reached = sum(1 for e in entries.values() if e["reached"])
    for e in entries.values():
        print(f"[draft] body repair result {e['id']}: "
              f"{e['before']} -> {e['after']} "
              f"({'reached 620' if e['reached'] else 'still short'})")
    print(f"[draft] body repair: {len(adopted_ids)}/{len(entries)} fixed, "
          f"{reached}/{len(entries)} reached 620")
    if report_out is not None:
        report_out.extend(entries.values())
    return len(adopted_ids)


def _write_body_repair_sidecar(pipe: Path, date: str, attempt: int,
                               report: list) -> None:
    """P47: 본문 수리 도달 여부를 구조화해 남긴다 (P45 거절 사유 로그의
    구조화판). validate sidecar와 이름이 겹치지 않게 별도 파일로 둔다."""
    try:
        path = pipe / f"{date}.body-repair.attempt{attempt}.json"
        rep = {
            "date": date,
            "attempt": attempt,
            "targets": len(report),
            "reached": sum(1 for r in report if r.get("reached")),
            "analyses": report,
        }
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        print(f"[draft] body repair sidecar written: {path}", flush=True)
    except Exception as e:
        print(f"[draft] body repair sidecar skipped: {e}", file=sys.stderr)


# P60: 게이트 실패의 결정적 부분 구제. 2026-12-22호는 근거 없는 수치
# 1~2건과 중복 게이트 때문에 attempt 3개가 전부 죽었다. 본문 길이
# 부족을 덧붙이기 수리로 해결한 것과 같은 철학으로, 나쁜 문장만 걷어내고
# 나머지를 살린다. 게이트 기준은 건드리지 않는다 — 구제본도 validate가
# 그대로 판정한다. 패널 4석(2026-12-23) 조건부 찬성의 공통 조건 반영:
# analysis 단위 트랜잭션(새 depth error가 생기면 그 analysis만 되돌림),
# 교차 인용 고정점 재계산, 제거 상한, 첫 문장·지시어 연쇄 보호,
# takeaway가 비면 되돌림, 수치 구제 뒤에 DUP 충전(요약에 나쁜 수치가
# 옮겨 타지 않게), 멱등.
# 상한은 2026-12-22호 재생 실측으로 잡았다: 같은 나쁜 수치가 불릿·본문에
# 3번 반복된 경우(att-settlement 5900만)는 걷어내도 글이 서지만, 서로
# 다른 나쁜 수치가 3종 이상이면 초안 자체가 흔들리는 신호라 되돌린다.
_SALVAGE_MAX_REMOVED = 4
_SALVAGE_MAX_BAD_CANONS = 2
_SALVAGE_MAX_BODY_RATIO = 0.30
_SALVAGE_ORPHAN_PREFIXES = (
    "이는", "이 때문에", "그 결과", "반면", "한편", "또한",
    "이 수치는", "이 숫자는", "그래서", "따라서",
)


def _bad_numbers_in(text: str, allowed: set[str]) -> list[str]:
    """문장 안 수치 중 허용 canon 집합 밖에 있는 표기 목록."""
    return [m.group(0) for m in NUM_RE.finditer(normalize_num_text(text))
            if _num_canon(m.group(0)) not in allowed]


def _try_salvage_analysis(a: dict, allowed: set[str]):
    """analysis 하나에서 근거 없는 수치가 든 문장만 제거해 본다.

    반환: (적용 여부, 제거 기록 목록, 되돌린 사유). 적용이 False면
    a는 건드리지 않는다 — 상한·보호 규칙에 걸리면 원본 그대로 게이트
    판정에 맡긴다(구제가 새 실패를 만들면 안 된다)."""
    from validate import _slot_status

    removals: list[dict] = []

    def _record(field: str, sent: str, bad: list[str]) -> None:
        removals.append({"id": _text(a.get("id")), "field": field,
                         "sentence": sent, "bad": bad})

    # bullets: 나쁜 수치가 든 불릿은 통째로 뺀다. 최소 2개는 남아야 한다.
    bullets = [_text(x) for x in _list(a.get("bullets")) if _text(x)]
    kept_bullets = []
    for b in bullets:
        bad = _bad_numbers_in(b, allowed)
        if bad:
            _record("bullets", b, bad)
        else:
            kept_bullets.append(b)
    if removals and len(kept_bullets) < 2:
        return False, removals, "bullets-min"

    # body: 문단별 문장 단위 제거. 첫 문장이 대상이면 되돌리고,
    # 제거한 문장 뒤 문장이 지시어·접속어로 시작해도 되돌린다.
    body = [_text(x) for x in _list(a.get("body")) if _text(x)]
    flat = [(pi, s) for pi, p in enumerate(body)
            for s in _split_sentences(p)]
    bad_idx = {i for i, (_pi, s) in enumerate(flat)
               if _bad_numbers_in(s, allowed)}
    if bad_idx:
        # 되돌림 기록이 남도록 문제 문장을 먼저 기록한다.
        for i in sorted(bad_idx):
            _record("body", flat[i][1],
                    _bad_numbers_in(flat[i][1], allowed))
        if 0 in bad_idx:
            return False, removals, "first-sentence"
        for i in sorted(bad_idx):
            if i + 1 < len(flat) and flat[i + 1][1].startswith(
                    _SALVAGE_ORPHAN_PREFIXES):
                return False, removals, "orphan-follow"
        removals = [r for r in removals if r["field"] != "body"]
    kept_paras: list[str] = []
    removed_body_chars = 0
    for pi, p in enumerate(body):
        sents = _split_sentences(p)
        kept = []
        for s in sents:
            bad = _bad_numbers_in(s, allowed)
            if bad:
                _record("body", s, bad)
                removed_body_chars += len(s)
            else:
                kept.append(s)
        if kept:
            kept_paras.append(" ".join(kept))
    if bad_idx and not kept_paras:
        return False, removals, "body-empty"
    body_total = _body_total(a)
    if body_total and removed_body_chars / body_total > _SALVAGE_MAX_BODY_RATIO:
        return False, removals, "cap-ratio"

    # takeaway: why 슬롯을 맡는 필드라 제거 뒤 비거나 짧아지면 되돌린다.
    take = _text(a.get("takeaway"))
    kept_take = []
    take_removed = False
    for s in _split_sentences(take):
        bad = _bad_numbers_in(s, allowed)
        if bad:
            _record("takeaway", s, bad)
            take_removed = True
        else:
            kept_take.append(s)
    new_take = " ".join(kept_take)
    # validate 시사점 규칙(60자 이상·종결 어미)을 원래 만족했는데
    # 구제로 깨지면 새 hard 에러를 만드는 것이라 되돌린다
    # (2026-12-22호 attempt3 재생에서 실측).
    if take_removed and len(take) >= 60 and (
            len(new_take) < 60
            or new_take.count("다.") + new_take.count("요.") < 1):
        return False, removals, "takeaway-empty"

    # extra: 선택 필드라 비어도 된다.
    extra = _text(a.get("extra"))
    kept_extra = []
    for s in _split_sentences(extra):
        bad = _bad_numbers_in(s, allowed)
        if bad:
            _record("extra", s, bad)
        else:
            kept_extra.append(s)
    new_extra = " ".join(kept_extra)

    if not removals:
        return False, [], None
    if len(removals) > _SALVAGE_MAX_REMOVED:
        return False, removals, "cap-count"
    bad_canons = {_num_canon(b) for r in removals for b in r["bad"]}
    if len(bad_canons) > _SALVAGE_MAX_BAD_CANONS:
        return False, removals, "cap-distinct"

    # depth 연쇄 검사: 구제로 슬롯 결손이 새로 error 수준(2개 이상)이
    # 되면 되돌린다. 판정은 validate의 _slot_status를 그대로 쓴다.
    before_missing = sum(1 for v in _slot_status(a).values() if not v)
    cand = dict(a)
    cand["bullets"] = kept_bullets
    cand["body"] = kept_paras
    cand["takeaway"] = new_take
    cand["extra"] = new_extra
    after_missing = sum(1 for v in _slot_status(cand).values() if not v)
    if after_missing >= 2 and after_missing > before_missing:
        return False, removals, "depth"

    a["bullets"] = kept_bullets
    a["body"] = kept_paras
    a["takeaway"] = new_take
    a["extra"] = new_extra
    return True, removals, None


def _salvage_gate_failures(issue: dict, snap: dict | None) -> list[dict]:
    """P60 결정적 구제 패스. 수치 문장 제거(교차 인용 고정점) →
    DUP-001 요약 재충전 → DUP-002 중복 tip 제거 순서로 돈다.
    반환: 제거·되돌림 기록 목록(sidecar용). 멱등 — 두 번 돌려도 같다."""
    from validate import _issue_number_context

    report: list[dict] = []
    analyses = [a for a in _list(issue.get("analysis"))
                if isinstance(a, dict)]
    items = (snap or {}).get("items") or []
    by_core: dict[str, dict] = {}
    for it in items:
        if isinstance(it, dict) and it.get("url"):
            by_core.setdefault(url_core(str(it["url"])), it)

    if analyses and by_core:
        rolled_back: set[str] = set()
        # 교차 인용 연쇄: A에서 지운 문장이 B의 유일한 근거였으면 B의
        # 수치도 새로 근거를 잃는다. 허용 집합을 다시 계산해 더
        # 줄어들지 않을 때까지 반복한다(고정점).
        for _round in range(len(analyses) + 2):
            ctx = _issue_number_context(analyses, by_core)
            changed = False
            for a, (nums, _raw, matched, extra) in zip(analyses, ctx):
                if not matched:
                    continue
                aid = _text(a.get("id"))
                if aid in rolled_back:
                    continue
                allowed = set(nums) | set(extra)
                applied, removals, reason = _try_salvage_analysis(a, allowed)
                if applied:
                    changed = True
                    report.extend(removals)
                elif removals:
                    rolled_back.add(aid)
                    report.append({"id": aid, "field": "rollback",
                                   "reason": reason,
                                   "sentences": len(removals)})
            if not changed:
                break

    # DUP-001: headline과 거의 같은 summary는 누락으로 취급해 결정적
    # 충전으로 바꾼다. 수치 구제 뒤에 돌아야 나쁜 수치가 든 문장이
    # 요약으로 옮겨 타지 않는다. 충전 후보가 없으면 원본을 되돌린다.
    briefing = [b for b in _list(issue.get("briefing"))
                if isinstance(b, dict)]
    dup_cleared: list[tuple[dict, str]] = []
    for b in briefing:
        headline = _text(b.get("headline") or b.get("title"))
        summary = _text(b.get("summary"))
        if summary and _summary_is_dup(headline, summary):
            dup_cleared.append((b, summary))
            b["summary"] = ""
    if dup_cleared:
        _fill_missing_summaries(briefing, analyses)
        for b, orig in dup_cleared:
            headline = _text(b.get("headline") or b.get("title"))
            new = _text(b.get("summary"))
            if not new or _summary_is_dup(headline, new):
                b["summary"] = orig
                report.append({"id": _text(b.get("id")),
                               "field": "rollback",
                               "reason": "dup-summary-no-candidate"})
            else:
                report.append({"id": _text(b.get("id")),
                               "field": "summary", "sentence": orig,
                               "bad": ["DUP-001"]})

    # DUP-002: 제목과 본문이 거의 같은 tip은 뺀다. tip이 1개뿐이면
    # 지우지 않는다(최소 1개 요구) — 게이트가 판정한다.
    tips = [t for t in _list(issue.get("tips")) if isinstance(t, dict)]
    if len(tips) > 1:
        kept_tips = []
        for t in tips:
            title = _text(t.get("title"))
            body = _text(t.get("body"))
            if _summary_is_dup(title, body) and (
                    len(kept_tips) + (len(tips) - len(kept_tips) - 1) >= 1):
                report.append({"id": title[:40], "field": "tips",
                               "sentence": body, "bad": ["DUP-002"]})
                continue
            kept_tips.append(t)
        if kept_tips and len(kept_tips) < len(tips):
            issue["tips"] = kept_tips

    return report


def _write_salvage_sidecar(pipe: Path, date: str, attempt: int,
                           report: list) -> None:
    """P60: 구제·되돌림 기록을 남긴다. 구제가 일상적으로 일어나면
    프롬프트 품질이 떨어졌다는 신호라 추적할 수 있어야 한다."""
    try:
        path = pipe / f"{date}.salvage.attempt{attempt}.json"
        rep = {"date": date, "attempt": attempt, "records": report}
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        print(f"[draft] salvage sidecar written: {path}", flush=True)
    except Exception as e:
        print(f"[draft] salvage sidecar skipped: {e}", file=sys.stderr)


def skeleton(snap: dict) -> dict:
    date = snap["date"]
    ranked = rank_buckets(cluster(snap["items"]))
    # 선별 점수제 + 소스 쿼터. 메인(상한 7개)은 briefing+analysis, 나머지는 briefing만 (단신).
    main_buckets, rest_buckets = select_buckets(ranked)
    buckets = [(n, it) for n, it, _ in main_buckets] + [(n, it) for n, it, _ in rest_buckets]
    main_names = {n for n, _, _ in main_buckets}
    briefing = []
    analysis = []
    timeline = []
    keynums = []
    for i, (name, items) in enumerate(buckets[:9], start=1):
        top = items[0]
        hid = name.replace("_", "-")[:24]
        headline = top["title"].rstrip(".")
        briefing.append({"id": hid, "headline": headline, "summary": (top.get("summary") or headline)[:220]})
        if name not in main_names:
            continue  # 단신: briefing만, analysis 없음
        src = source_entry(top)
        if not src.get("url"):
            src["url"] = "https://example.com"
        analysis.append(
            {
                "id": hid,
                "title": f"{i}. {headline}",
                "bullets": [
                    f"출처 {top['source']} — 공개 시점 {top.get('published') or '미상'}.",
                    "교차검증 전입니다. 공식 페이지를 열어 수치를 다시 보면 됩니다.",
                    "실무 적용은 원문 조건을 확인한 뒤.",
                ],
                "body": [
                    (top.get("summary") or headline)[:400],
                    "이 항목은 수집 파이프라인이 만든 초안입니다. 편집장이 한국어 리드·시사점·출처를 채운 뒤 발행합니다.",
                ],
                "takeaway": "공식 발표문과 1차 매체 숫자를 맞춰 본 뒤에 내부 메모에 올리면 됩니다.",
                "tags": [name],
                "sources": [src],
            }
        )
        if top.get("published"):
            timeline.append({"t": str(top["published"])[5:16].replace("T", " "), "d": headline[:80]})
        if len(keynums) < 6:
            keynums.append({"val": str(len(items)), "lab": name, "sub": "수집 묶음 크기"})
    if len(briefing) < 4:
        raise SystemExit("not enough clustered items to draft a skeleton")
    return {
        "date": date,
        "title": " · ".join(" ".join(b["headline"].split()[:3]) for b in briefing[:3]),
        "heroline": briefing[0]["headline"][:48],
        "dek": "수집 파이프라인 초안입니다. 교차검증 후 본문을 채우면 됩니다.",
        "tag": buckets[0][0],
        "briefMin": 3,
        "readMin": 12,
        "briefing": briefing,
        "keywords": [b[0] for b in buckets[:5]],
        "mainEvent": briefing[0]["headline"],
        "keynums": keynums[:8] or [{"val": str(snap["count"]), "lab": "수집 항목", "sub": "RSS+HN"}],
        # P57: 버킷 순서가 아니라 시간순으로 (skeleton도 같은 규칙).
        "timeline": _sort_timeline(
            timeline or [{"t": "00:00", "d": "수집"}], date)[:8],
        "intro": "이 파일은 자동 초안입니다. 공식 문서 숫자와 출처 URL을 채운 뒤 발행합니다.",
        "analysis": analysis,
        "mood": {
            "shift": "새 모델·정책이 같은 날에 겹치면 기본값이 바뀝니다.",
            "grow": "공개된 벤치·도입 지표는 비교 축을 하나 더 줍니다.",
            "caution": "수집 초안은 교차검증 전입니다.",
            "heat": "순위 뒤집기와 안전 논쟁은 과열 구간입니다.",
        },
        "tips": [
            {
                "title": "초안 숫자는 공식 페이지에서 다시 봅니다",
                "body": "RSS 요약은 잘립니다. 모델명·점수·일자는 회사 발표문을 연 뒤에 적으면 됩니다.",
                "via": "",
            }
        ],
        "method": "수치는 각 회사의 발표 화면과 공식 문서, 주요 매체 보도에서 가져왔습니다. 자체 측정 벤치마크와 개인 사용량 화면의 값은 본문에 그 사실을 함께 적었으며, 이 리포트는 외부 독립 검증 전입니다.",
        "draft": True,
    }


# P26b: attempt별 LLM 타임아웃 (초). 보너스 attempt(4차)는 120초로 짧게
# 잡고 저노력 재시도도 하지 않는다 — 이미 추가 기회라 1회만 시도해
# 30분 스텝 예산을 지킨다. 현실적 최악(전 attempt 타임아웃):
# (300+150)+(240+120)+(180+90) + 보너스 120 + 대기 30 ≈ 1,230초.
# 단, 병리적 최악(매 attempt 타임아웃 직전 성공 + JSON·요약 수리 2종
# 최대 소모 + 검증 실패 4연속)은 약 1,950초로 30분 예산을 넘을 수
# 있다 — 재리뷰에서 확인된 관찰 사항으로, 현실 경로에서는 도달하지
# 않는다. 수리 호출은 attempt당 최대 2회, 각 min(_to, 120)초.
# P38: 최종 attempt에 본문 수리(_repair_short_bodies) 1회가 더해진다 —
# 현실적 최악은 약 1,350초로 여전히 예산 안이고, 병리적 최악은 기존과
# 같은 성격의 관찰 사항으로 남는다 (수리 호출도 min(_to, 120)초 상한).
# P47: 본문 수리가 최대 2회전으로 늘었다 (2회전은 1회전 뒤에도 미달이
# 남을 때만, 호출 실패 시에는 안 돈다).
# 2단계 개편: 본문 수리가 모든 attempt에서 돈다 (1~2차 1회전, 최종
# 2회전, 호출당 90초 상한). 현실적 최악은 초안 LLM
# (300+150)+(240+120)+(180+90)=1,080초 + 본문 수리 90+90+180=360초
# + 대기 20초 ≈ 1,460초로 30분(1,800초) 스텝 예산 안이다. 보너스
# attempt(초안 120 + 수리 180)와 선택 단계(후보 2개 × 요약 60 +
# 수리 180 = 480초)까지 겹치는 병리적 최악은 예산을 넘을 수 있어,
# run.py가 심는 마감 시각(FIV_PIPELINE_DEADLINE_EPOCH, 시작+1,500초)
# 가드가 수리 회전을 건너뛰어 상한을 지킨다. JSON·요약 수리까지
# 전부 최대 소모하는 병리적 최악은 기존 관찰 사항과 같은 성격이다.
_ATTEMPT_TIMEOUTS = {1: 300, 2: 240, 3: 180, 4: 120}


def _should_retry_timeout(attempt: int) -> bool:
    """타임아웃 후 저노력 재시도를 할 attempt인가. 보너스 attempt(4차)는
    추가 기회라 재시도 없이 1회만 시도한다."""
    return attempt <= 3


def _attach_must_cover_sources(issue: dict, snap: dict) -> list[str]:
    """P40: 최종 attempt 전용 — MUST-COVER 이야기의 분석이 있는데 출처가
    비어 호 전체가 죽는 경우, 그 이야기의 아이템을 결정적으로 붙인다.

    실측 (2026-11-28 attempt 3): boston-scientific-breach 분석은 있었지만
    sources가 0개여서 SOURCES-MISSING과 MUST-COVER가 동시에 걸렸다.
    attach_sources의 P18 빈 출처 복구는 본문-제목 토큰 겹침 ≥2가 조건인데,
    한글 음차 본문("보스턴 사이언티픽")은 영문 제목 토큰과 겹침이 0이라
    복구가 닿지 않았다. cluster가 확정한 이야기 소속은 본문 표기와 무관한
    결정적 근거이므로, 최종 attempt에서만 아래가 모두 성립할 때 붙인다:
    (a) 커버 안 된 must-cover 이야기 (validate와 같은 판정)
    (b) 출처가 빈 분석
    (c) 분석 id 토큰과 이야기 제목 토큰이 2개 이상 겹치고, 그 겹침이
        후보 중 유일하게 가장 큼 (동점이면 건드리지 않는다)
    붙이는 출처는 게이트가 요구하는 바로 그 이야기의 아이템뿐이며, 게이트
    (must_cover_findings·SOURCES-MISSING)는 그대로 둬 수리본을 다시 판정
    받게 한다. 분석 자체가 없는 이야기는 만들지 않는다 (설계 문서 참조:
    hidden_files/p40-must-cover-design.md)."""
    items = (snap or {}).get("items") or []
    if not items:
        return []
    stories = must_cover_findings(issue, items)
    if not stories:
        return []
    by_core = {url_core(str(it.get("url") or "")): it
               for it in items if it.get("url")}
    fixed: list[str] = []
    for st in stories:
        story_items = [by_core[url_core(u)] for u in st["urls"]
                       if url_core(u) in by_core]
        if not story_items:
            continue
        stoks = _story_tokens(st["title"])
        cands = []
        for a in _list(issue.get("analysis")):
            if not isinstance(a, dict) or a.get("sources"):
                continue
            cands.append((len(_id_tokens(a.get("id")) & stoks), a))
        cands.sort(key=lambda x: -x[0])
        if not cands or cands[0][0] < 2:
            continue
        if len(cands) > 1 and cands[1][0] >= cands[0][0]:
            continue  # 유일한 최강 일치가 아니면 건드리지 않는다
        a = cands[0][1]
        # 도메인 쿼터(QUOTA-001) 배려: 지금 호에서 적게 쓰인 도메인부터,
        # 가능하면 서로 다른 도메인으로 최대 2개.
        dom_count: dict[str, int] = {}
        for x in _list(issue.get("analysis")):
            if isinstance(x, dict):
                for s in x.get("sources") or []:
                    if isinstance(s, dict):
                        d = extract_domain(str(
                            s.get("origin_url") or s.get("url") or ""))
                        if d:
                            dom_count[d] = dom_count.get(d, 0) + 1

        def _dom(it: dict) -> str:
            return extract_domain(str(it.get("origin_url")
                                      or it.get("url") or ""))

        ordered = sorted(story_items, key=lambda it: dom_count.get(_dom(it), 0))
        picked: list[dict] = []
        seen_dom: set[str] = set()
        for it in ordered:
            if len(picked) >= 2:
                break
            d = _dom(it)
            if d in seen_dom and len(ordered) > len(picked) + 1:
                continue
            seen_dom.add(d)
            picked.append(it)
        a["sources"] = [source_entry(it) for it in picked]
        fixed.append(_text(a.get("id")))
        print(f"[draft] must-cover source attach: '{a.get('id')}' <- "
              f"{[str(it.get('title') or '')[:40] for it in picked]}")
    return fixed


def _drop_ungrounded_extra(issue: dict, snap: dict) -> list[str]:
    """P59: 미근거 수치가 든 extra(그 밖에)를 통째로 비운다.

    extra는 프롬프트상 해당 항목 sources에 있는 소식만 쓰는 칸인데,
    2026-12-23호 attempt 1은 extra에 인용 출처에 없는 Guitar Center
    유출 "400만 명"을 써서 hard 게이트가 그 수치 하나뿐인 채로
    막혔다. 최고 attempt 수리 단계 전용 결정적 수리로, validate와
    같은 허용 집합(_issue_number_context — 교차 인용 포함)으로
    판정해 extra에만 미근거 수치가 있으면 extra를 비운다.
    본문·불릿·시사점의 수치는 건드리지 않는다 — 핵심 수치를 지우면
    제목·브리핑과 어긋나 이야기가 무너지므로 그쪽은 게이트가
    계속 막는 편이 낫다. 비운 analysis id 목록을 돌려준다."""
    analyses = [a for a in _list(issue.get("analysis"))
                if isinstance(a, dict)]
    if not any(_text(a.get("extra")) for a in analyses):
        return []
    by_url: dict[str, dict] = {}
    for it in (snap or {}).get("items") or []:
        if isinstance(it, dict) and it.get("url"):
            by_url.setdefault(url_core(str(it["url"])), it)
    if not by_url:
        return []
    from validate import _canon_num, _issue_number_context
    dropped: list[str] = []
    contexts = _issue_number_context(analyses, by_url)
    for a, (nums, _raw, matched, extra_allowed) in zip(analyses, contexts):
        extra = _text(a.get("extra"))
        if not extra or not matched:
            continue
        allowed = set(nums) | set(extra_allowed or set())
        bad = {_canon_num(m.group(0))
               for m in NUM_RE.finditer(normalize_num_text(extra))}
        if bad - allowed:
            a["extra"] = ""
            dropped.append(_text(a.get("id")))
            print(f"[draft] ungrounded extra dropped: {a.get('id')}")
    return dropped


def _repair_existing_issue(issue: dict, snap: dict, chat_fn,
                           *, summary_chat_fn=None) -> dict:
    """P46: 최고 attempt 선택 단계 전용 — 이미 만들어진 초안에 남은
    요약 및 기존 최종 attempt 수리를 적용한다. 순서는 남은 briefing 요약
    수리(P42, 전용 콜백이 있을 때만) → keynums 결정적 수리(P44 — normalize 내부에서 도는 것과 같은
    함수) → MUST-COVER 출처 부착(P40) → 본문 수리(P38, chat_fn이 있을
    때만). normalize를 다시 태우지 않는 이유: 이미 정규화된 초안에
    불릿 병합·요약 검사를 재적용하면 멱등성이 보장되지 않는다. 수리는
    전부 독립 함수라 재적용이 안전하고, 게이트는 건드리지
    않는다 — 수리본은 run.py가 validate로 다시 판정한다."""
    summary_before = _missing_summary_ids(issue)
    if summary_before and summary_chat_fn is not None:
        _repair_missing_summaries(issue, snap, summary_chat_fn, max_rounds=2)
    if _missing_summary_ids(issue):
        _fill_missing_summaries(_list(issue.get("briefing")),
                                _list(issue.get("analysis")))
    summary_still = _missing_summary_ids(issue)
    attached = _attach_must_cover_sources(issue, snap)
    # P60: 수치·중복 구제를 keynums 수리보다 먼저 — 본문에서 빠진
    # 수치와 끊긴 keynums 연결을 뒤의 수리가 다시 맞춘다.
    salvage_report = _salvage_gate_failures(issue, snap)
    kn_before = len(issue.get("keynums") or [])
    issue["keynums"] = _repair_keynums(
        issue.get("keynums") or [], _list(issue.get("analysis")), snap,
        max_per_analysis=3)
    # P59: 출처 부착 뒤에 판정해야 새로 붙은 출처의 수치까지 허용
    # 집합에 들어간다.
    extra_dropped = _drop_ungrounded_extra(issue, snap)
    # P60 구제가 먼저 extra 문장을 걷어낸 경우도 같은 기록으로 합친다.
    for r in salvage_report:
        if r.get("field") == "extra" and r.get("id") not in extra_dropped:
            extra_dropped.append(r["id"])
    body_fixed = 0
    body_report: list = []
    if chat_fn is not None:
        body_fixed = _repair_short_bodies(issue, snap, chat_fn,
                                          report_out=body_report)
    # P56: 불릿 병합은 본문 수리 뒤 최후 수단 — 수리가 성공한 분석에
    # 불릿 문장이 반복되지 않게 하고, 수리 실패·LLM 부재 시에만
    # 600자 미만 분석을 결정적으로 구제한다.
    _merge_bullets_last_resort(issue)
    return {"keynums": f"{kn_before}->{len(issue.get('keynums') or [])}",
            "must_cover_attached": attached,
            "extra_dropped": extra_dropped, "body_fixed": body_fixed,
            "body_report": body_report, "salvage_report": salvage_report,
            "summary_before": summary_before, "summary_still": summary_still}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collected", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--repair-from", type=Path,
                    help="P46: 새 초안을 만들지 않고 기존 초안 파일에 최종 "
                         "수리(P42·P44·P40·P38)만 적용한다 (run.py의 최고 "
                         "attempt 선택 단계 전용)")
    ap.add_argument("--provider", choices=["xai", "glm", "openai"])
    ap.add_argument("--force-skeleton", action="store_true")
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--attempt", type=int, default=1)
    ap.add_argument("--attempts-total", type=int, default=3,
                    help="P27: 재시도 총 횟수. attempt가 총 횟수에 도달하면 "
                         "최종 attempt로 보고 본문 수리 뒤 불릿 병합 최후 수단을 적용한다 (P56).")
    ap.add_argument("--feedback", type=Path, help="P9: 직전 attempt의 validate 에러 sidecar (피드백 주입용)")
    args = ap.parse_args()
    snap = json.loads(args.collected.read_text(encoding="utf-8"))
    out = args.out or (ISSUES / f"{snap['date']}.json")
    pipe = args.collected.parent

    creds = None if args.force_skeleton else pick_key(args.provider)
    if args.llm and not creds:
        print("no API key (GLM_API_KEY / XAI_API_KEY / OPENAI_API_KEY)", file=sys.stderr)
        return 2

    if args.repair_from:
        # P46: 최고 attempt 선택 단계 — 새 초안을 만들지 않고 스냅샷
        # 초안에 목표 수리만 적용해 --out으로 쓴다. 요약·본문 수리는
        # LLM이 있을 때만 돌고, 없으면 결정적 수리(P44·P40)만 적용한다.
        issue = json.loads(args.repair_from.read_text(encoding="utf-8"))
        _chat_fn = None
        _summary_chat_fn = None
        if creds:
            _rname, _rkey, _rurl, _rmodel = creds
            _env_to = os.environ.get("LLM_TIMEOUT")
            _rto = int(_env_to) if _env_to else _ATTEMPT_TIMEOUTS.get(
                args.attempt, 180)
            _chat_fn = lambda user: chat(
                _rurl, _rkey, _rmodel, user, system=REPAIR_BODY_PROMPT,
                temperature=args.temperature, timeout=BODY_REPAIR_TIMEOUT)
            # 기존 선택 단계 시간 예산에 최대 60초만 추가한다. 두 요약
            # 회전은 이 예산을 공유한다.
            _summary_chat_fn = _bounded_summary_chat(
                lambda user, timeout: chat(
                    _rurl, _rkey, _rmodel, user, system=REPAIR_PROMPT,
                    temperature=args.temperature, timeout=timeout),
                min(_rto, 60))
        _applied = _repair_existing_issue(issue, snap, _chat_fn,
                                          summary_chat_fn=_summary_chat_fn)
        if _applied["summary_still"]:
            _write_summary_repair_sidecar(
                pipe, snap["date"], args.attempt,
                _applied["summary_before"], _applied["summary_still"],
                selection=True)
        print(f"[draft] repair-from {args.repair_from.name}: "
              f"keynums={_applied['keynums']} "
              f"must_cover={_applied['must_cover_attached']} "
              f"extra_dropped={_applied.get('extra_dropped')} "
              f"body_fixed={_applied['body_fixed']} "
              f"summary_remaining={len(_applied['summary_still'])}")
        if _applied.get("body_report"):
            _write_body_repair_sidecar(pipe, snap["date"], args.attempt,
                                       _applied["body_report"])
        if _applied.get("salvage_report"):
            _write_salvage_sidecar(pipe, snap["date"], args.attempt,
                                   _applied["salvage_report"])
        issue["date"] = snap["date"]
        issue["draft"] = True
    elif creds:
        name, key, url, model = creds
        ranked = rank_buckets(cluster(snap["items"]))
        # P4: 프로덕션 LLM 경로에도 select_buckets 배선 (도메인 다양성 확보).
        # 기존에는 skeleton() 폴백에서만 호출되어 LLM 경로에서는 선별이 동작하지 않았다.
        main_buckets, rest_buckets = select_buckets(ranked)
        buckets = [(t, items) for t, items, _s in main_buckets + rest_buckets]
        dt = datetime.strptime(snap["date"], "%Y-%m-%d")
        weekday_ko = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"][dt.weekday()]
        date_ko = f"{dt.month}월 {dt.day}일 {weekday_ko}"

        def _published_ko(pub: str | None) -> str | None:
            # "2026-10-10T20:30+09:00" (KST) → "10/10 20:30". LLM이 타임존 계산을 하지 않게 미리 변환.
            if not pub:
                return None
            m = re.match(r"^\d{4}-(\d{2})-(\d{2})T(\d{2}):(\d{2})", str(pub))
            if not m:
                return None
            return f"{m.group(1)}/{m.group(2)} {m.group(3)}:{m.group(4)}"

        # P10: 결정적 소스 조립용 테이블. attach_sources가 LLM이 쓴 URL을
        # 이 테이블에서 역조회해 canonical URL로 재조립한다 (환각 URL 차단).
        # payload에는 LLM이 복사하기 쉬운 URL을 그대로 노출한다
        # (ref 번호 방식은 LLM이 sources를 생략하는 회귀를 일으켜 폐기).
        ref_table = _ref_table(snap)

        def _item_payload(it: dict, coverage: int = 1) -> dict:
            # P1 (Codex): 후보는 420자 전체 summary에서 추출 (180자 잘림 전에).
            # LLM에게는 180자만 보여주지만 쓸 수 있는 숫자는 전체에서 뽑는다.
            full_summary = it.get("summary") or ""
            # P23 (5차 평가 P5): 재료 확장 — 180자 절단은 600자 본문의 재료가
            # 되지 않는다. 450자로 넓혀 배경·측정 조건까지 LLM에 넘긴다.
            summary = full_summary[:450]
            p = {
                "title": it["title"],
                "url": it.get("url"),
                "source": it["source"],
                "summary": summary,
                "published": it.get("published"),
                "published_ko": _published_ko(it.get("published")),
                # P0: LLM이 쓸 수 있는 수치 후보 — 검증기 numbers 정규식을 통과한 것만.
                "number_mentions": number_mentions(full_summary),
            }
            # P16: 교차보도 신호 — 같은 이야기를 다룬 매체 수. 2 이상일 때만 싣는다.
            if coverage >= 2:
                p["coverage"] = coverage
            return p

        payload = {
            "date": snap["date"],
            "date_ko": date_ko,
            # P4: analysis는 main_topics의 토픽(briefing id)과 1:1로만 작성.
            # main이 먼저 오도록 buckets도 main+rest 순으로 정렬됨.
            "main_topics": [topic for topic, _items, _s in main_buckets],
            # P17: 톱뉴스 강제 편입 목록. validate의 MUST-COVER 게이트와
            # 같은 함수(cluster.must_cover_stories)로 계산한다.
            "must_cover": must_cover_payload(snap["items"], _item_payload),
            "buckets": [
                {
                    "topic": topic,
                    "n": len(items),
                    "items": [_item_payload(it, cov)
                              for it, cov in payload_items(items)],
                }
                for topic, items in buckets[:10]
            ],
        }
        print(f"drafting provider={name} model={model} buckets={len(payload['buckets'])} temp={args.temperature}", flush=True)
        # P7: attempt별 타임아웃 단축 — 3회가 20분 step 안에 들어가도록.
        # 1차 300s, 2차 240s, 3차 180s, 보너스 4차 120s (_ATTEMPT_TIMEOUTS).
        # LLM_TIMEOUT 환경변수가 설정되면 그것을 우선 사용.
        _env_to = os.environ.get("LLM_TIMEOUT")
        _to = int(_env_to) if _env_to else _ATTEMPT_TIMEOUTS.get(args.attempt, 180)
        # P9: 직전 시도의 검증 에러를 user 메시지 맨 끝(payload JSON 뒤)에 피드백으로 주입.
        # 차단 수치는 넣지 않고 허용 목록만 제시 (역설적 앵커 방지).
        user_text = json.dumps(payload, ensure_ascii=False)
        if args.feedback:
            fb = render_feedback(args.feedback)
            if fb:
                user_text += "\n" + fb
                print(f"[draft] feedback injected from {args.feedback}", flush=True)
        try:
            raw = chat(url, key, model, user_text, temperature=args.temperature, timeout=_to)
        except TimeoutError as e:
            # P26b: 보너스 attempt(4차)는 재시도 없이 1회만 시도한다 —
            # 30분 스텝 예산을 지키기 위해서이다.
            if not _should_retry_timeout(args.attempt):
                print(f"{e}; no retry on bonus attempt", flush=True)
                return 5
            print(f"{e}; retrying with reasoning_effort=low", flush=True)
            try:
                # P18: 재시도 타임아웃은 절반 — 3 attempt 최악 합산이 step
                # 제한을 넘지 않게. 재시도까지 실패하면 traceback 대신
                # 명시 코드로 종료해 run.py의 다음 attempt가 이어받는다
                # (2026-10-27 실측: 재시도 타임아웃이 rc=1 크래시로 죽음).
                raw = chat(url, key, model, user_text, effort="low",
                           temperature=args.temperature,
                           timeout=max(60, _to // 2))
            except TimeoutError as e2:
                print(f"[draft] LLM timed out twice: {e2}", file=sys.stderr)
                return 5
        # 디버깅용: 원시 LLM 응답 저장 (시도별 분리, 잘림 vs 나쁜 샘플 구분)
        try:
            raw_path = pipe / f"{snap['date']}.raw-llm.attempt{args.attempt}.txt"
            raw_path.write_text(raw, encoding="utf-8")
        except Exception:
            pass
        # P26: JSON 파싱 실패 시 같은 attempt 내 재수리 — extract_json이
        # 죽으면 attempt가 rc=1 크래시로 통째로 소모됐다. 수리 호출 1회로
        # 원본 JSON만 고쳐 다시 파싱하고, 수리도 실패하면 sidecar를 남겨
        # 다음 attempt의 피드백에 포함시킨다 (rc=4, 스키마 에러와 동일 경로).
        issue, _json_err = _parse_or_repair_json(
            raw,
            lambda user: chat(url, key, model, user,
                              system=REPAIR_JSON_PROMPT,
                              temperature=args.temperature,
                              timeout=min(_to, 120)),
        )
        if issue is None:
            _write_schema_sidecar(pipe, snap["date"], args.attempt,
                                  f"JSON 파싱 실패: {_json_err}")
            return 4
        issue["date"] = snap["date"]
        # P27/P56: 최종 attempt 여부 — 수리 뒤 불릿 병합 최후 수단 판단에 쓴다.
        _final = args.attempt >= args.attempts_total
        try:
            issue = normalize(issue, snap, final_attempt=_final,
                                  attempt=args.attempt)
        except SchemaError as e:
            # P18: summary 누락은 통째 생략 샘플이 반복되는 패턴이라
            # attempt를 버리기 전에 누락만 수리한다. 부분 성공했을 때만
            # 남은 id로 한 번 더 요청하며 두 호출은 기존 시간 예산을 공유한다.
            proceed = False
            if "summary" in str(e):
                _missing_before = _missing_summary_ids(issue)
                repaired = _repair_missing_summaries(
                    issue, snap,
                    _bounded_summary_chat(
                        lambda user, timeout: chat(url, key, model, user,
                                                  system=REPAIR_PROMPT,
                                                  temperature=args.temperature,
                                                  timeout=timeout),
                        min(_to, 120)),
                    max_rounds=2)
                if repaired:
                    try:
                        issue = normalize(issue, snap, final_attempt=_final,
                                  attempt=args.attempt)
                        proceed = True
                    except SchemaError as e2:
                        e = e2
                if not proceed and "summary" in str(e):
                    # P42: fail-soft — 수리 호출이 깨졌거나 일부만 성공해도
                    # attempt를 rc=4로 통째로 버리지 않는다 (2026-11-28호
                    # attempt 2: 수리 7/8 성공인데 스키마 실패로 소모).
                    # 채워진 summary는 근거 기반 LLM 값이라 유지하고, 남은
                    # 누락은 합성 없이 빈 값으로 normalize를 통과시킨 뒤
                    # validate의 hard 게이트가 판정하게 한다. 다른 게이트
                    # 결과까지 sidecar에 남아 다음 attempt 피드백이
                    # 풍부해지고, 누락이 남은 한 validate가 실패시키므로
                    # 빈 summary가 발행되는 경로는 없다. 수리 실패 사실은
                    # 로그와 전용 sidecar에 남긴다.
                    _still = _missing_summary_ids(issue)
                    print(f"[draft] summary repair incomplete: "
                          f"{len(_missing_before) - len(_still)}/"
                          f"{len(_missing_before)} fixed; fail-soft "
                          f"proceeding with {len(_still)} missing "
                          f"({', '.join(_still)}) — validate will judge",
                          file=sys.stderr)
                    _write_summary_repair_sidecar(
                        pipe, snap["date"], args.attempt,
                        _missing_before, _still)
                    try:
                        issue = normalize(issue, snap, final_attempt=_final,
                                          allow_missing_summary=True,
                                          attempt=args.attempt)
                        proceed = True
                    except SchemaError as e3:
                        e = e3
            if not proceed:
                # P10 (Gemini안): 합성 대신 명시적 스키마 에러 → sidecar로 남겨
                # 다음 attempt의 피드백에 포함시킨다.
                print(f"schema error: {e}", file=sys.stderr)
                _write_schema_sidecar(pipe, snap["date"], args.attempt, str(e))
                return 4
        issue["date"] = snap["date"]
        # P31: 영어 규모 단위 환산 (결정적 후처리 — validate 전에 적용해
        # 수치 게이트가 환산된 표기로 대조하게 한다. 크기는 보존된다.)
        issue = convert_issue_units(issue)
        issue = attach_sources(issue, snap, ref_table=ref_table)
        # P40: 최종 attempt 전용 — MUST-COVER 이야기의 분석이 있는데 출처가
        # 비어 있으면 그 이야기의 아이템을 결정적으로 붙인다 (본문 수리의
        # 근거 확보보다 먼저). 게이트는 그대로 둔다.
        if _final:
            _attach_must_cover_sources(issue, snap)
        # P60: 근거 없는 수치 문장·중복 게이트의 결정적 구제. 출처
        # 부착 뒤(허용 집합 확정) 본문 수리 전(길이 재충전)에 돈다.
        _salvage_report = _salvage_gate_failures(issue, snap)
        if _salvage_report:
            _applied_n = sum(1 for r in _salvage_report
                             if r.get("field") != "rollback")
            print(f"[draft] salvage: {_applied_n} applied, "
                  f"{len(_salvage_report) - _applied_n} rolled back")
            _write_salvage_sidecar(pipe, snap["date"], args.attempt,
                                   _salvage_report)
        # 본문 수리는 모든 attempt에서 돈다 (2단계 개편). 재시도가 전면
        # 재작성이라 잘 나온 분석까지 흔들리는 구조를 줄이려면, 짧은
        # 본문을 그 attempt 안에서 덧붙이기로 채워 다음 재작성의 재료
        # 자체를 없애야 한다. attempt 1~2는 1회전, 최종은 최대 2회전.
        # 호출 타임아웃은 90초로 묶고, 마감 가드가 스텝 예산을 지킨다.
        # 게이트 자체는 건드리지 않고, validate가 수리본을 그대로 판정한다.
        _body_report: list = []
        _repair_short_bodies(
            issue, snap,
            lambda user: chat(url, key, model, user,
                              system=REPAIR_BODY_PROMPT,
                              temperature=args.temperature,
                              timeout=BODY_REPAIR_TIMEOUT),
            report_out=_body_report,
            max_rounds=2 if _final else 1)
        if _body_report:
            _write_body_repair_sidecar(pipe, snap["date"], args.attempt,
                                       _body_report)
        # P56: 최종 attempt에서만, 본문 수리 뒤에도 600자 미만인
        # 분석을 불릿 병합으로 구제한다. 중간 attempt는 병합 없이
        # validate 피드백으로 다음 재작성에 넘긴다.
        if _final:
            _merged = _merge_bullets_last_resort(issue)
            if _merged:
                print(f"[draft] bullet merge last resort: {_merged} analysis")
        issue["draft"] = True
    else:
        print("no API key — writing skeleton for the editor")
        issue = skeleton(snap)

    if published_lock(out):
        sidecar = ROOT / "content" / "pipeline" / f"{snap['date']}.draft.json"
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        print(f"keeping published {out.name}; writing sidecar {sidecar}")
        out = sidecar

    # P13: 같은 날짜 재발행이면 이전 발행본의 등록 이미지를 이관한다.
    # published_lock은 draft 없는(손으로 고친) 호만 지켜 주고, imggen이
    # 이미지를 등록한 draft 호는 재실행 때 그대로 덮어써져 이미지가 사라졌다.
    if out.name == f"{snap['date']}.json" and out.exists():
        try:
            _prev_issue = json.loads(out.read_text(encoding="utf-8"))
            _moved = preserve_images(issue, _prev_issue, ROOT / "public")
            if _moved:
                print(f"[draft] preserved {_moved} registered image(s) from previous {out.name}")
        except Exception as e:  # 이미지 이관 실패가 발행을 막으면 안 됨 (fail-soft)
            print(f"[draft] image preservation skipped: {e}", file=sys.stderr)

    # P17: 디스크 파일 기반 복원 — 이전 JSON에서 한 번 탈락한 이미지는
    # preserve_images로 돌아오지 못하므로, 파일·메타가 남아 있는 한
    # 재발행 때마다 다시 붙인다. 파일이 있으면 무조건 살아남는 구조.
    if out.name == f"{snap['date']}.json":
        try:
            _restored = restore_images_from_disk(issue, snap["date"], ROOT)
            if _restored:
                print(f"[draft] restored {_restored} image(s) from disk for {snap['date']}")
        except Exception as e:  # fail-soft
            print(f"[draft] disk image restore skipped: {e}", file=sys.stderr)

    bag = check(issue)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if bag:
        print(f"wrote {out} with {len(bag)} schema warnings (editor must fix before publish):")
        for line in bag[:20]:
            print("  -", line)
        return 0 if issue.get("analysis") and issue.get("briefing") else 1
    print(f"wrote {out}")
    return 0


# P20: 순환 import 순서. validate.py가 모듈 상단에서 draft의 NUM_RE를
# import하는데, draft가 파일 상단에서 validate를 import하면 draft를 먼저
# 불러온 쪽(테스트 등)에서 validate의 draft import가 미초기화 모듈에
# 닿아 ImportError가 나고 fallback(복합수 전개 없음)이 쓰인다. draft는
# validate 이름을 함수 안에서만 쓰므로, 이 import를 파일 끝으로 옮겨
# NUM_RE·normalize_num_text 정의가 먼저 끝나게 한다.
from validate import (KINDS, check, url_core, extract_domain,
                      must_cover_findings, keynums_semantic_findings,
                      keynums_link_findings, _normalize_sim, _overlap)


if __name__ == "__main__":
    sys.exit(main())
