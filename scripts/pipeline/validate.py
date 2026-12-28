#!/usr/bin/env python3
"""Validate an issue JSON against the local schema (no extra deps)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URI_RE = re.compile(r"^https?://")
KINDS = {"hot", "talk", "rt", "doc", "news"}
KST = timezone(timedelta(hours=9))

# P31: 영어 규모 단위 잔존 탐지 (UNIT-EN 피드백용). 발행 차단이 아니라
# 재시도 피드백에만 쓴다. 범위는 단어형(billion 등)과 $형으로 한정한다 —
# bare B/M("120B")은 수치 슬롯이 인정하는 표면이라(P9 픽스처와 충돌)
# 피드백 대상에서 빼고, draft의 결정적 환산이 처리하게 둔다.
_EN_UNIT_RESIDUE_RE = re.compile(
    r"\$\s*\d[\d,]*(?:\.\d+)?\s*(?:trillions?|billions?|millions?|thousands?|[TtBbMmKk])"
    r"|\d[\d,]*(?:\.\d+)?\s*(?:trillions?|billions?|millions?|thousands?)",
    re.IGNORECASE,
)

# --- P0: 출력 정리 검사 (TPL/ID/DUP/VIA/RND) ---
_BLOCKLIST_PATH = Path(__file__).resolve().parent / "template_blocklist.txt"
_TPL_PHRASES: list[str] = [
    l.strip() for l in _BLOCKLIST_PATH.read_text(encoding="utf-8").splitlines()
    if l.strip() and not l.strip().startswith("#")
] if _BLOCKLIST_PATH.exists() else []

# 조사 제거용 (최장 일치 우선)
_PARTICLES = sorted(
    ["에서", "으로", "로", "은", "는", "이", "가", "을", "를", "의", "에", "와", "과", "도"],
    key=len, reverse=True,
)
_PUNCT_RE = re.compile(r"[^\w\s가-힣]", re.UNICODE)
_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)+$")


def _normalize_sim(s: str) -> str:
    """유사도 비교용 정규화: 소문자 → 구두점 제거 → 토큰 끝 조사 제거 → 공백 없이 결합."""
    s = s.lower()
    s = _PUNCT_RE.sub(" ", s)
    out: list[str] = []
    for tok in s.split():
        for p in _PARTICLES:
            if len(tok) > len(p) + 1 and tok.endswith(p):
                tok = tok[: -len(p)]
                break
        out.append(tok)
    return "".join(out)


def _bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _overlap(a: str, b: str) -> float:
    """overlap coefficient = |A∩B| / min(|A|,|B|) — 포함 관계 탐지용."""
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


def _jaccard(a: str, b: str) -> float:
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


_SENT1_FRAMES = [
    (re.compile(r"것이\s*이번\s*(.+?)\s*의\s*(?:의미|영향|시사점|가치|효과)\s*입니다"), "것이이번□의의미입니다"),
]
_SENT2_FRAMES = [
    (re.compile(r"[가-힣]+\s*보\s*면\s*됩?니다\s*$"), "□보면됩니다"),
]


def _takeaway_skeleton(tw: str) -> str:
    sents = [s.strip() for s in re.split(r"[.!?\n]+", tw) if s.strip()]
    if len(sents) < 2:
        return ""
    sk1 = next((tpl for pat, tpl in _SENT1_FRAMES if pat.search(sents[0])), "")
    if not sk1:
        return ""
    sk2 = next((tpl for pat, tpl in _SENT2_FRAMES if pat.search(sents[1])), "")
    if not sk2:
        return ""
    return sk1 + "‖" + sk2


def check_takeaway_template(issue: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    by_skel = {}
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        tw = str(a.get("takeaway") or "").strip()
        if not tw:
            continue
        skel = _takeaway_skeleton(tw)
        if skel:
            by_skel.setdefault(skel, []).append(i)
    for skel, idxs in sorted(by_skel.items()):
        if len(idxs) >= 3:
            errors.append(f"TAKEAWAY-TPL: 시사점 {len(idxs)}개가 같은 뼈대({skel}) — 구조적 템플릿 반복 의심")
        elif len(idxs) == 2:
            warnings.append(f"TAKEAWAY-TPL: 시사점 2개가 같은 뼈대({skel}) — 템플릿 반복 주의")
    return errors, warnings


def check_p0(
    issue: dict, prev: dict | None
) -> tuple[list[str], list[str]]:
    """P0 출력 정리 게이트. (errors, warnings) — errors는 발행 차단."""
    errors: list[str] = []
    warnings: list[str] = []

    briefing = issue.get("briefing") or []
    analysis = issue.get("analysis") or []
    tips = issue.get("tips") or []

    # 내부 ID 레지스트리: 이번 호 + 이전 호 briefing ID
    id_reg: set[str] = set()
    for b in briefing:
        if isinstance(b, dict) and b.get("id"):
            id_reg.add(str(b["id"]))
    if prev:
        for b in prev.get("briefing") or []:
            if isinstance(b, dict) and b.get("id"):
                id_reg.add(str(b["id"]))

    def is_internal_id(v: str) -> bool:
        return bool(v) and v in id_reg

    # TPL-001: 시사점·본문에 템플릿 문구
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        text = str(a.get("takeaway") or "") + " " + " ".join(a.get("body") or [])
        for ph in _TPL_PHRASES:
            if ph and ph in text:
                errors.append(f"TPL-001 analysis[{i}].takeaway/body: 템플릿 문구 '{ph[:30]}'")
                break

    # ID-001: mainEvent에 내부 ID (slug 패턴도 error로 승격)
    me = str(issue.get("mainEvent") or "")
    if is_internal_id(me):
        errors.append(f"ID-001 mainEvent: 내부 ID '{me}' 노출")
    elif me and _SLUG_RE.match(me):
        errors.append(f"ID-001 mainEvent: slug 패턴 '{me}' (내부 ID 의심)")

    # DUP-001: briefing summary ≒ headline
    for i, b in enumerate(briefing):
        if not isinstance(b, dict):
            continue
        h, s = str(b.get("headline") or ""), str(b.get("summary") or "")
        nh, ns = _normalize_sim(h), _normalize_sim(s)
        if len(nh) >= 8 and len(ns) >= 8:
            if max(len(nh), len(ns)) / min(len(nh), len(ns)) <= 3:
                if _overlap(nh, ns) >= 0.9:
                    errors.append(f"DUP-001 briefing[{i}].summary: headline과 거의 동일")

    # ID-002: tags에 내부 ID / 빈 원소 (slug 패턴도 error로 승격)
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        for t in a.get("tags") or []:
            ts = str(t or "")
            if not ts.strip():
                errors.append(f"ID-002 analysis[{i}].tags: 빈 태그")
            elif is_internal_id(ts):
                errors.append(f"ID-002 analysis[{i}].tags: 내부 ID '{ts}'")
            elif _SLUG_RE.match(ts):
                errors.append(f"ID-002 analysis[{i}].tags: slug 패턴 '{ts}'")

    # DUP-002: tips title ≒ body
    for i, t in enumerate(tips):
        if not isinstance(t, dict):
            continue
        ti, bo = str(t.get("title") or ""), str(t.get("body") or "")
        nti, nbo = _normalize_sim(ti), _normalize_sim(bo)
        if len(nti) >= 8 and len(nbo) >= 8:
            if max(len(nti), len(nbo)) / min(len(nti), len(nbo)) <= 3:
                if _overlap(nti, nbo) >= 0.9:
                    errors.append(f"DUP-002 tips[{i}]: title과 body가 거의 동일")

    # VIA-001: via 디버그 값 (허용: URL 도메인 또는 알려진 출처명)
    _VIA_DEBUG = {"파이프라인", "pipeline", "auto", "draft", "normalize", "todo"}
    for i, t in enumerate(tips):
        if not isinstance(t, dict):
            continue
        via = str(t.get("via") or "").strip()
        if not via:
            errors.append(f"VIA-001 tips[{i}].via: 비어 있음")
        elif via.lower() in _VIA_DEBUG:
            errors.append(f"VIA-001 tips[{i}].via: 디버그 값 '{via}'")

    # TAKEAWAY-DUP: 시사점 템플릿 반복 방지 (클러스터 기반)
    # 3개 이상이 서로 유사(0.8+)하면 템플릿으로 판정
    takeaways = []
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        tw = str(a.get("takeaway") or "").strip()
        if tw:
            takeaways.append((i, _normalize_sim(tw)))
    if len(takeaways) >= 3:
        # 각 takeaway마다 자신과 유사한 것들의 집합을 구함
        n = len(takeaways)
        similar_to = [set() for _ in range(n)]
        for x in range(n):
            for y in range(x + 1, n):
                if _overlap(takeaways[x][1], takeaways[y][1]) >= 0.8:
                    similar_to[x].add(y)
                    similar_to[y].add(x)
        # 가장 큰 유사 클러스터 찾기 (자신 포함)
        max_cluster = 0
        for x in range(n):
            cluster = {x} | similar_to[x]
            # 클러스터 내 모든 쌍이 유사한지 확인 (clique)
            is_clique = True
            members = list(cluster)
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    if members[j] not in similar_to[members[i]]:
                        is_clique = False
                        break
                if not is_clique:
                    break
            if is_clique:
                max_cluster = max(max_cluster, len(cluster))
        if max_cluster >= 3:
            errors.append(f"TAKEAWAY-DUP: 시사점 {max_cluster}개가 서로 유사 — 템플릿 반복 의심")

    # TAKEAWAY-TPL: 시사점 문장 뼈대(구조적 템플릿) 반복 방지 (Gemini안)
    tpl_err, tpl_warn = check_takeaway_template(issue)
    errors.extend(tpl_err)
    warnings.extend(tpl_warn)

    # DUP-003: 섹션 간 문장 반복 (warning)
    def split_sentences(text: str) -> list[str]:
        parts = re.split(r"[.!?\n]+", text)
        return [p.strip() for p in parts if len(p.strip()) >= 20]

    seen_sents: list[tuple[str, str]] = []  # (norm, where)
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        blob = " ".join(a.get("body") or []) + " " + str(a.get("takeaway") or "")
        for s in split_sentences(blob):
            ns = _normalize_sim(s)
            if len(ns) < 20:
                continue
            for ps, where in seen_sents:
                if _jaccard(ns, ps) >= 0.85:
                    warnings.append(f"DUP-003: 문장 반복 ({where} ↔ analysis[{i}])")
                    break
            else:
                seen_sents.append((ns, f"analysis[{i}]"))
                continue
            break

    # RND-001: 빈 해시태그 렌더 (warning — 프론트 방어와 함께)
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        tags = a.get("tags") or []
        if isinstance(tags, list) and not any(str(t or "").strip() for t in tags):
            warnings.append(f"RND-001 analysis[{i}].tags: 전부 비어 있음 (빈 해시태그 렌더)")

    # EMPTY-001: 빈 시사점 (error — 템플릿 제거 후 빈값이 되면 발행 차단)
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        if not str(a.get("takeaway") or "").strip():
            errors.append(f"EMPTY-001 analysis[{i}].takeaway: 비어 있음")

    # EMPTY-002: 빈 본문 (error)
    for i, a in enumerate(analysis):
        if not isinstance(a, dict):
            continue
        body = a.get("body") or []
        btext = " ".join(body) if isinstance(body, list) else str(body)
        if not btext.strip():
            errors.append(f"EMPTY-002 analysis[{i}].body: 비어 있음")

    return errors, warnings
VOICE_BAN = (
    "하십시오",
    "칸에 적",
    "칸을 나눠",
    "내부 메모에",
    "공식 발표문과 1차 매체 숫자를 맞춰 본 뒤에",
)


def err(path: str, msg: str, bag: list[str]) -> None:
    bag.append(f"{path}: {msg}")


def require(obj: dict, keys: list[str], path: str, bag: list[str]) -> None:
    for k in keys:
        if k not in obj:
            err(path, f"missing {k}", bag)


# P12: keynums lab/sub에 들어가면 안 되는 내부 문자열·피드명 패턴.
# P10 폴백이 lab="Anthropic GNews", sub="수집 요약"인 깨진 항목을 발행한 사고의 재발 방지.
_KEYNUM_BAD_LAB = ("GNews", "수집 요약", "수집 항목", "Google News", "Hacker News")
_KEYNUM_BAD_SUB = ("수집 요약", "수집 항목", "수집 기준", "초안", "교차검증 전", "본문 수치")
_KEYNUM_DOMAIN_ONLY = re.compile(r"^[a-z0-9.-]+\.(com|net|org|io|ai|co|kr)$", re.IGNORECASE)


def keynums_semantic_findings(issue: dict) -> list[dict]:
    """P24: KEYNUMS-SEMANTIC 판정을 구조화해 반환한다.

    check_keynums_semantics(게이트)와 collect_structured_errors(피드백)가
    같은 판정을 공유한다 — KEYNUMS-LINK의 keynums_link_findings와 같은 방식.
    반환: [{keynum_index, reason, val?, lab?, sub?}]
    reason: not-object | val-no-number | lab-empty | lab-feed-name |
            lab-domain-only | sub-internal
    """
    findings: list[dict] = []
    for i, k in enumerate(issue.get("keynums") or []):
        if not isinstance(k, dict):
            findings.append({"keynum_index": i, "reason": "not-object"})
            continue
        val = str(k.get("val") or "").strip()
        lab = str(k.get("lab") or "").strip()
        sub = str(k.get("sub") or "").strip()
        if not val or not re.search(r"\d", val):
            findings.append({"keynum_index": i, "reason": "val-no-number", "val": val})
        if not lab:
            findings.append({"keynum_index": i, "reason": "lab-empty"})
        else:
            if any(p in lab for p in _KEYNUM_BAD_LAB):
                findings.append({"keynum_index": i, "reason": "lab-feed-name", "lab": lab})
            if _KEYNUM_DOMAIN_ONLY.match(lab):
                findings.append({"keynum_index": i, "reason": "lab-domain-only", "lab": lab})
        if any(p in sub for p in _KEYNUM_BAD_SUB):
            findings.append({"keynum_index": i, "reason": "sub-internal", "sub": sub})
    return findings


def check_keynums_semantics(issue: dict, bag: list[str]) -> None:
    """P12: keynums 의미 검증 — 개수만으로는 깨진 항목을 못 잡는다.

    각 항목은 (1) val에 실제 숫자가 들어 있고, (2) lab이 피드명·내부 문자열이
    아니며, (3) sub에 내부 문자열이 없어야 한다.
    val 단위까지 NUM_RE로 강제하지는 않는다 — 정상 발행본에 '125건', '2조 달러',
    '128GB'처럼 NUM_RE 밖 단위가 실제로 쓰이기 때문이다.
    P24: 판정 본체는 keynums_semantic_findings로 분리 (피드백과 공유).
    """
    for f in keynums_semantic_findings(issue):
        i = f["keynum_index"]
        reason = f["reason"]
        if reason == "not-object":
            err(f"keynums[{i}]", "KEYNUMS-SEMANTIC: 항목이 객체가 아님", bag)
        elif reason == "val-no-number":
            err(f"keynums[{i}]", f"KEYNUMS-SEMANTIC: val에 숫자가 없음 ({f['val']!r})", bag)
        elif reason == "lab-empty":
            err(f"keynums[{i}]", "KEYNUMS-SEMANTIC: lab이 비어 있음", bag)
        elif reason == "lab-feed-name":
            err(f"keynums[{i}]", f"KEYNUMS-SEMANTIC: lab에 피드명·내부 문자열 포함 ({f['lab']!r})", bag)
        elif reason == "lab-domain-only":
            err(f"keynums[{i}]", f"KEYNUMS-SEMANTIC: lab이 도메인뿐임 ({f['lab']!r})", bag)
        elif reason == "sub-internal":
            err(f"keynums[{i}]", f"KEYNUMS-SEMANTIC: sub에 내부 문자열 포함 ({f['sub']!r})", bag)


# ---------------------------------------------------------------------------
# P16: keynums-기사 연결 (KEYNUMS-LINK) + 출처-제목 정합 경고 (SRC-TOPIC)
# ---------------------------------------------------------------------------

def _analysis_number_canons(a: dict) -> set[str]:
    """analysis 전체 텍스트(title·bullets·body·takeaway)의 수치 canon 집합."""
    parts = [str(a.get("title") or ""), str(a.get("takeaway") or "")]
    for k in ("bullets", "body"):
        v = a.get(k) or []
        parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
    text = _normalize_num_text(" ".join(parts))
    return {_canon_num(m.group(0)) for m in NUM_RE_VALIDATE.finditer(text)}


_COUNT_BRIDGE = re.compile(r"^(\d+(?:\.\d+)?)(명|개|건|점|곳|종|편|회|단계)$")


def _link_keys(canon: str) -> set[str]:
    """KEYNUMS-LINK 비교용 키 확장.

    '3만'(→mag:30000)과 '30,000명'(→표면 '30000명')은 같은 수인데 canon이
    갈린다. 개수 단위 표면형과 크기형 사이에 숫자 키를 다리로 놓는다.
    100 미만 소수는 날짜·순번과 겹치기 쉬워 다리를 놓지 않고, %·배는
    단위 자체가 의미라 표면 그대로만 비교한다."""
    keys = {canon}
    if canon.startswith("mag:"):
        try:
            n = int(canon[4:])
        except ValueError:
            return keys
        if n >= 100:
            keys.add(f"num:{n}")
        return keys
    m = _COUNT_BRIDGE.match(canon)
    if m:
        try:
            v = Decimal(m.group(1))
        except InvalidOperation:
            return keys
        if v == v.to_integral_value() and int(v) >= 100:
            keys.add(f"num:{int(v)}")
    return keys


def keynums_link_findings(issue: dict) -> list[dict]:
    """keynums 수치가 어떤 analysis에도 등장하지 않는 항목 목록.

    반환: [{keynum_index, val}]. val에 NUM_RE 매칭이 아예 없으면 검사에서
    제외한다 — '125건'처럼 NUM_RE 밖 단위를 쓰는 정상 항목을 오탐하지
    않기 위해서다 (그쪽 판정은 KEYNUMS-SEMANTIC의 몫).
    2026-10-23 실측: keynums 3개 중 2개(77%·13개)가 분석 없는 이야기의
    수치라 홈 카드→기사 동선이 끊겼다."""
    corpus: set[str] = set()
    for a in issue.get("analysis") or []:
        if isinstance(a, dict):
            for c in _analysis_number_canons(a):
                corpus |= _link_keys(c)
    out: list[dict] = []
    for i, k in enumerate(issue.get("keynums") or []):
        if not isinstance(k, dict):
            continue
        val = str(k.get("val") or "")
        ms = [m.group(0) for m in
              NUM_RE_VALIDATE.finditer(_normalize_num_text(val))]
        if not ms:
            continue
        vkeys: set[str] = set()
        for m in ms:
            vkeys |= _link_keys(_canon_num(m))
        if not (vkeys & corpus):
            out.append({"keynum_index": i, "val": val})
    return out


_SRC_TOPIC_STOP = {
    "the", "a", "an", "of", "to", "in", "for", "on", "with", "and", "or",
    "as", "at", "by", "is", "are", "its", "it", "ai",
    # P53: draft._GENERIC_TOPIC_TOKENS와 같은 일반어 — 취약점 종류
    # 약어(RCE·CVE·CVSS 등)와 사건 일반어만 겹치는 출처는 같은 이야기로
    # 보지 않는다 (2026-12-12호 Citrix 기사가 IIS 분석 본문의 'RCE'
    # 한 단어로 SRC-TOPIC을 통과했다). 회사명은 식별 신호로 남긴다.
    "work", "works", "working", "race", "life", "great", "this", "that",
    "will", "says", "news", "first", "more", "than", "then", "over",
    "under", "after", "before", "about", "into", "their", "there",
    "these", "those", "being", "using", "used", "make", "makes", "made",
    "take", "takes", "just", "like", "even", "also", "back", "well",
    "much", "many", "most", "other", "another", "every", "with", "from",
    "critical", "emergency", "patch", "patches", "vulnerability",
    "vulnerabilities", "flaw", "flaws", "attack", "attacks", "breach",
    "security", "exploited", "exploit", "hack", "hacked", "hackers",
    "malware", "warning", "warns", "alert", "update", "updates",
    "report", "reports",
    "rce", "xss", "csrf", "ssrf", "sqli", "xxe", "idor", "dos", "ddos",
    "cve", "cvss", "zero", "day", "authentication", "bypass",
    "remote", "code", "execution", "unauthenticated", "privilege",
    "escalation", "overflow", "injection",
    "allow", "allows", "allowed", "could", "may", "might",
    "details", "published", "fix", "fixes", "fixed", "patched",
    "patching", "release", "releases", "released",
    # P63: 국가명·규모어·직함·일반 조직어는 개체 식별 신호가 아니다
    # (draft._WEAK_ENTITY_TOKENS와 같은 집합 — 12-25~27호 무관 출처가
    # japan·million·ceo 겹침으로 통과했다).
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


def _title_key_tokens(title) -> set[str]:
    toks: set[str] = set()
    for p in re.split(r"[^0-9a-zA-Z]+", str(title or "").lower()):
        if len(p) >= 3 and p not in _SRC_TOPIC_STOP:
            toks.add(p)
    return toks


def _src_check_text(a: dict) -> str:
    """SRC 계열 판정용 analysis 전체 텍스트 (제목·시사점·불릿·본문, 소문자)."""
    parts = [str(a.get("title") or ""), str(a.get("takeaway") or "")]
    for k in ("bullets", "body"):
        v = a.get(k) or []
        parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
    return " ".join(parts).lower()


def src_topic_findings(
    issue: dict, collected_by_url: dict | None = None
) -> list[dict]:
    """P32 0단계: SRC-TOPIC 판정의 구조화 결과. check_src_topic(게이트
    문자열)과 collect_structured_errors(피드백)가 같은 판정을 공유한다.
    반환: [{analysis_index, domain, title}]"""
    if not collected_by_url:
        return []
    out: list[dict] = []
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        text = _src_check_text(a)
        for s in a.get("sources") or []:
            if not isinstance(s, dict):
                continue
            it = collected_by_url.get(url_core(str(s.get("url") or "")))
            if not it:
                continue
            toks = _title_key_tokens(it.get("title"))
            if toks and not any(t in text for t in toks):
                out.append({
                    "analysis_index": i,
                    "domain": _source_domain(s, collected_by_url)
                    or extract_domain(str(s.get("url") or "")),
                    "title": str(it.get("title") or ""),
                })
    return out


def check_src_topic(
    issue: dict, collected_by_url: dict | None = None
) -> list[str]:
    """SRC-TOPIC 경고: 출처 아이템 제목의 핵심 토큰이 analysis 본문에
    하나도 없으면 다른 이야기의 출처가 섞였을 의심으로 경고한다.

    SRC-REL은 회사 도메인 기반이라 중립 매체(TechCrunch 등) 내부의
    교차 오염을 못 잡는다. 오탐 시 발행이 막히면 안 되므로 warning 전용.
    draft.attach_sources의 결정적 필터와 같은 기준을 쓴다."""
    return [
        f"SRC-TOPIC analysis[{f['analysis_index']}].sources: 본문과 무관한 "
        f"출처 의심 ({f['title'][:50]})"
        for f in src_topic_findings(issue, collected_by_url)
    ]


def src_entity_findings(
    issue: dict, collected_by_url: dict | None = None
) -> list[dict]:
    """P63 SRC-ENTITY-001: 유일 출처의 개체가 분석과 어긋나는 경우.

    출처가 여럿이면 무관한 것은 draft.attach_sources가 결정적으로
    떼어내므로 warning으로 충분하지만, 유일 출처가 별개 사건이면 그
    분석 전체가 근거 없이 서는 것이라 hard 게이트로 재작성에 태운다.
    판정: 출처 제목의 핵심 토큰이 본문에 하나도 없고(SRC-TOPIC과 동일),
    제목 개체 토큰이 분석 id 토큰과도 겹치지 않을 때만. 본문이 고유명사를
    한글 음차한 경우(미네르바 등)는 id에 영문 개체가 남아 있어 걸리지
    않는다. 반환: [{analysis_index, domain, title}]"""
    if not collected_by_url:
        return []
    out: list[dict] = []
    for f in src_topic_findings(issue, collected_by_url):
        i = f["analysis_index"]
        a = (issue.get("analysis") or [])[i]
        if not isinstance(a, dict) or len(a.get("sources") or []) != 1:
            continue
        id_toks = {t for t in re.split(r"[^a-z0-9]+",
                                       str(a.get("id") or "").lower()) if t}
        if _title_key_tokens(f["title"]) & id_toks:
            continue
        out.append(f)
    return out


def _title_token_df(items) -> tuple[dict[str, int], int]:
    """스냅샷 아이템 제목 전체에서 핵심 토큰의 등장 아이템 수 (희귀도용).
    draft._title_df와 같은 계산을 validate 안에서 하기 위한 복제 —
    임계(max(3, 5%))도 draft._shares_rare_token과 동일하게 맞춘다."""
    df: dict[str, int] = {}
    pool = [it for it in (items or []) if isinstance(it, dict)]
    for it in pool:
        for t in _title_key_tokens(it.get("title")):
            df[t] = df.get(t, 0) + 1
    return df, len(pool)


def src_orphan_findings(
    issue: dict, collected_by_url: dict | None = None
) -> list[dict]:
    """P32 1단계 SRC-ORPHAN-001: 붙은 출처가 analysis의 어느 문장과도
    희귀 토큰으로 연결되지 않으면 고립 출처로 판정한다 (warning 전용).

    SRC-TOPIC과의 차이: 겹침 기준을 '제목 토큰 아무거나 1개'가 아니라
    '그날 스냅샷에서 드문 토큰(제품명·사건명)'으로 올린다. 회사명·일반어만
    겹치는 출처 — 예: 본문에 GitHub가 등장한다는 이유로 붙은 GitHub SHA
    우회 기사 (2026-11-26호 분석 3) — 는 연결로 치지 않는다.
    attach 필터의 면제(첫 출처 유지·최소 1개 유지)는 적용하지 않는다.
    제목에 희귀 토큰이 없으면 판정 불가로 건너뛴다 (오탐 방지).
    반환: [{analysis_index, domain, title}]"""
    if not collected_by_url:
        return []
    df, n_items = _title_token_df(collected_by_url.values())
    if not n_items:
        return []
    thresh = max(3, int(0.05 * n_items))
    out: list[dict] = []
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        text = _src_check_text(a)
        for s in a.get("sources") or []:
            if not isinstance(s, dict):
                continue
            it = collected_by_url.get(url_core(str(s.get("url") or "")))
            if not it:
                continue
            rare = {t for t in _title_key_tokens(it.get("title"))
                    if df.get(t, 0) <= thresh}
            if not rare:
                continue
            if not any(t in text for t in rare):
                out.append({
                    "analysis_index": i,
                    "domain": _source_domain(s, collected_by_url)
                    or extract_domain(str(s.get("url") or "")),
                    "title": str(it.get("title") or ""),
                })
    return out


# ---------------------------------------------------------------------------
# P33: 말투 교정 게이트 (TERM-001 · TRANS-001 · HEAD-001)
# '초등학생 이해 가능'을 정식 기준으로 채택하되, 전부 warning + 재시도
# 피드백으로 시작한다 (error 승격은 발행호 monitor 실측 후 개별 판단).
# ---------------------------------------------------------------------------

# 용어집 v1 — 2026-11-26호 실측에서 걸린 것부터. kind="name"은 괄호 풀이만
# 인정하고, kind="acronym"은 한국어 풀이 문구가 같은 단위에 있어도 인정한다.
_TERM_GLOSSARY: list[dict] = [
    {"term": "PAN-OS", "kind": "name", "expansions": []},
    {"term": "RCE", "kind": "acronym", "expansions": ["원격 코드 실행"]},
    {"term": "KEV", "kind": "acronym", "expansions": ["알려진 악용 취약점"]},
    {"term": "CMS", "kind": "acronym",
     "expansions": ["콘텐츠 관리 시스템", "콘텐츠 관리 도구"]},
    {"term": "익스플로잇", "kind": "name", "expansions": []},
]


def _tone_units(issue: dict) -> list[dict]:
    """말투 게이트용 읽는 순서 단위: 호 제목 → briefing → analysis.
    반환: [{loc, analysis_index, briefing_index, text}]"""
    units: list[dict] = []
    head = " ".join(str(issue.get(k) or "") for k in ("title", "heroline"))
    if head.strip():
        units.append({"loc": "issue", "analysis_index": None,
                      "briefing_index": None, "text": head})
    if str(issue.get("intro") or "").strip():
        units.append({"loc": "intro", "analysis_index": None,
                      "briefing_index": None,
                      "text": str(issue.get("intro") or "")})
    for j, b in enumerate(issue.get("briefing") or []):
        if not isinstance(b, dict):
            continue
        text = " ".join(str(b.get(k) or "") for k in ("headline", "summary"))
        units.append({"loc": f"briefing[{j}]", "analysis_index": None,
                      "briefing_index": j, "text": text})
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        parts = [str(a.get("title") or ""), str(a.get("takeaway") or ""),
                 str(a.get("extra") or "")]
        for k in ("bullets", "body"):
            v = a.get(k) or []
            parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
        units.append({"loc": f"analysis[{i}]", "analysis_index": i,
                      "briefing_index": None, "text": " ".join(parts)})
    return units


def _term_present(text: str, term: str) -> bool:
    if term.isascii():
        return re.search(re.escape(term), text, re.IGNORECASE) is not None
    return term in text


def _term_glossed_here(text: str, entry: dict) -> bool:
    """이 단위 안에서 용어 풀이가 붙어 있는가.
    표기 2종: 용어 바로 뒤 괄호(PAN-OS(...)) / 한국어 풀이 뒤 괄호 약어
    (원격 코드 실행(RCE)). 약어형은 풀이 문구 자체가 있어도 인정한다."""
    term = entry["term"]
    esc = re.escape(term)
    flags = re.IGNORECASE if term.isascii() else 0
    if re.search(esc + r"\s*\(", text, flags):
        return True
    if re.search(r"[가-힣]\s*\(\s*" + esc + r"\s*\)", text, flags):
        return True
    if entry["kind"] == "acronym":
        return any(exp in text for exp in entry["expansions"])
    return False


def term_gloss_findings(issue: dict) -> list[dict]:
    """TERM-001: 전문용어가 풀이 없이 처음 등장하면 그 단위만 지적한다.
    한 번 풀이된 용어는 이후 풀이 없이 써도 된다 (첫 등장만 본다).
    반환: [{term, loc, analysis_index, briefing_index}]"""
    out: list[dict] = []
    resolved: set[str] = set()
    reported: set[str] = set()
    for unit in _tone_units(issue):
        text = unit["text"]
        for entry in _TERM_GLOSSARY:
            term = entry["term"]
            if term in resolved or not _term_present(text, term):
                continue
            if _term_glossed_here(text, entry):
                resolved.add(term)
                continue
            if term not in reported:
                reported.add(term)
                out.append({
                    "term": term,
                    "loc": unit["loc"],
                    "analysis_index": unit["analysis_index"],
                    "briefing_index": unit["briefing_index"],
                })
    return out


# 번역투 사전 v1 — {phrase(대표 표기), suggestion, forms(실제 대조 표면)}.
# 선정 기준: 발행본 62호 전수 대조에서 '자유 의향'은 2026-11-26호에서만
# 8건, 나머지는 0건 (오탐 신호 없음). 이중 피동은 활용형(보여집니다=
# '보여집')까지 forms에 넣어야 실제 문장에서 잡힌다.
_TRANS_DICT: list[dict] = [
    {"phrase": "자유 의향", "suggestion": "자유 의지", "forms": ["자유 의향"]},
    {"phrase": "보여지", "suggestion": "보이", "forms": ["보여지", "보여집"]},
    {"phrase": "잊혀지", "suggestion": "잊히", "forms": ["잊혀지", "잊혀집"]},
    {"phrase": "쓰여지", "suggestion": "쓰이", "forms": ["쓰여지", "쓰여집"]},
    {"phrase": "읽혀지", "suggestion": "읽히", "forms": ["읽혀지", "읽혀집"]},
    {"phrase": "닫혀지", "suggestion": "닫히", "forms": ["닫혀지", "닫혀집"]},
    {"phrase": "의미를 만들", "suggestion": "말이 되거나 이해가 되는 것으로 풀어",
     "forms": ["의미를 만들"]},
]


def trans_lit_findings(issue: dict) -> list[dict]:
    """TRANS-001: 번역투 사전 적중. 단위당 표현별 1건.
    반환: [{phrase, suggestion, loc, analysis_index, briefing_index}]"""
    out: list[dict] = []
    for unit in _tone_units(issue):
        for entry in _TRANS_DICT:
            if any(form in unit["text"] for form in entry["forms"]):
                out.append({
                    "phrase": entry["phrase"],
                    "suggestion": entry["suggestion"],
                    "loc": unit["loc"],
                    "analysis_index": unit["analysis_index"],
                    "briefing_index": unit["briefing_index"],
                })
    return out


_HEAD_STRONG = ["입증", "증명", "완벽", "완승"]
_HEAD_HEDGES = [
    "추정", "가능성", "불확실", "확인되지 않", "확인된 바 없",
    "확인된 바가 제한적", "미확정", "단정할 수 없", "단정하기",
    "검증이 더 필요", "검증되지 않", "첫 단계에 불과",
]


def head_assert_findings(issue: dict) -> list[dict]:
    """HEAD-001: 제목의 강한 단정이 본문의 조건·추정 서술보다 세면 경고.
    제목(analysis title, 같은 id의 briefing headline)에 단정 표지가 있고
    그 기사 본문에 추정 표지가 있을 때만 지적한다 — 본문이 단정을
    뒷받침하면(추정 표지 없음) 경고하지 않는다.
    반환: [{marker, analysis_index, analysis_id}]"""
    out: list[dict] = []
    brief_by_id = {
        str(b.get("id")): str(b.get("headline") or "")
        for b in (issue.get("briefing") or []) if isinstance(b, dict)
    }
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        heads = [str(a.get("title") or ""),
                 brief_by_id.get(str(a.get("id") or ""), "")]
        marker = next((m for m in _HEAD_STRONG
                       if any(m in h for h in heads)), None)
        if not marker:
            continue
        parts = [str(a.get("takeaway") or "")]
        for k in ("bullets", "body"):
            v = a.get(k) or []
            parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
        body_text = " ".join(parts)
        if any(h in body_text for h in _HEAD_HEDGES):
            out.append({"marker": marker, "analysis_index": i,
                        "analysis_id": a.get("id")})
    return out


# P14: 오타·깨진 문자 게이트 (TYPO-001).
# "Open아AI"처럼 영문 단어 중간에 한글 음절이 끼는 혼합 오타와, 인코딩이
# 깨진 문자(U+FFFD)를 기계적으로 잡는다. 조사 오류 같은 문법 오타는 패턴으로
# 안정적으로 잡을 수 없어 대상이 아니다 (사람·문체 패스의 몫).
# 기존 발행본 전수에 패턴을 돌려 오탐 0건임을 확인한 패턴만 쓴다.
_TYPO_MIXED = re.compile(r"[A-Za-z][가-힣][A-Za-z]")

# P30: 한자 혼입 게이트 (TYPO-001 확장). 생성 모델(GLM)이 "재集结",
# "공개한节奏가"처럼 중국어 단어를 한글 문장 안에 섞어 내는 결함이 실제
# 발행본에서 2회 확인됐다 (2026-09-29호 节奏, 2026-11-23호 集结).
# 발행본 전수(60호)에서 한자는 이 2건 외에 한국어 기사 제목 관용 약어
# (美=미국, 立法=입법)뿐이라, 그 3자만 허용하고 나머지 CJK 통합한자는
# 혼입으로 판정한다 — 전수 기준 오탐 0건.
_TYPO_CJK = re.compile(r"[\u4e00-\u9fff]+")
_TYPO_CJK_ALLOW = frozenset("美立法")

# P55: 혼합 오타·자기수정 흔적 게이트 (TYPO-001 확장).
# (1) 한글 음절 뒤에 영문 소문자가 2자 이상 붙는 혼합 표기 — 2026-12-14호
# "번nings"(Bunnings를 한글로 쓰다 만 형태)가 브리핑·본문·시사점 등
# 6곳에 그대로 발행됐다. 기존 _TYPO_MIXED는 영문-한글-영문 순서만 봐서
# 이 방향을 놓쳤다. 발행본 전수에서 이 패턴은 쌍blind(09-29)·유료wall
# (10-26)·재gx(11-30)·번nings(12-14) 전부 결함이었고 정상 표기는 0건 —
# 오픈AI·챗GPT·마이크로VM 같은 정상 혼합은 대문자 약어라 걸리지 않는다.
# (2) 한글 뒤 "..." 자기수정 흔적 — 2026-12-15호 본문 "사이브...
# 사이버공격"처럼 쓰다 만 단어를 지우지 않고 다시 쓴 자국이 발행됐다.
# 발행본 전수에서 한글 뒤 "..."는 이 1건뿐이고, 헤드라인 관용 말줄임은
# "…"(U+2026) 한 글자로 쓰므로 그쪽은 허용한다.
_TYPO_MIXED2 = re.compile(r"[가-힣][a-z]{2,}")
_TYPO_SELF_CORRECT = re.compile(r"[가-힣]\.\.\.")

# P61: "가능성이"가 "가능이"로 잘린 오타 (2026-12-25호 3곳 발행).
# draft._text가 결정적으로 고치지만, 수리 경로 등 _text를 안 거치는
# 텍스트가 남으면 게이트가 잡아 재작성 피드백으로 돌린다.
# 발행본 전수에서 이 패턴은 결함 3건뿐이고 정상 표기는 0건이다.
_TYPO_GANEUNGI = re.compile(r"가능이(?=\s*(?:있|없))")


def _typo_findings(issue: dict) -> list[dict]:
    """오타 검출 상세. 반환: [{loc, field, token}] (loc은 사람이 읽는 위치)."""
    out: list[dict] = []

    def scan(loc: str, field: str, text) -> None:
        t = str(text or "")
        if not t:
            return
        if "\ufffd" in t:
            out.append({"loc": loc, "field": field, "token": "�"})

        def token_around(m) -> str:
            s = m.start()
            while s > 0 and not t[s - 1].isspace() and m.start() - s < 12:
                s -= 1
            e = m.end()
            while e < len(t) and not t[e].isspace() and e - m.end() < 12:
                e += 1
            return t[s:e]

        for m in _TYPO_MIXED.finditer(t):
            out.append({"loc": loc, "field": field, "token": token_around(m)})
        # P55: 한글+영문 소문자 혼합 표기와 "..." 자기수정 흔적.
        # P61: "가능이 있다"류 잘린 오타.
        for pat in (_TYPO_MIXED2, _TYPO_SELF_CORRECT, _TYPO_GANEUNGI):
            for m in pat.finditer(t):
                out.append({"loc": loc, "field": field,
                            "token": token_around(m)})
        # P30: 허용 약어(美·立法)를 뺀 CJK 통합한자가 남아 있으면 혼입.
        for m in _TYPO_CJK.finditer(t):
            if all(ch in _TYPO_CJK_ALLOW for ch in m.group(0)):
                continue
            out.append({"loc": loc, "field": field, "token": token_around(m)})

    scan("title", "title", issue.get("title"))
    scan("heroline", "heroline", issue.get("heroline"))
    scan("dek", "dek", issue.get("dek"))
    scan("intro", "intro", issue.get("intro"))
    for i, b in enumerate(issue.get("briefing") or []):
        if not isinstance(b, dict):
            continue
        scan(f"briefing[{i}].headline", "headline", b.get("headline"))
        scan(f"briefing[{i}].summary", "summary", b.get("summary"))
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        scan(f"analysis[{i}].title", "title", a.get("title"))
        for j, x in enumerate(a.get("bullets") or []):
            scan(f"analysis[{i}].bullets[{j}]", "bullets", x)
        for j, x in enumerate(a.get("body") or []):
            scan(f"analysis[{i}].body[{j}]", "body", x)
        scan(f"analysis[{i}].takeaway", "takeaway", a.get("takeaway"))
        scan(f"analysis[{i}].extra", "extra", a.get("extra"))
        for j, x in enumerate(a.get("tags") or []):
            scan(f"analysis[{i}].tags[{j}]", "tags", x)
    for i, k in enumerate(issue.get("keynums") or []):
        if isinstance(k, dict):
            scan(f"keynums[{i}].lab", "lab", k.get("lab"))
            scan(f"keynums[{i}].sub", "sub", k.get("sub"))
    for i, t in enumerate(issue.get("tips") or []):
        if isinstance(t, dict):
            scan(f"tips[{i}].title", "title", t.get("title"))
            scan(f"tips[{i}].body", "body", t.get("body"))
    for i, t in enumerate(issue.get("timeline") or []):
        if isinstance(t, dict):
            scan(f"timeline[{i}].d", "d", t.get("d"))
    return out[:8]


def check_typo(issue: dict) -> list[str]:
    """P14: 오타·깨진 문자 게이트. error 문자열 목록 반환."""
    return [
        f"TYPO-001 {f['loc']}: 깨진 문자·혼합 오타 패턴 '{f['token']}'"
        for f in _typo_findings(issue)
    ]


def check(issue: dict, collected_by_url: dict | None = None) -> list[str]:
    bag: list[str] = []
    require(
        issue,
        [
            "date",
            "title",
            "heroline",
            "dek",
            "tag",
            "briefMin",
            "readMin",
            "briefing",
            "keywords",
            "mainEvent",
            "keynums",
            "timeline",
            "intro",
            "analysis",
            "mood",
            "tips",
            "method",
        ],
        "$",
        bag,
    )
    if not DATE_RE.match(str(issue.get("date", ""))):
        err("date", "YYYY-MM-DD required", bag)
    if not (3 <= len(issue.get("briefing") or []) <= 14):
        err("briefing", "need 3–14 items", bag)
    if not (3 <= len(issue.get("keynums") or []) <= 16):
        err("keynums", "need 3–16 items", bag)
    check_keynums_semantics(issue, bag)
    if len(issue.get("timeline") or []) < 3:
        err("timeline", "need ≥3", bag)
    if not (2 <= len(issue.get("analysis") or []) <= 14):
        err("analysis", "need 2–14", bag)
    if len(issue.get("tips") or []) < 1:
        err("tips", "need ≥1", bag)
    mood = issue.get("mood")
    if not isinstance(mood, dict):
        err("mood", "must be an object with shift/grow/caution/heat", bag)
        mood = {}
    for k in ("shift", "grow", "caution", "heat"):
        if not mood.get(k):
            err("mood", f"missing {k}", bag)

    ids = []
    for i, b in enumerate(issue.get("briefing") or []):
        if not isinstance(b, dict):
            err(f"briefing[{i}]", "must be object", bag)
            continue
        require(b, ["id", "headline", "summary"], f"briefing[{i}]", bag)
        # P42: 빈 summary도 missing과 동일하게 hard 판정한다. 지금까지 이
        # 불변조건은 draft.normalize의 SchemaError만 지켰는데, 요약 수리
        # fail-soft(draft P42)가 attempt를 살려 validate까지 보내면 여기서
        # 판정해야 빈 summary가 발행으로 새지 않는다. 게이트 신설이 아니라
        # 기존 불변조건의 집행 위치 확장이다.
        if "summary" in b and not str(b.get("summary") or "").strip():
            err(f"briefing[{i}]", "missing summary", bag)
        ids.append(b.get("id"))
        # P0: 헤드라인 반말체 금지 (명사형 종결). "~했다/내놨다/줄였다" 등
        hl = str(b.get("headline") or "")
        if re.search(r"(했다|했다\.|내놨다|줄였다|늘렸다|낮췄다|높였다|도입했다|공개했다|발표했다|묶었다)\s*$", hl):
            err(f"briefing[{i}].headline", "반말체 종결 금지 — 명사형으로", bag)
    for i, a in enumerate(issue.get("analysis") or []):
        p = f"analysis[{i}]"
        if not isinstance(a, dict):
            err(p, "must be object", bag)
            continue
        require(a, ["id", "title", "bullets", "body", "takeaway", "tags", "sources"], p, bag)
        if len(a.get("bullets") or []) < 2:
            err(p + ".bullets", "need ≥2", bag)
        if len(a.get("body") or []) < 1:
            err(p + ".body", "need ≥1", bag)
        if len(a.get("sources") or []) < 1:
            err(p + ".sources", "need ≥1", bag)
        for j, s in enumerate(a.get("sources") or []):
            if not isinstance(s, dict):
                err(f"{p}.sources[{j}]", "must be object", bag)
                continue
            if s.get("kind") not in KINDS:
                err(f"{p}.sources[{j}].kind", "hot|talk|rt|doc|news", bag)
            url = str(s.get("url") or "")
            # P19 (SRC-RELAY-KIND): Google News 중계 링크는 원문 문서가 아니라
            # 경유지라 kind "doc"(공식 문서)로 두면 "1차 출처 포함" 배지가
            # 거짓이 된다. attach_sources가 결정적으로 news로 교정하므로
            # 프로덕션 경로에서는 도달하지 않는다 (회귀·수기 편집 방지용).
            if (urlparse(url).hostname or "") == "news.google.com" and s.get("kind") == "doc":
                err(f"{p}.sources[{j}].kind",
                    "Google News 중계 링크는 doc 불가 — news로 교정 (SRC-RELAY-KIND)", bag)
            if not URI_RE.match(url):
                err(f"{p}.sources[{j}].url", "http(s) url", bag)
            if "example.com" in url:
                err(f"{p}.sources[{j}].url", "example.com 금지 — 수집 링크를 넣습니다", bag)
        take = a.get("takeaway") or ""
        if "하십시오" in take:
            err(p + ".takeaway", "시사점은 입니다/됩니다 톤. '하십시오' 금지", bag)
        for bad in VOICE_BAN:
            if bad in take or any(bad in (x or "") for x in (a.get("body") or [])):
                err(p, f"편집 메모 투 금지: {bad}", bag)
                break
        if len(take) < 60:
            err(p + ".takeaway", "시사점은 두 문장, 60자 이상", bag)
        if take.count("다.") + take.count("요.") < 1:
            err(p + ".takeaway", "종결 어미가 없습니다", bag)
        if a.get("id") not in ids:
            err(p + ".id", "should match a briefing id", bag)
        for para in a.get("body") or []:
            if isinstance(para, str) and len(para) < 80:
                err(p + ".body", "본문 한 단은 80자 이상", bag)
                break
    takes = [(a.get("takeaway") or "") for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    if takes and len(takes) != len(set(takes)):
        err("analysis.takeaway", "시사점 복붙 금지", bag)
    # 소스 쿼터: 단일 도메인이 analysis의 과반을 차지하면 발행 차단 (errors만)
    # P5: collected_by_url 전달 — origin_url 조인으로 불투명 Google News URL 해소
    # P6: 소스-주제 정합성에서 무관 판정된 소스는 분모에서 제외 (QUOTA 게이밍 방지)
    rel_exclude = _irrelevant_source_domains(issue, collected_by_url)
    quota_err, _ = check_source_quota(issue, collected_by_url, exclude=rel_exclude)
    bag.extend(quota_err)
    return bag


def normalize_headline(s: str | None) -> str:
    s = (s or "").lower()
    s = re.sub(r"[\s\u200b-\u200f\u2028\u2029]+", "", s)
    return re.sub(r"[^\w가-힣]", "", s)


def headline_collisions(issue: dict):
    """Yield the first and repeated field coordinates; never export headline text."""
    seen = {}
    for section, field in (("briefing", "headline"), ("analysis", "title")):
        for index, row in enumerate(issue.get(section) or []):
            if not isinstance(row, dict):
                continue
            key = normalize_headline(row.get(field))
            if not key:
                continue
            location = (section, index, field)
            if key in seen:
                yield seen[key], location
            else:
                seen[key] = location


def url_core(u: str) -> str:
    try:
        p = urlparse(u.strip())
        host = (p.hostname or "").lower()
        path = (p.path or "").rstrip("/")
        return f"{host}{path}"
    except Exception:
        return u.strip().rstrip("/")


def extract_domain(u: str) -> str:
    """URL에서 비교용 도메인 추출 (소문자, www. 제거). 실패 시 빈 문자열."""
    try:
        host = (urlparse(str(u or "")).hostname or "").lower().strip()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


QUOTA_ERR_RATIO = 0.50
QUOTA_WARN_RATIO = 0.25


def _source_domain(s, collected_by_url: dict | None) -> str:
    """source dict의 비교용 도메인. P5: origin_url(Google News <source url>) 우선,
    없으면 수집 스냅샷 조인으로 origin_url 탐색, 최후는 url 자체."""
    if not isinstance(s, dict):
        return extract_domain(s)
    ou = s.get("origin_url")
    if ou:
        return extract_domain(ou)
    if collected_by_url:
        it = collected_by_url.get(url_core(str(s.get("url") or "")))
        if it and it.get("origin_url"):
            return extract_domain(it["origin_url"])
    return extract_domain(s.get("url"))


def check_source_quota(issue: dict, collected_by_url: dict | None = None,
                        exclude: set | None = None) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    if len(analyses) < 2:
        return errors, warnings
    counts = {}
    for i, a in enumerate(analyses):
        doms = set()
        for s in a.get("sources") or []:
            d = _source_domain(s, collected_by_url)
            # P6: 소스-주제 정합성에서 무관 판정된 소스는 분모에서 제외 (QUOTA 게이밍 방지)
            if d and (exclude is None or (i, d) not in exclude):
                doms.add(d)
        if not doms:
            warnings.append(f"analysis[{i}].sources: 추출 가능한 도메인 없음")
        for d in doms:
            counts[d] = counts.get(d, 0) + 1
    n = len(analyses)
    for d, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        share = c / n
        if share > QUOTA_ERR_RATIO:
            errors.append(f"QUOTA-001 {d}: 단일 도메인이 analysis {n}개 중 {c}개({share:.0%}) — 50% 초과 금지")
        elif share > QUOTA_WARN_RATIO and c >= 2:
            warnings.append(f"QUOTA-002 {d}: analysis {n}개 중 {c}개({share:.0%}) — 출처 다변화 권장")
    return errors, warnings


# ---------------------------------------------------------------------------
# P6: 소스-주제 정합성 게이트 (SRC-REL)
# 팩트 뉴스레터에서 주제와 무관한 출처가 붙는 것을 방지한다.
# 설계 원칙 (4자 패널 합의):
# - 오탐으로 정상 기사가 탈락하면 안 된다 → SRC-REL-001/101은 보류(holds),
#   자동 탈락이 아니라 수동 검토 대상. warnings로만 노출된다.
# - Grok의 우려 흡수: 게이트는 증상 완화용. 근본 치료(attach_sources
#   아키텍처 수정)는 별도 티켓.
# ---------------------------------------------------------------------------

_COMPANY_DOMAINS: dict[str, set[str]] = {
    "openai": {"openai.com"},
    "google": {"google.com", "blog.google", "deepmind.google"},
    "anthropic": {"anthropic.com"},
    "meta": {"meta.com", "facebook.com", "about.fb.com", "instagram.com"},
    "microsoft": {"microsoft.com", "azure.com"},
    "xai": {"x.ai"},
    "nvidia": {"nvidia.com", "blogs.nvidia.com"},
    "apple": {"apple.com"},
    "amazon": {"amazon.com", "aws.amazon.com"},
    "tesla": {"tesla.com"},
    "samsung": {"samsung.com"},
    "perplexity": {"perplexity.ai"},
    "cohere": {"cohere.com"},
    "mistral": {"mistral.ai"},
    "deepseek": {"deepseek.com"},
    "stability": {"stability.ai"},
    "midjourney": {"midjourney.com"},
    "huggingface": {"huggingface.co"},
}

_COMPANY_ALIASES: dict[str, list[str]] = {
    "openai": ["openai", "오픈ai", "chatgpt", "챗gpt"],
    "google": ["google", "구글", "gemini", "제미나이", "deepmind", "딥마인드"],
    "anthropic": ["anthropic", "앤스로픽", "claude", "클로드"],
    "meta": ["meta", "메타", "facebook", "페이스북", "llama", "라마"],
    "microsoft": ["microsoft", "마이크로소프트", "msft"],
    "xai": ["xai", "x.ai", "그록"],
    "nvidia": ["nvidia", "엔비디아"],
    "apple": ["apple", "애플"],
    "amazon": ["amazon", "아마존", "aws"],
    "tesla": ["tesla", "테슬라"],
    "samsung": ["samsung", "삼성"],
    "perplexity": ["perplexity", "퍼플렉시티"],
    "cohere": ["cohere", "코히어"],
    "mistral": ["mistral", "미스트랄"],
    "deepseek": ["deepseek", "딥시크"],
    "stability": ["stability ai", "스태빌리티"],
    "midjourney": ["midjourney", "미드저니"],
    "huggingface": ["huggingface", "허깅페이스"],
}

# 주제 무관하게 통과하는 중립 매체 (Gemini Tier 1 화이트리스트)
_NEUTRAL_MEDIA = {
    "techcrunch.com", "theverge.com", "arstechnica.com", "wired.com",
    "reuters.com", "bloomberg.com", "the-decoder.com", "venturebeat.com",
    "finance.yahoo.com", "forbes.com", "theguardian.com", "nytimes.com",
    "wsj.com", "ft.com", "bbc.com", "cnn.com", "theinformation.com",
    "axios.com", "politico.com", "simonwillison.net",
    "news.ycombinator.com", "reddit.com",
}

# 라벨이 명확한 사이트명인데 URL 도메인이 다르면 표기 오류 의심
_LABEL_DOMAINS = {
    "hacker news": "news.ycombinator.com",
    "hn ai": "news.ycombinator.com",  # P22: HN AI 집계자 피드 라벨 감지용
    "github": "github.com",
    "reddit": "reddit.com",
    "arxiv": "arxiv.org",
    "youtube": "youtube.com",
    "wikipedia": "wikipedia.org",
}

# X3 면제: 종합/동향형 제목 키워드
_ROUNDUP_KEYWORDS = [
    "동향", "종합", "라운드업", "브리핑", "주간", "월간", "정리",
    "모음", "하이라이트", "결산", "다이제스트",
]


def _topic_companies(title: str) -> set[str] | None:
    """제목에서 식별된 회사 키 집합. 면제(X1/X2/X3)에 해당하면 None."""
    t = (title or "").lower()
    # X3: 종합/동향형 제목은 판정 스킵
    if any(k in t for k in _ROUNDUP_KEYWORDS):
        return None
    found: set[str] = set()
    for comp, aliases in _COMPANY_ALIASES.items():
        for al in aliases:
            if al in t:
                found.add(comp)
                break
    # X1: 회사명 0개, X2: 2개 이상(비교·파트너십 기사) → 스킵
    if len(found) != 1:
        return None
    return found


def _domain_owner(dom: str) -> str | None:
    """도메인의 소유 회사 키. 추적 대상이 아니면 None."""
    for comp, doms in _COMPANY_DOMAINS.items():
        for cd in doms:
            if dom == cd or dom.endswith("." + cd):
                return comp
    return None


def _relevance_classify(a: dict, collected_by_url: dict | None) -> dict:
    """analysis 한 개의 소스-주제 정합성 분류.
    반환: {"topic", "skipped", "sources": [(domain, cls, handle)], "flag"}.
    cls: topic | other | neutral | unknown."""
    entry: dict = {"topic": None, "skipped": True, "sources": [], "flag": None}
    topics = _topic_companies(str(a.get("title") or ""))
    if not topics:
        return entry
    topic = next(iter(topics))
    entry["topic"] = topic
    entry["skipped"] = False
    srcs: list[tuple[str, str, str]] = []
    for s in a.get("sources") or []:
        if not isinstance(s, dict):
            continue
        dom = _source_domain(s, collected_by_url)
        if not dom:
            continue
        owner = _domain_owner(dom)
        if owner == topic:
            cls = "topic"
        elif owner:
            cls = "other"
        elif dom in _NEUTRAL_MEDIA:
            cls = "neutral"
        else:
            cls = "unknown"
        srcs.append((dom, cls, str(s.get("handle") or "")))
    entry["sources"] = srcs
    if srcs:
        classes = {c for _, c, _ in srcs}
        # SRC-REL-001: 주제 회사 식별 + 전부 타 회사 도메인 + 중립 매체 없음
        if classes == {"other"}:
            entry["flag"] = "SRC-REL-001"
        # SRC-REL-002: 무관 회사 도메인이 중립 매체와 혼재 (주제 출처 없음)
        elif "other" in classes and "topic" not in classes and "neutral" in classes:
            entry["flag"] = "SRC-REL-002"
    return entry


def src_rel_findings(
    issue: dict, collected_by_url: dict | None = None
) -> list[dict]:
    """P32 0단계: SRC-REL-001/101 판정의 구조화 결과.
    check_source_relevance(게이트 문자열)와 collect_structured_errors
    (피드백)가 같은 판정을 공유한다 — 판정은 기존 로직 그대로다.
    반환: [{code, analysis_index, topic, domains, handle, domain, expected}]"""
    findings: list[dict] = []
    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    for i, a in enumerate(analyses):
        # SRC-REL-101: 라벨이 명확한 사이트명인데 URL 도메인이 다름 (주제 식별 불필요)
        for s in a.get("sources") or []:
            if not isinstance(s, dict):
                continue
            h = str(s.get("handle") or "").strip().lower()
            if h in _LABEL_DOMAINS:
                dom = _source_domain(s, collected_by_url)
                exp = _LABEL_DOMAINS[h]
                if dom and dom != exp:
                    findings.append({
                        "code": "SRC-REL-101",
                        "analysis_index": i,
                        "handle": str(s.get("handle") or ""),
                        "domain": dom,
                        "expected": exp,
                    })
                    break
        entry = _relevance_classify(a, collected_by_url)
        if entry["flag"] == "SRC-REL-001":
            findings.append({
                "code": "SRC-REL-001",
                "analysis_index": i,
                "topic": entry["topic"],
                "domains": sorted({d for d, _, _ in entry["sources"]}),
            })
    return findings


def check_source_relevance(
    issue: dict, collected_by_url: dict | None = None
) -> tuple[list[str], list[str]]:
    """소스-주제 정합성 게이트. (holds, warnings)를 반환.
    holds(SRC-REL-001/101)는 자동 탈락이 아니라 수동 검토 대상 —
    호출자가 warnings로 노출한다."""
    holds: list[str] = []
    warnings: list[str] = []
    for f in src_rel_findings(issue, collected_by_url):
        i = f["analysis_index"]
        if f["code"] == "SRC-REL-101":
            holds.append(
                f"SRC-REL-101 analysis[{i}].sources: 라벨 '{f['handle']}'인데 "
                f"URL 도메인은 {f['domain']} (예상 {f['expected']}) — 출처 표기 오류 의심, 수동 확인 필요"
            )
        elif f["code"] == "SRC-REL-001":
            holds.append(
                f"SRC-REL-001 analysis[{i}]: 주제 '{f['topic']}'인데 출처가 전부 "
                f"타 회사 도메인({', '.join(f['domains'])}) — 주제 무관 출처 의심, 수동 확인 필요"
            )
    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    for i, a in enumerate(analyses):
        # 주제-출처 정합성 (면제 X1/X2/X3 적용) — SRC-REL-002는 warning 전용
        entry = _relevance_classify(a, collected_by_url)
        if entry["flag"] == "SRC-REL-002":
            others = sorted({d for d, c, _ in entry["sources"] if c == "other"})
            warnings.append(
                f"SRC-REL-002 analysis[{i}]: 주제 '{entry['topic']}'와 무관한 회사 도메인 "
                f"({', '.join(others)})이 중립 매체와 혼재 — 출처 적합성 확인 권장"
            )
    return holds, warnings


def _irrelevant_source_domains(
    issue: dict, collected_by_url: dict | None = None
) -> set[tuple[int, str]]:
    """소스-주제 정합성에서 무관 판정된 (analysis idx, domain) 집합.
    QUOTA 분모에서 제외해 무관 소스 갖다붙이기로 쿼터를 채우는 게이밍을 방지.
    조인 불가·면제·라벨 불일치(별도 문제)는 제외하지 않는다 (fail-closed)."""
    out: set[tuple[int, str]] = set()
    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    for i, a in enumerate(analyses):
        entry = _relevance_classify(a, collected_by_url)
        if entry["skipped"]:
            continue
        for dom, cls, _h in entry["sources"]:
            if cls == "other":
                out.add((i, dom))
    return out


# ---------------------------------------------------------------------------
# P17: 톱뉴스 강제 편입 (MUST-COVER) + 불릿 병합 비문 (BODY-FRAG)
# ---------------------------------------------------------------------------

def must_cover_findings(issue: dict, items: list[dict] | None) -> list[dict]:
    """MUST-COVER: cluster.must_cover_stories가 꼽은 당일 톱뉴스가 analysis로
    편입됐는지. 편입 판정은 출처 URL — analysis의 sources 중 하나라도 그
    이야기 아이템(서명 토큰 확장 포함)을 인용하면 편입으로 본다.
    스냅샷이 없으면(수동 검증 등) 판정하지 않는다."""
    if not items:
        return []
    from cluster import must_cover_stories

    cited: set[str] = set()
    for a in issue.get("analysis") or []:
        if not isinstance(a, dict):
            continue
        for s in a.get("sources") or []:
            if isinstance(s, dict):
                u = str(s.get("url") or "")
                if u:
                    cited.add(url_core(u))
    out: list[dict] = []
    for st in must_cover_stories(items):
        cores = {url_core(u) for u in st["urls"]}
        if not (cores & cited):
            out.append(st)
    return out


_TERM_PUNCT_RE = re.compile(r"[.!?…。][\"'”’』」)]*\s*$")
_FINAL_END_RE = re.compile(r"[다요][\"'”’』」)]*\s*$")


def _is_fragment(paragraph) -> bool:
    """본문 문단이 문장으로 종결되지 않은 조각인지.

    한국어 본문 문장은 종결 부호(. ! ? …)로 끝나거나 종결어미(…다/…요)로
    끝난다. 명사형 종결(…전망, …표적, …해짐)은 불릿을 문단 끝에 이어붙인
    비문이다. 과거 발행본 680개 문단 실측: 이 규칙이 잡은 29건이 전부
    실제 비문이었고 완결 문장 오탐은 없었다."""
    s = str(paragraph or "").strip()
    if len(s) < 20:
        return False
    return not (_TERM_PUNCT_RE.search(s) or _FINAL_END_RE.search(s))


def body_fragment_findings(issue: dict) -> list[dict]:
    """BODY-FRAG: 종결되지 않은 본문 문단 목록."""
    out: list[dict] = []
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        body = a.get("body") or []
        if not isinstance(body, list):
            body = [body]
        for j, p in enumerate(body):
            if _is_fragment(p):
                out.append({
                    "analysis_index": i,
                    "analysis_id": a.get("id"),
                    "paragraph_index": j,
                    "tail": str(p).strip()[-30:],
                })
    return out


def required_analysis_count(n_briefing: int) -> int:
    """P15: 분석 개수 하한.

    2026-10-23 실측: briefing 6개인데 analysis가 4개에 고착됐다 (선별
    main_topics 4개 + LLM이 임의로 4개만 선택). 브리핑이 충분한 날은
    최소 5개를 요구하고, 적은 날은 briefing-1로 낮춰 억지 채우기를 막는다.
    초안 프롬프트(draft.py)의 개수 규칙과 같은 기준을 쓴다.
    """
    if n_briefing >= 6:
        return 5
    if n_briefing >= 2:
        return n_briefing - 1
    return n_briefing


def check_quality(
    issue: dict,
    collected_urls: set[str] | None,
    prev: dict | None,
    date_str: str | None,
    collected_by_url: dict | None = None,
    *,
    monitor: bool = False,
    attempt: int | None = None,
    attempts_total: int | None = None,
    correction_citations: frozenset[tuple[int, int, str]] = frozenset(),
) -> tuple[list[str], list[str]]:
    """내용 품질 게이트. (errors, warnings) — warnings는 실패시키지 않는다."""
    errors: list[str] = []
    warnings: list[str] = []

    # 1. 발행일 일치 (수동 재실행·백필은 --date override)
    if date_str and issue.get("date") != date_str:
        errors.append(f"date: {issue.get('date')} != {date_str} (수동 재실행이면 --date로 지정)")

    # 1b. 분석 개수 하한 (P15) — 재시도 피드백(ANALYSIS-COUNT)으로 수렴시킨다.
    _n_brief = len([b for b in (issue.get("briefing") or []) if isinstance(b, dict)])
    _n_an = len([a for a in (issue.get("analysis") or []) if isinstance(a, dict)])
    _req = required_analysis_count(_n_brief)
    if _n_an < _req:
        errors.append(
            f"ANALYSIS-COUNT: analysis {_n_an}개 < 하한 {_req}개 (briefing {_n_brief}개) "
            "— briefing 상위 항목에 analysis 추가 필요"
        )

    # 2. 헤드라인 중복 (정규화 후 비교)
    for first, repeated in headline_collisions(issue):
        errors.append(f"headline-dup: {repeated[0]} 항목이 {first[0]} 항목과 중복")

    # 3. 출력 URL ⊆ 수집 URL (환각 URL 방지)
    if collected_urls is not None:
        for i, a in enumerate(issue.get("analysis") or []):
            if not isinstance(a, dict):
                continue
            for j, s in enumerate(a.get("sources") or []):
                u = str((s or {}).get("url") or "")
                if u and url_core(u) not in collected_urls and (i, j, u) not in correction_citations:
                    errors.append(f"analysis[{i}].sources: 수집되지 않은 URL {u[:70]}")

    # 4. 전날 호 재탕 (warning — 이어지는 이슈도 있으므로)
    if prev:
        prev_heads: set[str] = set()
        for b in prev.get("briefing") or []:
            if isinstance(b, dict):
                prev_heads.add(normalize_headline(b.get("headline")))
        for a in prev.get("analysis") or []:
            if isinstance(a, dict):
                prev_heads.add(normalize_headline(a.get("title")))
        heads = [("briefing", normalize_headline(b.get("headline")))
                 for b in issue.get("briefing") or [] if isinstance(b, dict)]
        heads += [("analysis", normalize_headline(a.get("title")))
                  for a in issue.get("analysis") or [] if isinstance(a, dict)]
        for kind, h in heads:
            if h and h in prev_heads:
                warnings.append(f"prev-dup: {kind} 헤드라인이 전날 호와 중복될 수 있음")
                break

    # 5. keynums 미검증 문구 잔류 (warning — 프론트에서 제외되지만 파이프라인도 경고)
    for k in issue.get("keynums") or []:
        sub = str((k or {}).get("sub") or "")
        if "교차검증 전" in sub or "초안" in sub:
            warnings.append("keynums: sub에 미검증 표시 잔류 (공개 지면에서는 제외됨)")
            break

    # 6. timeline t 포맷 (warning) — "MM/DD HH:MM" 권장, 구 형식 "MM-DD"도 허용
    for t in issue.get("timeline") or []:
        tt = str((t or {}).get("t") or "")
        if not tt:
            continue
        m = re.match(r"^(\d{2})[/-](\d{2})(?: (\d{2}):(\d{2}))?$", tt)
        ok = bool(m)
        if ok:
            mo, day = int(m.group(1)), int(m.group(2))
            ok = 1 <= mo <= 12 and 1 <= day <= 31
            if ok and m.group(3) is not None:
                ok = 0 <= int(m.group(3)) <= 23 and 0 <= int(m.group(4)) <= 59
        if not ok:
            warnings.append(f"timeline: t 포맷 비정상 '{tt}' (MM/DD HH:MM 기대)")
            break

    # 7. 목표 범위 초과 (warning)
    nb = len(issue.get("briefing") or [])
    if nb > 8:
        warnings.append(f"briefing: 목표 6~8 초과 ({nb}개)")
    for a in issue.get("analysis") or []:
        ex = str((a or {}).get("extra") or "")
        if len(ex) > 300:
            warnings.append(f"analysis extra: 300자 초과 ({len(ex)}자)")
            break

    # 8. 출처 URL은 경로가 있는 실제 기사여야 함 (generic 도메인 금지)
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        for s in a.get("sources") or []:
            u = str((s or {}).get("url") or "").strip()
            if u and re.match(r"^https?://(www\.)?[a-zA-Z0-9-]+(\.[a-z]+)+/?(\?.*)?$", u):
                warnings.append(f"analysis[{i}].sources: generic URL '{u[:50]}' (경로 없는 도메인)")
                break

    # 9. body 최소 길이 + 금지 메타 문구
    BANNED_PHRASES = [
        "그날의 흐름을 잇기 위한 재구성입니다",
        "확인된 문장만 브리핑에 올렸고",
        "원문 링크와 공식 문서가 있으면 그쪽이 우선입니다",
    ]
    for i, a in enumerate(issue.get("analysis") or []):
        if not isinstance(a, dict):
            continue
        body = a.get("body", "")
        btext = " ".join(body) if isinstance(body, list) else str(body)
        if btext and len(btext) < 50:
            warnings.append(f"analysis[{i}].body: 50자 미만 ({len(btext)}자)")
        # P23 (5차 평가 P5): BODY-TOTAL — attempt-aware 2단계 게이트.
        # attempt 1~2(최종 전): 600자 미만이면 error → 재시도+피드백으로 수렴.
        # 최종 attempt(또는 attempt 미지정·모니터): 600자 미만은 warning,
        # 500자 미만만 error(절대 하한). monitor 모드에서는 과거 발행호가
        # 전수 FAIL되는 것을 막기 위해 error를 내지 않는다 (P21 분리 원칙).
        _total = len(btext)
        if btext and _total < 600:
            _is_final = monitor or attempt is None or (
                attempts_total is not None and attempt >= attempts_total
            )
            if monitor:
                warnings.append(
                    f"analysis[{i}].body: 본문 합계 600자 미만 ({_total}자) — 밀도 부족"
                )
            elif _is_final:
                if _total < 500:
                    errors.append(
                        f"analysis[{i}].body: 본문 합계 500자 미만 ({_total}자) — BODY-TOTAL"
                    )
                else:
                    warnings.append(
                        f"analysis[{i}].body: 본문 합계 600자 미만 ({_total}자) — 밀도 부족"
                    )
            else:
                errors.append(
                    f"analysis[{i}].body: 본문 합계 600자 미만 ({_total}자) — BODY-TOTAL"
                    f" (attempt {attempt}/{attempts_total})"
                )
        nsrc = len(a.get("sources") or [])
        if nsrc < 3:
            warnings.append(f"analysis[{i}].sources: 3개 미만 ({nsrc}개) — 출처 밀도 부족")
        for bp in BANNED_PHRASES:
            if bp in btext:
                warnings.append(f"analysis[{i}].body: 금지 메타 문구 포함")
                break

    # 10. P0 출력 정리 게이트 (TPL/ID/DUP/VIA/RND)
    p0_err, p0_warn = check_p0(issue, prev)
    errors.extend(p0_err)
    warnings.extend(p0_warn)

    # 11. 2주차: 깊이 슬롯 게이트 + 근거 연결 + 문체 패스
    d_err, d_warn = check_depth(issue, collected_by_url, monitor=monitor)
    errors.extend(d_err)
    warnings.extend(d_warn)

    # 12. P6: 소스-주제 정합성 (SRC-REL)
    # 보류(SRC-REL-001/101)는 자동 탈락이 아니라 수동 검토 대상 → warnings로 노출.
    # QUOTA 분모 제외는 check()에서 처리 (게이밍 동기 제거).
    rel_hold, rel_warn = check_source_relevance(issue, collected_by_url)
    warnings.extend(rel_hold)
    warnings.extend(rel_warn)

    # 13. P14: 오타·깨진 문자 게이트 (TYPO-001) — error로 발행 차단.
    errors.extend(check_typo(issue))

    # 14. P16: keynums-기사 연결 (KEYNUMS-LINK) — 홈 카드 수치가 어떤
    # analysis에도 없으면 카드→기사 동선이 끊긴다. error (재시도 피드백 연동).
    for f in keynums_link_findings(issue):
        errors.append(
            f"KEYNUMS-LINK: keynums[{f['keynum_index']}] '{f['val']}'가 어떤 "
            "analysis에도 없음 — analysis 본문의 수치로 교체하거나 삭제"
        )

    # 15. P16: 출처-제목 정합 경고 (SRC-TOPIC) — warning 전용.
    warnings.extend(check_src_topic(issue, collected_by_url))

    # 15a. P63: 유일 출처 개체 어긋남 (SRC-ENTITY-001) — hard.
    # 여럿 중 하나가 무관한 것은 attach 단계에서 떼어내지만, 유일
    # 출처가 별개 사건이면 분석 전체가 근거 없이 선다.
    for f in src_entity_findings(issue, collected_by_url):
        errors.append(
            f"SRC-ENTITY-001 analysis[{f['analysis_index']}].sources: "
            f"유일 출처의 개체가 분석과 어긋남 ({f['title'][:50]}) — "
            "같은 이야기의 아이템으로 교체할 것"
        )

    # 15b. P32 1단계: 고립 출처 경고 (SRC-ORPHAN-001) — warning 전용.
    # 희귀 토큰 기준으로 SRC-TOPIC이 못 잡는 회사명 겹침형 오염을 잡는다.
    for f in src_orphan_findings(issue, collected_by_url):
        warnings.append(
            f"SRC-ORPHAN-001 analysis[{f['analysis_index']}].sources: 어느 "
            f"문장과도 연결되지 않는 고립 출처 의심 ({f['domain']})"
        )

    # 16. P17: 불릿 병합 비문 (BODY-FRAG) — 본문 문단이 문장으로 끝나지
    # 않으면 발행 차단. 근본 원인이던 thicken_body 병합은 제거됐고, 이
    # 게이트는 LLM이 직접 쓴 조각 문장까지 잡는다 (2·3차 평가 반복 지적).
    for f in body_fragment_findings(issue):
        errors.append(
            f"BODY-FRAG analysis[{f['analysis_index']}].body[{f['paragraph_index']}]: "
            f"문장으로 종결되지 않은 조각 문장 ('…{f['tail']}') — 완전한 문장으로 고칠 것"
        )

    # 17. P17: 톱뉴스 강제 편입 (MUST-COVER) — coverage·보안 신호로 꼽힌
    # 당일 톱뉴스가 analysis에 없으면 발행 차단 (재시도 피드백 연동).
    if collected_by_url:
        for st in must_cover_findings(issue, list(collected_by_url.values())):
            errors.append(
                f"MUST-COVER: 당일 톱뉴스 '{st['title'][:60]}' "
                f"(coverage {st['coverage']}, {st['signal']})가 analysis에 없음 "
                "— 그 이야기의 아이템을 sources로 단 analysis 필요"
            )

    # 18. P33: 말투 교정 게이트 — 전부 warning 전용 (피드백으로 수렴).
    for f in term_gloss_findings(issue):
        warnings.append(
            f"TERM-001 {f['loc']}: 전문용어 '{f['term']}'가 풀이 없이 "
            "처음 등장 — 첫 등장에 쉬운 풀이를 괄호로 붙일 것"
        )
    for f in trans_lit_findings(issue):
        warnings.append(
            f"TRANS-001 {f['loc']}: 번역투 표현 '{f['phrase']}' — "
            f"'{f['suggestion']}' 형태로 고칠 것"
        )
    for f in head_assert_findings(issue):
        warnings.append(
            f"HEAD-001 analysis[{f['analysis_index']}]: 제목의 강한 단정 "
            f"'{f['marker']}'가 본문의 조건·추정 서술보다 셈 — 단정 수준을 "
            "본문에 맞출 것"
        )

    return errors, warnings


# ---------------------------------------------------------------------------
# 2주차: 깊이 슬롯 게이트 (품질 개선 계획 v5)
# 슬롯 5개: 무슨 일인가 / 맥락 / 수치 2개+ / 한계·반론 / 왜 중요한가
# 생략: 기사별 ≤1개, 전체 생략 ≤ max(2, ceil(전체슬롯×0.10)). P1에서 비율→절대개수로 변경.
# 사유는 '근거 없음'으로 통일, 로그에 하위 사유.
# ---------------------------------------------------------------------------

DEPTH_SLOTS = ["what", "context", "numbers", "limits", "why"]
LIMIT_MARKERS = ["한계", "하지만", "단,", "주의", "반론", "다만", "아직", "불확실", "검증되지"]
WHY_MARKERS = ["중요", "의미", "영향", "바뀐", "달라진"]

# P8: 정규식 단일 소스화 — draft.py의 NUM_RE를 직접 import.
# 수동 복사본 동기화 깨짐 방지.
# P10: normalize_num_text도 공유 (숫자-문자 사이 하이픈만 공백으로).
# P20: 스크립트 디렉토리를 path에 넣어 draft import가 standalone 실행에서도
# 되게 한다 (coverage.py·images.py와 같은 방식). 그래도 실패하면 아래
# fallback이 쓰인다 — fallback 패턴은 draft.NUM_RE와 동일하게 유지할 것.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from draft import NUM_RE as NUM_RE_VALIDATE
    from draft import normalize_num_text as _normalize_num_text
except ImportError:
    # standalone 실행 시 fallback (draft.py와 동일한 패턴)
    NUM_RE_VALIDATE = re.compile(
        r"(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:%|배|달러|조(?=원|달러|엔|유로|\d|\s|$|[,.\)\]\"])|억|만|천|점대|점|분기|분|시간|일|명|인|개)"
        r"|\$\d+(?:\.\d+)?\s*(?:B|M|K|T|billion|million|trillion)?(?![0-9A-Za-z])"
        r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:B|M|K|T)(?![0-9A-Za-z])"
        r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?\s*(?:million|billion|trillion|thousand|times)(?![0-9A-Za-z])"
        r"|(?<![A-Za-z0-9\-])\d+(?:\.\d+)?x(?![0-9A-Za-z])",
        re.IGNORECASE,
    )

    def _normalize_num_text(text: str) -> str:
        t = re.sub(r"(?<=\d)[-_](?=[A-Za-z])", " ", text or "")
        t = re.sub(r"(?<=\d),(?=\d)", "", t)
        # P26/P26b: 분수 마스킹 (draft.normalize_num_text와 동일 유지).
        t = re.sub(
            r"\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))*\s*분\s*의"
            r"(?=\s*\d+(?:\.\d+)?\s*(?:분|시간|일|초|개|명|건|회|달러|원|%|배|억|만|조|천))",
            "분수", t)
        t = re.sub(
            r"\d+(?:\.\d+)?(?:\s*(?:조|억|만|천|백|십))*\s*분\s*의\s*\d+(?:\.\d+)?",
            "분수", t)
        # P54: "1인당" 마스킹 (draft.normalize_num_text와 동일 유지).
        return re.sub(r"(?<![\d.,])1인당", "인당", t)


# P10: 크기(magnitude) 단위 → 10의 거듭제곱 지수.
_MAG_UNIT = {
    "b": 9, "billion": 9, "billions": 9,
    "m": 6, "million": 6, "millions": 6,
    "k": 3, "thousand": 3, "thousands": 3,
    "t": 12, "trillion": 12, "trillions": 12,
    "조": 12, "억": 8, "만": 4, "천": 3,
}

# P20: 개수 단위 — 크기만 같으면 같은 수로 본다. 입력 "35,000"(단위 없음)과
# 출력 "35,000개"가 표면이 달라 오탐됐다 (2026-11-11호 grok-build-leak:
# 6 attempt 중 5번 최종 차단). %, 배, 분기, 분, 시간, 일은 단위 자체가
# 의미라 투명화하지 않는다 (6%는 여전히 차단, 14일은 날짜로 대조).
_COUNT_UNITS = {"개", "명", "인", "건", "회", "대", "장", "곳", "편", "종", "점", "번"}


def _canon_num(s: str) -> str:
    """수치 표면을 정규화하여 비교 가능하게 만듦.

    P10: 크기(magnitude) 기반 통일.
    - $80B / 80 billion / 800억 → 전부 "mag:80000000000"
    - 통화기호($·달러) 제거, 숫자 사이 콤마 제거
    - %, 배, 명, 개 등 크기 단위가 아닌 것은 기존처럼 표면 비교 유지
    - 80억($80B의 1/10)은 여전히 차단됨 (크기가 다름)

    P11 문서화 (Claude 권장): 통화는 grounding하지 않는다.
    - $·달러를 제거하고 크기만 비교하므로 "$80B"(달러)와 "800억"(원)이
      같은 크기로 통과한다. 달러↔원 단위 오기(예: $80B를 800억원으로 씀)는
      이 게이트가 잡지 못한다 — 통화를 검증하려면 별도 통화 게이트가 필요하다.
    """
    t = str(s or "").strip().lower()
    t = t.replace("$", "").replace("달러", "")
    t = re.sub(r",(?=\d)", "", t)  # 숫자 사이 콤마 제거 ("1,200" → "1200")
    t = re.sub(r"\s+", "", t)
    m = re.match(r"^(\d+(?:\.\d+)?)([a-z가-힣]*)$", t)
    if m:
        num, unit = m.group(1), m.group(2)
        # P12: 단위 없는 순수 숫자도 크기로 통일한다. 안 그러면 입력 "30,000"과
        # 출력 "3만"이 "30000" vs "mag:30000"으로 어긋나 정확한 변환이 오탐된다.
        if unit == "":
            try:
                val = Decimal(num)
                return f"mag:{int(val.to_integral_value())}"
            except InvalidOperation:
                pass
        if unit in _MAG_UNIT:
            try:
                val = Decimal(num) * (Decimal(10) ** _MAG_UNIT[unit])
                return f"mag:{int(val.to_integral_value())}"
            except InvalidOperation:
                pass
        # P20: 개수 단위 투명화 (위 _COUNT_UNITS 주석 참조).
        if unit in _COUNT_UNITS:
            try:
                val = Decimal(num)
                return f"mag:{int(val.to_integral_value())}"
            except InvalidOperation:
                pass
        # P18b: 배수 표기 동등화. 입력 "20x"·"20 times"와 출력 "20배"는 같은
        # 배수인데 표면이 달라 미근거로 오탐됐다 (2026-11-10호 실측:
        # 허용 목록에 '20x', '20 times'가 있는데도 '20배'가 2 attempt 연속 차단).
        if unit in ("x", "times"):
            return f"{num}배"
    # 크기 단위가 아니면 기존 동작: 영문 단위 약어화 + 소문자 + 공백 제거
    t = re.sub(r"\bbillions?\b", "b", t)
    t = re.sub(r"\bmillions?\b", "m", t)
    t = re.sub(r"\bthousands?\b", "k", t)
    return t


# P18: 영어 분기 표기 (입력 스캔 전용). "Q3" / "3Q" / "third quarter" /
# "3rd quarter"를 한국어 "N분기" canon으로 연결한다.
_QUARTER_RE = re.compile(
    r"\bQ([1-4])\b"
    r"|\b([1-4])Q\b"
    r"|\b(first|second|third|fourth)\s+quarter\b"
    r"|\b([1-4])(?:st|nd|rd|th)\s+quarter\b",
    re.IGNORECASE,
)
_QUARTER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def _quarter_index(m: re.Match) -> int:
    for g in (m.group(1), m.group(2), m.group(4)):
        if g:
            return int(g)
    return _QUARTER_WORDS[m.group(3).lower()]


# P20: 월-일 날짜 표기 (입력 스캔 전용). "October 14" / "Oct. 14" /
# "14 October"를 한국어 "N일" canon으로 연결한다. 월 이름은 뉴스 텍스트에서
# 대문자로 시작하므로 IGNORECASE를 쓰지 않는다 ("May"가 조동사 may와
# 섞이지 않게 한다).
_MONTHS = (
    r"(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|"
    r"Oct|Nov|Dec)"
)
_MONTH_DAY_RE = re.compile(
    rf"\b{_MONTHS}\.?\s+(\d{{1,2}})\b"
    rf"|\b(\d{{1,2}})\s+(?:of\s+)?{_MONTHS}\b"
)

# P59: 영어 요일명 → weekday() 인덱스 (월요일=0).
_WEEKDAY_INDEX = {
    "Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3,
    "Friday": 4, "Saturday": 5, "Sunday": 6,
}

# P20: 영어 수 단어 (입력 스캔 전용). "one"은 대명사 용법이 압도적이라 제외.
_NUM_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_NUM_WORD_RE = re.compile(
    r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b",
    re.IGNORECASE,
)

# P41: 영어 점수 표기 (입력 스캔 전용). "(CVSS score: 9.8)"의 소수는 뒤에
# 단위가 없어 NUM_RE가 잡지 못하지만, LLM이 "9.8점"으로 옮기는 것은 정확한
# 변환이다 (2026-11-26·27호 Drupal Fail2Install — 사흘 연속 같은 오탐이
# attempt를 소모했다. 출처 요약에 실재하는 수치였음이 아티팩트로 확정).
# 점수 문맥(cvss·score·rating·grade 등) 안에서 등장한 소수와 "N/10" 평점
# 표기만 canon으로 연결한다 — 버전 번호("version 11.2") 같은 무관한 소수를
# 허용 집합에 넣지 않기 위해 문맥을 한정한다 (P18b·P20과 같은 방식).
_SCORE_DEC_RE = re.compile(
    r"(?:cvss|score|scored|rating|rated|grade)\b[^\d]{0,25}?(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_OUT_OF_TEN_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*/\s*10\b")

# P24: 합성 표기 "A+B" (입력 스캔 전용). "90+30"처럼 +로 묶인 두 숫자는
# 각 숫자 뒤에 단위가 없어 NUM_RE가 잡지 못한다. 단위는 합성 표기 바로
# 뒤에 붙은 단위(_PAIR_UNIT_RE), 또는 같은 입력 텍스트에서 구성 숫자가
# 단위와 함께 등장할 때의 단위(_PAIR_COMP_UNIT_RE)를 전파해 정한다.
_PLUS_PAIR_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*\+\s*(\d[\d,]*(?:\.\d+)?)")
_PAIR_UNIT_RE = re.compile(
    r"\s*-?\s*(days?|hours?|hrs?|minutes?|mins?|percent|%|일|시간|분)",
    re.IGNORECASE,
)
_PAIR_COMP_UNIT_RE = (
    r"(?<![\d.]){v}\s*(days?|hours?|hrs?|minutes?|mins?|percent|%|일|시간|분)"
)
_PAIR_UNIT_MAP = {
    "day": "일", "days": "일",
    "hour": "시간", "hours": "시간", "hr": "시간", "hrs": "시간",
    "minute": "분", "minutes": "분", "min": "분", "mins": "분",
    "percent": "%", "%": "%", "일": "일", "시간": "시간", "분": "분",
}


def _pair_unit_canon(token: str) -> str:
    return _PAIR_UNIT_MAP.get(str(token or "").lower(), "")


def _input_number_count(a: dict, collected_by_url: dict | None) -> int | None:
    """analysis 입력(summary)에 있던 검증기 통과 수치 후보 수.

    P2 (패널 만장일치): 입력에 숫자가 2개 미만이면 LLM이 numbers 슬롯을
    채울 수 없으므로, 조건부로 생략률 계산에서 제외(excused)한다.
    조인 불가(--collected 없음·URL 불일치)면 None → fail-closed(제외 안 함).
    """
    if not collected_by_url:
        return None
    cand: set[str] = set()
    matched = False
    for s in a.get("sources") or []:
        if not isinstance(s, dict):
            continue
        it = collected_by_url.get(url_core(str(s.get("url") or "")))
        if it is None:
            continue
        matched = True
        cand.update(m.group(0) for m in NUM_RE_VALIDATE.finditer(_normalize_num_text(it.get("summary") or "")))
    if not matched:
        return None
    return len(cand)


def _scan_allowed_numbers(a: dict, collected_by_url: dict | None):
    """허용 수치 집합 스캔: (canon 집합, 허용 표면 원문, 조인 여부).

    P7 (Claude Critical): 출력 수치가 입력 summary에 실제로 있는지 대조.
    P8: grounding 범위 확장 + 단위 정규화. 범위는 인용 출처 아이템에
    같은 이야기 아이템(P26 엄격 기준)·LLM 가시 페이로드 아이템(P27)을
    더한 것으로, NUMBERS-UNGROUNDED 판정과 본문 수리 가드가 공유한다.
    조인 불가(collected_by_url=None·URL 불일치)면 matched=False.
    """
    if not collected_by_url:
        return set(), [], False
    # 입력 title+summary들의 수치 집합 (P8: _canon_num 정규화)
    # P8: 하이픈을 공백으로 전처리한 뒤 매칭 (예: "120-billion" → "120 billion")
    input_nums: set[str] = set()
    allowed_raw: list[str] = []
    matched = False
    scan_items: list[dict] = []
    seen_cores: set[str] = set()
    for s in a.get("sources") or []:
        if not isinstance(s, dict):
            continue
        core = url_core(str(s.get("url") or ""))
        it = collected_by_url.get(core)
        if it is None or core in seen_cores:
            continue
        matched = True
        seen_cores.add(core)
        scan_items.append(it)
    if not matched:
        return set(), [], False
    # P26: 허용 집합을 같은 스토리 그룹의 수집 아이템까지 넓힌다.
    # analysis 출처에 없는 교차보도 아이템의 수치가 본문에 정확히 번역돼도
    # 차단되던 오탐 (2026-11-19호: $81.3 Billion → 813억이 미근거 차단).
    # 그룹 판정은 cluster.story_groups와 동일 기준이며, 같은 이야기의
    # 다른 매체 보도만 넓힌다 (무관 이야기는 흡수하지 않는다).
    # P26b (재리뷰 지적): 그룹 병합(Jaccard 0.28)은 정렬용 근사치라
    # 같은 회사 다른 사건도 묶인다 (SearchGPT vs Sora 0.40 실측).
    # 확장에는 엄격 기준을 적용한다 — 후보가 자체 출처 아이템과 제목
    # 토큰을 3개 이상 공유할 때만 허용한다 (짧은 제목은 2개 공유로
    # 임계값을 넘기 때문이다). 유입 상한 2개.
    try:
        from cluster import story_groups as _story_groups
        from cluster import _story_tokens as _story_toks
        _own_toks = [_story_toks(str(it.get("title") or ""))
                     for it in scan_items]
        _added = 0
        for _g in _story_groups(list(collected_by_url.values())):
            if _added >= 2:
                break
            _gcores = {url_core(str(x.get("url") or "")) for x in _g["items"]}
            if not (_gcores & seen_cores):
                continue
            for _x in _g["items"]:
                if _added >= 2:
                    break
                _xc = url_core(str(_x.get("url") or ""))
                if _xc in seen_cores:
                    continue
                _xt = _story_toks(str(_x.get("title") or ""))
                if not any(len(_xt & _ot) >= 3 for _ot in _own_toks):
                    continue
                seen_cores.add(_xc)
                scan_items.append(_x)
                _added += 1
    except Exception:
        pass
    # P27: 페이로드 확장 — LLM이 실제로 본 입력(버킷 페이로드)에서 온
    # 정확한 수치까지 차단되던 오탐 (2026-11-20호 run 44656448099:
    # "starts trading" 요약의 $111.50·$83·$1.5T가 본문에 쓰였으나,
    # 그 아이템이 출처에서 빠져 NUMBERS-UNGROUNDED로 3 attempt 전부 실패).
    # 스토리 그룹이 쪼개져 P26 확장이 닿지 않는 경우를 다룬다 — 차단된
    # 세 아이템(WSJ $1.5T·Verge $111·TC $83)은 전부 싱글턴 그룹이라
    # 그룹 소속 조건에서 이미 막히므로, 토큰 기준 완화(3→2)만으로는
    # 아무것도 고쳐지지 않는다 (11/20 수집본 실측).
    # 범위는 LLM 가시 입력(버킷당 최대 6개 대표)으로 한정하고, analysis
    # ID 토큰(브리핑 슬러그)과 제목 토큰을 1개 이상 공유하는 아이템만
    # 허용한다. 조건 4종 (모두 충족해야 허용):
    # (a) LLM 가시 입력 — 그 analysis 버킷의 페이로드(최대 6개 대표)에
    #     들어 있을 것. LLM이 보지 못한 아이템의 수치는 허용하지 않는다.
    # (b) 이야기 일치 — 제목 토큰이 analysis ID 토큰(브리핑 슬러그)과
    #     1개 이상 공유할 것 (SearchGPT vs Sora: Sora는 id "searchgpt"와
    #     공유 토큰 0이라 차단).
    # (c) 확증 — 공유 토큰이 analysis의 인용 출처 제목에도 있을 것.
    #     ID의 일반어("agent")만으로 다른 이야기가 붙는 것을 막는다
    #     (2026-11-20호: Gemini 분석에 MS PyPI 아이템이 "agent" 공유로
    #     붙을 뻔했다 — 인용 출처 제목에는 "agent"가 없다).
    # (d) P26과 역할 분리 — 같은 스토리 그룹 아이템은 P26의 엄격 기준
    #     (제목 토큰 3개 이상 공유)이 판단한다. P27은 그룹이 쪼개진
    #     경우만 다룬다 (deepmind-robotics vs quantum: 같은 그룹이라
    #     P26 기준(공유 2개)으로 차단 유지).
    # 잔존 리스크: 페이로드 대표인 같은 회사 다른 이야기 아이템이 ID
    # 토큰을 공유하면 누출될 수 있다. 페이로드 6개 상한이 노출을 제한한다.
    try:
        from draft import payload_items as _payload_items
        from cluster import cluster as _cluster
        from cluster import _story_tokens as _story_toks27
        _buckets27 = _cluster(list(collected_by_url.values()))
        _b_of27: dict[int, str] = {}
        for _bn27, _bits27 in _buckets27.items():
            for _x27 in _bits27:
                _b_of27[id(_x27)] = _bn27
        from collections import Counter as _Counter27
        _bc27 = _Counter27(_b_of27.get(id(_it27), "other")
                            for _it27 in scan_items)
        _bucket27 = _bc27.most_common(1)[0][0] if _bc27 else "other"
        _idtoks27 = _story_toks27(str(a.get("id") or ""))
        if _idtoks27:
            _grp_of27: dict[str, int] = {}
            _own_grps27: set[int] = set()
            for _gi27, _g27 in enumerate(_story_groups(
                    list(collected_by_url.values()))):
                for _x27 in _g27["items"]:
                    _xc27 = url_core(str(_x27.get("url") or ""))
                    _grp_of27[_xc27] = _gi27
                    if _xc27 in seen_cores:
                        _own_grps27.add(_gi27)
            _own_toks27: set[str] = set()
            for _it27 in scan_items:
                _own_toks27 |= _story_toks27(str(_it27.get("title") or ""))
            for _pit27, _pcov27 in _payload_items(
                    _buckets27.get(_bucket27, [])):
                _pc27 = url_core(str(_pit27.get("url") or ""))
                if _pc27 in seen_cores:
                    continue
                if _grp_of27.get(_pc27) in _own_grps27:
                    continue  # (d) 같은 그룹은 P26 기준이 판단한다
                _shared27 = (_story_toks27(str(_pit27.get("title") or ""))
                             & _idtoks27)
                if not _shared27:
                    continue  # (b) ID 토큰 공유 없음
                if not (_shared27 & _own_toks27):
                    continue  # (c) 인용 출처 제목으로 확증 안 됨
                seen_cores.add(_pc27)
                scan_items.append(_pit27)
    except Exception:
        pass
    for it in scan_items:
        # P54: 인용 아이템 발행일의 '일' 숫자 허용. payload의 published_ko
        # ("12/12 05:16")를 본 LLM이 "12월 12일 보도했습니다"로 옮기는 것은
        # 정확한 변환인데, 허용 집합은 title+summary만 스캔해 "12일"이
        # 미근거로 차단됐다 (2026-12-13호 attempt 2, 두 분석 동시 차단).
        # P20 월-일 브리지와 같은 성격 — 날짜 숫자는 기간 표기와 구분할 수
        # 없다는 잔존 리스크도 같다.
        _pm = re.match(r"^\d{4}-\d{2}-(\d{2})", str(it.get("published") or ""))
        if _pm:
            _day = f"{int(_pm.group(1))}일"
            if _day not in input_nums:
                input_nums.add(_day)
                allowed_raw.append(str(it.get("published"))[:10])
        item_texts: list[str] = []
        # P8: title도 스캔 (payload에 title이 들어가므로)
        for text in (it.get("title") or "", it.get("summary") or ""):
            text = _normalize_num_text(text)
            item_texts.append(text)
            for m in NUM_RE_VALIDATE.finditer(text):
                raw = m.group(0)
                norm = _canon_num(raw)
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(raw)
            # P12b: 단위 없는 큰 수 보강. 영어 입력 "30,000 employees"는 단위가
            # 없어 NUM_RE에 안 잡히지만, LLM이 "3만"으로 변환해 쓰면 근거가
            # 있는데도 오탐됐다. 입력 스캔에서만 4자리 이상 순수 숫자를
            # 크기 값으로 추가한다 (출력 쪽 패턴은 건드리지 않는다).
            for m in re.finditer(r"(?<![\d.,])\d{4,}(?![\d.,])", text):
                norm = _canon_num(m.group(0))
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P18: 영어 분기 표기 보강. 입력의 "Q3"·"third quarter"는 숫자가
            # 없어 NUM_RE에 안 잡히지만, LLM이 "3분기"로 번역해 쓰는 것은
            # 정확한 변환이다. 그런데 출력 스캔이 "3분기"에서 "3분"(분 단위)을
            # 뽑아 미근거로 오탐했다 (2026-11-03호: 3 attempt 전부 이 오탐이
            # 재발해 발행 실패). 분기 canon은 출력 표면 "N분기"와 같은 형태로
            # 입력 집합에 넣는다. 실제 "3분"(분)과는 canon이 달라 섞이지 않는다.
            for m in _QUARTER_RE.finditer(text):
                norm = f"{_quarter_index(m)}분기"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P18b: 영어 단위 단어형 보강 (전부 2026-11-10호 실측 오탐).
            # NUM_RE는 기호·한국어 단위만 잡아, 영어 단어형 단위는 입력에
            # 있어도 집합에 못 들어갔고 LLM의 정확한 한국어 변환이 차단됐다.
            # 입력 스캔에서만 한국어 canon으로 연결한다 (출력 추출은 불변).
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:percent|per\s?cent)\b", text, re.IGNORECASE):
                norm = f"{m.group(1)}%"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|min)\b", text, re.IGNORECASE):
                norm = f"{m.group(1)}분"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|hr)\b", text, re.IGNORECASE):
                norm = f"{m.group(1)}시간"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # 관사+시간 단위는 수량 1이 확정적 ("nearly an hour" → "약 1시간").
            # half/quarter가 앞선 경우는 제외한다.
            for m in re.finditer(r"(?<!half )(?<!quarter )\ban?\s+hour\b", text, re.IGNORECASE):
                if "1시간" not in input_nums:
                    input_nums.add("1시간")
                    allowed_raw.append(m.group(0))
            for m in re.finditer(r"(?<!half )(?<!quarter )\ban?\s+minute\b", text, re.IGNORECASE):
                if "1분" not in input_nums:
                    input_nums.add("1분")
                    allowed_raw.append(m.group(0))
            # 숫자 없는 단수 magnitude 단어 ("per million input tokens" →
            # "100만 토큰당"). 같은 텍스트에 숫자형("2.2 million")이 있으면
            # 그쪽이 정확하므로 bare 보강은 건너뛴다. 복수형(millions)은
            # \b 경계에서 걸러진다.
            if not re.search(r"\d\s*million", text, re.IGNORECASE):
                for m in re.finditer(r"\bmillion\b", text, re.IGNORECASE):
                    if "mag:1000000" not in input_nums:
                        input_nums.add("mag:1000000")
                        allowed_raw.append(m.group(0))
            if not re.search(r"\d\s*billion", text, re.IGNORECASE):
                for m in re.finditer(r"\bbillion\b", text, re.IGNORECASE):
                    if "mag:1000000000" not in input_nums:
                        input_nums.add("mag:1000000000")
                        allowed_raw.append(m.group(0))
            # P20: 월-일 날짜 표기. 입력 "between October 14 and October 26"은
            # NUM_RE에 안 잡히지만 LLM이 "14일, 26일"로 쓰는 것은 정확한
            # 변환이다 (2026-11-11호 qubole: 입력 수치 0개인데 출력 날짜가
            # 차단됐다). "N일" canon으로 연결한다. "May"는 월 이름일 때만
            # 잡히도록 대문자로 시작하는 형태만 매칭한다.
            for m in _MONTH_DAY_RE.finditer(text):
                day = m.group(1) or m.group(2)
                norm = f"{int(day)}일"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P20: 기간 표기 "14 days" → "14일" (P18b 분/시간과 같은 방식).
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*days?\b", text, re.IGNORECASE):
                norm = f"{m.group(1)}일"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P59: 규모 약어 "mn/mln"(백만)·"bn/bln"(십억) 보강 (입력
            # 스캔 전용). 2026-12-23호 attempt 3은 hard 게이트가
            # NUMBERS-UNGROUNDED '7,500만' 하나뿐이었다 — 인용 출처
            # 제목이 "AT&T to invest $75 mn in cybersecurity..."인데
            # NUM_RE가 "$75"까지만 잡아 mag:75가 됐고, 정확한 환산
            # 7,500만(mag:75000000)이 미근거로 차단됐다. 같은 수집본에
            # "8.5 mn people's personal data"도 있었다.
            for m in re.finditer(
                    r"(?<![\d.,])(\d+(?:\.\d+)?)\s*(mn|mln|bn|bln)\b",
                    text, re.IGNORECASE):
                scale = 6 if m.group(2).lower() in ("mn", "mln") else 9
                try:
                    val = Decimal(m.group(1)) * (Decimal(10) ** scale)
                    norm = f"mag:{int(val.to_integral_value())}"
                except InvalidOperation:
                    continue
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P59: 요일명 → 날짜 '일' 숫자 보강 (입력 스캔 전용).
            # 2026-12-23호 attempt 2는 hard 게이트가 '21일' 하나뿐이었다
            # — 출처 요약 "Apple on Monday released...", 발행일
            # 2026-12-22(화)이라 LLM의 "12월 21일 월요일"은 정확한
            # 변환인데 요일명에는 숫자가 없어 차단됐다. 발행일 기준
            # 가장 최근 해당 요일(발행일 포함)의 '일' 숫자로 연결한다.
            # 미래 요일(next/by/before Monday 등)은 연결하지 않는다.
            _pub59 = re.match(r"^(\d{4})-(\d{2})-(\d{2})",
                              str(it.get("published") or ""))
            if _pub59:
                try:
                    _pub_date59 = datetime(
                        int(_pub59.group(1)), int(_pub59.group(2)),
                        int(_pub59.group(3))).date()
                except ValueError:
                    _pub_date59 = None
                if _pub_date59 is not None:
                    for m in re.finditer(
                            r"\b(Monday|Tuesday|Wednesday|Thursday|"
                            r"Friday|Saturday|Sunday)\b", text):
                        _before59 = text[max(0, m.start() - 16):m.start()]
                        if re.search(
                                r"\b(next|coming|upcoming|by|before|"
                                r"until|through)\s+$",
                                _before59, re.IGNORECASE):
                            continue
                        _wd59 = _WEEKDAY_INDEX[m.group(1)]
                        _delta59 = (_pub_date59.weekday() - _wd59) % 7
                        _day59 = (_pub_date59
                                  - timedelta(days=_delta59)).day
                        norm = f"{_day59}일"
                        if norm not in input_nums:
                            input_nums.add(norm)
                            allowed_raw.append(m.group(0))
            # P20: 영어 수 단어. "Each of the seven co-founders" → 7.
            # "one"은 대명사 용법("one of the...")이 압도적이라 제외한다.
            for m in _NUM_WORD_RE.finditer(text):
                norm = f"mag:{_NUM_WORDS[m.group(0).lower()]}"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P20: 작은 수 + 뒤따르는 단어 ("All 7 Anthropic founders" → 7).
            # 4자리 이상은 P12b가 담당. 날짜("Nov 7")·버전("GPT-4" 뒤 숫자)은
            # 뒤에 단어가 없을 때 제외되고, 소수점 뒤 숫자도 제외된다.
            for m in re.finditer(r"(?<![\d.])(\d{1,3})(?=\s+[A-Za-z])", text):
                norm = f"mag:{int(m.group(1))}"
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            # P41: 영어 점수 소수 보강 (위 _SCORE_DEC_RE 주석 참조). 입력
            # 스캔에서만 점수 문맥의 소수를 canon으로 연결한다 (출력 추출은
            # 불변). _canon_num("9.8")과 _canon_num("9.8점")이 같은
            # mag 값이라 표면 쌍이 맞는다.
            for m in _SCORE_DEC_RE.finditer(text):
                norm = _canon_num(m.group(1))
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
            for m in _OUT_OF_TEN_RE.finditer(text):
                norm = _canon_num(m.group(1))
                if norm not in input_nums:
                    input_nums.add(norm)
                    allowed_raw.append(m.group(0))
        # P24: 합성 표기 "A+B" 분해. 입력 "90+30 disclosure policy"는 구성
        # 숫자 뒤에 단위가 없어 위 스캔들이 "90"을 잡지 못했고, LLM이
        # "90일 유예 후 추가 30일"로 정확히 풀어쓰자 "90일"이 미근거로
        # 차단됐다 (2026-11-17호 run #99, attempt 1~3 공통 오탐).
        # 원문에 명시된 "A+B" 패턴에서만 구성 숫자를 허용한다 — 임의의
        # 숫자 쌍을 합성하지는 않는다. 단위는 합성 표기 뒤에 붙은 단위,
        # 또는 같은 입력에서 구성 숫자가 단위와 함께 등장할 때의 단위를
        # 두 구성 숫자 모두에 전파한다. 단위를 확정할 수 없으면 넣지
        # 않는다 (단위 없는 합성만으로 단위 있는 출력을 근거로 삼지 않음).
        joined_text = " ".join(item_texts)
        for pm in _PLUS_PAIR_RE.finditer(joined_text):
            comps = [g.replace(",", "") for g in (pm.group(1), pm.group(2))]
            units: set[str] = set()
            um = _PAIR_UNIT_RE.match(joined_text, pm.end())
            if um:
                units.add(_pair_unit_canon(um.group(1)))
            for v in comps:
                for um2 in re.finditer(
                        _PAIR_COMP_UNIT_RE.format(v=re.escape(v)),
                        joined_text, re.IGNORECASE):
                    units.add(_pair_unit_canon(um2.group(1)))
            if not units:
                continue
            for v in comps:
                for u in sorted(units):
                    norm = f"{v}{u}"
                    if norm not in input_nums:
                        input_nums.add(norm)
            if pm.group(0) not in allowed_raw:
                allowed_raw.append(pm.group(0))
    # P43: 만 단위 내림 표기 보강 (입력 스캔 전용).
    # 2026-11-29호 attempt 2는 hard 게이트가 NUMBERS-UNGROUNDED '11만'
    # 하나뿐이었다 — 입력에 113,855명·113,000명이 있는데 LLM이 "11만 명
    # 이상"으로 내림해 쓰자 차단됐고, 그 바람에 attempt 3이 새로 4개 hard
    # 게이트(QUOTA-001·DUP-001·BODY-TOTAL·NUMBERS-UNGROUNDED)를 만들어
    # 발행이 3일째 멈췄다 (sidecar: hard 1건·warn 20건).
    # "11만 3,855명"은 normalize가 113855으로 합성해 통과하지만 단독
    # "11만"은 mag:110000이라 허용 집합에 없다. 한국어 뉴스에서
    # 113,855명 → "11만 명 이상"은 표준적인 내림 표기이므로, 입력 정수
    # 10,000 이상마다 만 단위 내림값(mag:(V//10000)*10000)도 허용한다.
    # 출력 추출은 불변. 천 단위 내림("11만 3천")은 normalize 합성으로
    # 이미 113000과 맞물리고, 10,000 미만 수는 내림하지 않는다.
    for _c in list(input_nums):
        if not _c.startswith("mag:"):
            continue
        try:
            _v = int(_c[4:])
        except ValueError:
            continue
        if _v >= 10000:
            input_nums.add(f"mag:{(_v // 10000) * 10000}")
    return input_nums, allowed_raw, True


def allowed_number_canons(a: dict, collected_by_url: dict | None) -> set[str] | None:
    """NUMBERS-UNGROUNDED 판정과 같은 범위의 허용 수치 canon 집합.

    draft 본문 수리(덧붙이기)가 validate와 같은 잣대로 후보 문장의
    수치를 거르기 위해 공유한다. 인용 출처에 조인할 수 없으면 None —
    호출측은 기존 본문 표기만으로 보수적으로 판정한다."""
    nums, _raw, matched = _scan_allowed_numbers(a, collected_by_url)
    return nums if matched else None


def _issue_number_context(analyses: list[dict],
                          collected_by_url: dict | None) -> list[tuple]:
    """analysis별 (허용 집합, 허용 원문, 조인 여부, 교차 허용 집합).

    P54: 같은 호 다른 analysis가 자기 근거로 이미 밝힌 수치를 교차
    인용하는 경우를 허용한다. 2026-12-13호에서 버진애틀랜틱·LOT
    분석이 같은 APEXX 침해의 라이언에어 피해 "약 50만 명"을 비교로
    인용했는데, 그 수치는 같은 호 라이언에어 분석 본문에 근거와 함께
    실려 있는데도 인용 쪽 출처 범위를 벗어나 차단됐다 (두 실행
    attempt 1~2 공통). 조건은 둘 다 충족할 때만이다 — 다른 analysis의
    본문·불릿·시사점·extra에 실제로 등장할 것, 그리고 그 analysis의
    허용 집합(자기 입력 근거)에 있을 것. 호 어디에도 근거 없이 등장한
    수치나, 입력에만 있고 호가 밝히지 않은 수치는 여전히 차단된다.
    """
    scans = [_scan_allowed_numbers(a, collected_by_url) for a in analyses]
    grounded_stated: list[set[str]] = []
    for a, (nums, _raw, matched) in zip(analyses, scans):
        stated: set[str] = set()
        if matched:
            for field in ("bullets", "body", "takeaway", "extra"):
                v = a.get(field)
                text = (" ".join(str(x) for x in v)
                        if isinstance(v, list) else str(v or ""))
                for m in NUM_RE_VALIDATE.finditer(_normalize_num_text(text)):
                    c = _canon_num(m.group(0))
                    if c in nums:
                        stated.add(c)
        grounded_stated.append(stated)
    out = []
    for i, (nums, raw, matched) in enumerate(scans):
        extra: set[str] = set()
        for j, g in enumerate(grounded_stated):
            if j != i:
                extra |= g
        out.append((nums, raw, matched, extra))
    return out


def _numbers_grounded_detail(a: dict, collected_by_url: dict | None,
                             _scan: tuple | None = None,
                             extra_allowed: set[str] | None = None) -> dict:
    """P9: 수치 근거 대조의 상세 진단 (feedback sidecar용). 허용 집합은
    _scan_allowed_numbers가 만들고, 여기서는 출력 수치와 대조만 한다.
    P54: _scan/extra_allowed는 _issue_number_context가 미리 계산해 넘긴다
    (스캔 재계산 방지 + 교차 인용 허용)."""
    out: dict = {"grounded": True, "joined": False, "bad": [], "allowed_raw": []}
    if _scan is not None:
        input_nums, allowed_raw, matched = _scan
        input_nums = set(input_nums)
    else:
        input_nums, allowed_raw, matched = _scan_allowed_numbers(
            a, collected_by_url)
    if extra_allowed:
        input_nums |= extra_allowed
    if not matched:
        return out
    out["joined"] = True
    out["allowed_raw"] = allowed_raw
    # 출력 수치 추출 — 필드별 (위치 추적용). P8: extra 포함.
    def _field_text(field: str) -> str:
        v = a.get(field)
        if isinstance(v, list):
            return " ".join(str(x) for x in v)
        return str(v or "")
    bad_map: dict[str, dict] = {}
    for field in ("bullets", "body", "takeaway", "extra"):
        ftext = _normalize_num_text(_field_text(field))
        for m in NUM_RE_VALIDATE.finditer(ftext):
            raw = m.group(0)
            norm = _canon_num(raw)
            if norm not in input_nums:
                if norm not in bad_map:
                    bad_map[norm] = {"raw": raw, "fields": []}
                if field not in bad_map[norm]["fields"]:
                    bad_map[norm]["fields"].append(field)
    out["bad"] = list(bad_map.values())
    out["grounded"] = len(out["bad"]) == 0
    return out


def _numbers_grounded(a: dict, collected_by_url: dict | None,
                      _scan: tuple | None = None,
                      extra_allowed: set[str] | None = None,
                      ) -> tuple[bool, list[str]]:
    """P9 이전 API 호환 래퍼. 반환: (grounded 여부, 입력에 없는 수치 목록)."""
    d = _numbers_grounded_detail(a, collected_by_url, _scan=_scan,
                                 extra_allowed=extra_allowed)
    return d["grounded"], [b["raw"] for b in d["bad"]]


def collect_structured_errors(issue: dict, collected_by_url: dict | None) -> list[dict]:
    """P9: 피드백 주입용 구조화 에러 리포트 (feedback sidecar 소스).

    반환 형식: [{code, analysis_index, analysis_id, fields, bad, allowed_raw, domains}]
    - bad: 차단된 수치 (피드백 렌더링 시에는 앵커 방지용으로 제외하고 allowed만 사용)
    P11: SOURCES-MISSING · NUMBERS-UNGROUNDED 외에 EMPTY-001 · TPL-001 ·
    TAKEAWAY-DUP · TAKEAWAY-TPL · QUOTA-001도 수집한다.
    P15: ANALYSIS-COUNT (분석 개수 하한 미달 + analysis 없는 briefing id) 추가.
    P24: KEYNUMS-SEMANTIC (keynums 의미 오류) 추가.
    """
    errors: list[dict] = []
    for first, repeated in headline_collisions(issue):
        errors.append({
            "code": "HEADLINE-DUP",
            "fields": [f"{section}[{index}].{field}" for section, index, field in (first, repeated)],
        })
    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    # P15: 분석 개수 하한 미달 — 어느 briefing에 analysis가 없는지까지 실어
    # 다음 attempt가 정확히 그 항목을 채우게 한다.
    _briefs = [b for b in (issue.get("briefing") or []) if isinstance(b, dict)]
    _req = required_analysis_count(len(_briefs))
    if len(analyses) < _req:
        _have = {a.get("id") for a in analyses}
        errors.append({
            "code": "ANALYSIS-COUNT",
            "n_analysis": len(analyses),
            "n_briefing": len(_briefs),
            "required": _req,
            "missing_ids": [b.get("id") for b in _briefs if b.get("id") not in _have],
        })
    # P42: 빈 briefing summary — check()의 hard 판정과 같은 불변조건을
    # 피드백용 구조화 에러로도 남긴다 (draft의 SCHEMA-001 sidecar와 같은
    # 코드·문구라 render_feedback가 그대로 렌더링한다). fail-soft로
    # validate까지 온 attempt가 왜 실패했는지 다음 attempt에 닿게 한다.
    for i, b in enumerate(_briefs):
        if not str(b.get("summary") or "").strip():
            errors.append({
                "code": "SCHEMA-001",
                "message": f"briefing[{i + 1}] (id={b.get('id')}): summary 누락 — headline 복제 금지",
            })
    # P44: keynums 개수 스키마 오류 — check()의 bag에만 있어 sidecar·피드백·
    # 실패 리포트에 안 보이는 공백. 2026-11-28 2슬롯 attempt 3은 hard 게이트
    # 0건인데 keynums 2개로 스키마 실패해 발행이 죽었다 (run 46109160836).
    # P42의 SCHEMA-001과 같은 패턴으로 sidecar에 실어 피드백·리포트로 연결한다.
    _nk = issue.get("keynums") or []
    if not (3 <= len(_nk) <= 16):
        errors.append({
            "code": "SCHEMA-KEYNUMS",
            "n_keynums": len(_nk),
            "required": "3–16",
        })
    # P10c: sources 누락 — 재시도 피드백용. LLM이 sources 키를 통째로 생략하는
    # 회귀(10/22: 3회 시도 전부 need ≥1 탈락)에 대응. hollow는 검증 실패이므로
    # 다음 시도에서 고치도록 피드백에 포함한다.
    for i, a in enumerate(analyses):
        srcs = [s for s in (a.get("sources") or [])
                if isinstance(s, dict) and str(s.get("url") or "").startswith("http")]
        if not srcs:
            errors.append({
                "code": "SOURCES-MISSING",
                "analysis_index": i,
                "analysis_id": a.get("id"),
            })
    # P31: 영어 규모 단위 잔존 — draft의 결정적 환산(convert_issue_units)이
    # 1차 방어선이고, 이 코드는 환산이 건드리지 않는 자리(코드 구간 등)에
    # 남은 표기를 재시도 피드백으로 알리는 안전망이다. hard 게이트가 아니라
    # 피드백 코드만 둔다 (SOURCES-THIN과 같은 방식).
    for i, a in enumerate(analyses):
        texts = [str(a.get("title") or ""), str(a.get("takeaway") or "")]
        for key in ("bullets", "body"):
            v = a.get(key)
            if isinstance(v, list):
                texts.extend(str(x) for x in v)
        samples: list[str] = []
        for t in texts:
            for m in _EN_UNIT_RESIDUE_RE.finditer(t):
                s = m.group(0).strip()
                if s and s not in samples:
                    samples.append(s)
                if len(samples) >= 3:
                    break
            if len(samples) >= 3:
                break
        if samples:
            errors.append({
                "code": "UNIT-EN",
                "analysis_index": i,
                "analysis_id": a.get("id"),
                "samples": samples,
            })
    # P22 (5차 평가 P4c): 출처 얇음 — coverage≥2인 이야기인데 출처가 1개뿐이면
    # 재시도 피드백으로 교차보도 보충을 유도한다. hard 게이트가 아니라 피드백
    # 코드만 둔다. coverage=1 단독·kind=doc 단독은 제외(억지 패딩·결호 방지).
    # coverage는 수집 스냅샷의 story_groups에서 도출한다 (cluster.item_coverage).
    if collected_by_url:
        try:
            from cluster import item_coverage
            _cov_map = item_coverage(list(collected_by_url.values()))
        except Exception:
            _cov_map = {}
        for i, a in enumerate(analyses):
            srcs = [s for s in (a.get("sources") or [])
                    if isinstance(s, dict) and str(s.get("url") or "").startswith("http")]
            if len(srcs) != 1:
                continue
            if (srcs[0].get("kind") or "") == "doc":
                continue
            cov = 0
            for s in srcs:
                it = collected_by_url.get(url_core(str(s.get("url") or "")))
                if it is not None:
                    cov = max(cov, _cov_map.get(id(it), 0))
            if cov >= 2:
                errors.append({
                    "code": "SOURCES-THIN",
                    "analysis_index": i,
                    "analysis_id": a.get("id"),
                    "coverage": cov,
                })
    # P23 (5차 평가 P5): 본문 밀도 부족 — 600자 미만이면 sidecar에 실어
    # 다음 attempt 피드백으로 연결한다. 수집 자체는 attempt와 무관하게
    # 항상 한다 (최종 attempt에서도 기록으로 남는다).
    for i, a in enumerate(analyses):
        _body = a.get("body", "")
        _btext = " ".join(_body) if isinstance(_body, list) else str(_body)
        if _btext and len(_btext) < 600:
            errors.append({
                "code": "BODY-TOTAL",
                "analysis_index": i,
                "analysis_id": a.get("id"),
                "length": len(_btext),
                "required": 600,
                "deficit": 600 - len(_btext),
                "paragraph_lengths": [
                    len(x) for x in (_body if isinstance(_body, list) else [_body])
                    if isinstance(x, str)
                ],
            })
    _num_ctx = _issue_number_context(analyses, collected_by_url)
    for i, a in enumerate(analyses):
        status = _slot_status(a)
        if not status["numbers"]:
            continue
        _nums, _raw, _matched, _extra = _num_ctx[i]
        d = _numbers_grounded_detail(
            a, collected_by_url, _scan=(_nums, _raw, _matched),
            extra_allowed=_extra)
        if not d["joined"] or d["grounded"]:
            continue
        fields = sorted({f for b in d["bad"] for f in b["fields"]})
        domains = sorted({
            extract_domain(str(s.get("url") or ""))
            for s in (a.get("sources") or [])
            if isinstance(s, dict) and s.get("url")
        })
        errors.append({
            "code": "NUMBERS-UNGROUNDED",
            "analysis_index": i,
            "analysis_id": a.get("id"),
            "fields": fields,
            "bad": [b["raw"] for b in d["bad"]],
            "allowed_raw": d["allowed_raw"],
            "domains": domains,
        })
    # P11 (Grok 권장): 피드백 커버리지 확대 — EMPTY-001 / TPL-001 /
    # TAKEAWAY-DUP / TAKEAWAY-TPL / QUOTA-001도 sidecar에 싣는다.
    # 판정은 기존 게이트(check_p0 / check_source_quota)를 그대로 재사용해
    # 게이트와 피드백이 어긋나지 않게 하고, 에러 문자열에서 코드·위치만 구조화한다.
    # 앵커 방지: TPL-001의 해당 문구는 sidecar에 싣지 않는다 (render_feedback도 인용 안 함).
    p0_errors, _ = check_p0(issue, None)
    for line in p0_errors:
        m = re.match(r"(EMPTY-001|TPL-001) analysis\[(\d+)\]\.", line)
        if m:
            idx = int(m.group(2))
            errors.append({
                "code": m.group(1),
                "analysis_index": idx,
                "analysis_id": analyses[idx].get("id") if idx < len(analyses) else None,
            })
        elif line.startswith(("TAKEAWAY-DUP", "TAKEAWAY-TPL")):
            errors.append({"code": line.split(":", 1)[0]})
        elif line.startswith("DUP-001"):
            # P20: 브리핑 요약 중복 — check_p0와 같은 규칙을 재사용한다.
            dm = re.match(r"DUP-001 briefing\[(\d+)\]\.", line)
            if dm:
                idx = int(dm.group(1))
                _briefs = issue.get("briefing") or []
                errors.append({
                    "code": "DUP-001",
                    "briefing_index": idx,
                    "briefing_id": _briefs[idx].get("id") if idx < len(_briefs) else None,
                })
    # P20: 깊이 슬롯 미충족 — check_depth와 같은 규칙으로 직접 잰다.
    # check()의 bag 에러는 sidecar에 실리지 않아 재시도가 눈먼 채로 같은
    # 실패를 반복했다 (2026-11-11호: analysis[0] numbers+why 미충족이
    # attempt 2·3 연속 재발). 에러 기준(2개 이상 미충족)만 구조화한다.
    for i, a in enumerate(analyses):
        status = _slot_status(a)
        missing = [s for s in DEPTH_SLOTS if not status[s]]
        if "numbers" in missing:
            n_cand = _input_number_count(a, collected_by_url)
            if n_cand is not None and n_cand < 2:
                missing.remove("numbers")
        if len(missing) > 1:
            errors.append({
                "code": "DEPTH",
                "analysis_index": i,
                "analysis_id": a.get("id"),
                "missing": missing,
            })
    quota_errors, _ = check_source_quota(issue, collected_by_url)
    for line in quota_errors:
        m = re.match(r"QUOTA-001 (\S+):", line)
        if m:
            errors.append({"code": "QUOTA-001", "domain": m.group(1)})
    # P14: 오타·깨진 문자 — 재시도가 고칠 수 있게 위치·토큰을 싣는다.
    # 숫자 앵커 방지와 달리 오타 토큰은 고칠 대상 그 자체라 인용이 필요하다.
    for f in _typo_findings(issue):
        m = re.match(r"analysis\[(\d+)\]\.", f["loc"])
        errors.append({
            "code": "TYPO-001",
            "analysis_index": int(m.group(1)) if m else None,
            "loc": f["loc"],
            "token": f["token"],
        })
    # P16: keynums-기사 단절 — 대상 수치는 이미 출력된 keynums 값이라
    # 앵커 문제가 없다 (render_feedback이 그대로 인용해 교체를 지시).
    for f in keynums_link_findings(issue):
        errors.append({
            "code": "KEYNUMS-LINK",
            "keynum_index": f["keynum_index"],
            "val": f["val"],
        })
    # P24: keynums 의미 오류 — run #99에서 KEYNUMS-SEMANTIC 에러가 sidecar에
    # 없어 재시도가 이유를 모른 채 같은 항목을 반복했다. 판정은 게이트와
    # 같은 findings를 쓴다. lab/sub는 고칠 대상 그 자체라 인용한다
    # (TYPO-001과 같은 원칙).
    for f in keynums_semantic_findings(issue):
        errors.append({"code": "KEYNUMS-SEMANTIC", **f})
    # P17: 불릿 병합 비문 — 위치와 꼬리를 실어 다음 attempt가 정확히 고치게.
    for f in body_fragment_findings(issue):
        errors.append({
            "code": "BODY-FRAG",
            "analysis_index": f["analysis_index"],
            "analysis_id": f["analysis_id"],
            "paragraph_index": f["paragraph_index"],
            "tail": f["tail"],
        })
    # P17b: 본문 문단 80자 미만 — check()의 bag 에러는 sidecar에 실리지 않아
    # 재시도가 눈먼 채로 같은 실패를 반복했다 (run 39899940662: attempt 1·2
    # 연속 동일 사유 실패). thicken_body 병합이 그동안 우연히 길이를 떠받치고
    # 있어 드러나지 않았던 피드백 공백이다. check()와 같은 규칙으로 직접 잰다.
    for i, a in enumerate(analyses):
        body = a.get("body") or []
        if not isinstance(body, list):
            body = [body]
        for j, p in enumerate(body):
            if isinstance(p, str) and len(p) < 80:
                errors.append({
                    "code": "BODY-LENGTH",
                    "analysis_index": i,
                    "analysis_id": a.get("id"),
                    "paragraph_index": j,
                    "length": len(p),
                })
                break
    # P32 0단계: SRC 판정 피드백 배선 — SRC-REL·SRC-TOPIC은 warning이라
    # 발행은 막지 않지만, 지금까지 sidecar에 실리지 않아 다음 attempt의
    # LLM이 지적을 받지 못했다 (로그에만 남고 끝나는 구조). 판정은 기존
    # findings 함수를 그대로 재사용한다. 앵커 방지: 무관 출처의 내용은
    # 싣지 않고 도메인·주제만 구조화한다.
    _raw_analyses = issue.get("analysis") or []

    def _aid(idx):
        a = _raw_analyses[idx] if idx < len(_raw_analyses) else None
        return a.get("id") if isinstance(a, dict) else None

    for f in src_rel_findings(issue, collected_by_url):
        entry = {
            "code": f["code"],
            "analysis_index": f["analysis_index"],
            "analysis_id": _aid(f["analysis_index"]),
        }
        for k in ("topic", "domains", "handle", "domain", "expected"):
            if f.get(k) is not None:
                entry[k] = f[k]
        errors.append(entry)
    for f in src_topic_findings(issue, collected_by_url):
        errors.append({
            "code": "SRC-TOPIC",
            "analysis_index": f["analysis_index"],
            "analysis_id": _aid(f["analysis_index"]),
            "domain": f["domain"],
        })
    # P63: 유일 출처 개체 어긋남은 hard — 재작성 피드백에 싣는다.
    for f in src_entity_findings(issue, collected_by_url):
        errors.append({
            "code": "SRC-ENTITY-001",
            "analysis_index": f["analysis_index"],
            "analysis_id": _aid(f["analysis_index"]),
            "domain": f["domain"],
        })
    # P32 1단계: 고립 출처 (SRC-ORPHAN-001) — warning + 피드백으로 시작.
    for f in src_orphan_findings(issue, collected_by_url):
        errors.append({
            "code": "SRC-ORPHAN-001",
            "analysis_index": f["analysis_index"],
            "analysis_id": _aid(f["analysis_index"]),
            "domain": f["domain"],
        })
    # P33: 말투 교정 게이트 — warning이지만 재시도 피드백에는 실어
    # 다음 attempt가 고치게 한다 (SRC가 로그에만 남던 전례의 반복 방지).
    for f in term_gloss_findings(issue):
        errors.append({
            "code": "TERM-001",
            "term": f["term"],
            "loc": f["loc"],
            "analysis_index": f["analysis_index"],
            "briefing_index": f["briefing_index"],
            "analysis_id": _aid(f["analysis_index"])
            if f["analysis_index"] is not None else None,
        })
    for f in trans_lit_findings(issue):
        errors.append({
            "code": "TRANS-001",
            "phrase": f["phrase"],
            "suggestion": f["suggestion"],
            "loc": f["loc"],
            "analysis_index": f["analysis_index"],
            "briefing_index": f["briefing_index"],
            "analysis_id": _aid(f["analysis_index"])
            if f["analysis_index"] is not None else None,
        })
    for f in head_assert_findings(issue):
        errors.append({
            "code": "HEAD-001",
            "marker": f["marker"],
            "analysis_index": f["analysis_index"],
            "analysis_id": f["analysis_id"],
        })
    # P17: 톱뉴스 누락 — 어떤 이야기가 빠졌는지 제목으로 짚는다.
    if collected_by_url:
        for st in must_cover_findings(issue, list(collected_by_url.values())):
            errors.append({
                "code": "MUST-COVER",
                "title": st["title"],
                "coverage": st["coverage"],
                "signal": st["signal"],
            })
    return errors


def _slot_status(a: dict) -> dict[str, bool]:
    """단일 analysis의 슬롯 충족 여부."""
    bullets = a.get("bullets") or []
    body = a.get("body") or []
    takeaway = str(a.get("takeaway") or "")
    btext = " ".join(str(x) for x in (bullets if isinstance(bullets, list) else [bullets]))
    body_text = " ".join(str(x) for x in (body if isinstance(body, list) else [body]))
    full = btext + " " + body_text + " " + takeaway

    # what: body 첫 문단이 30자 이상
    first = str(body[0]) if isinstance(body, list) and body else ""
    what = len(first) >= 30
    # context: body 2개 문단 이상 (첫 문단=what, 둘째=맥락)
    context = isinstance(body, list) and len(body) >= 2 and len(str(body[1])) >= 30
    # numbers: 본문+bullet에 수치 2개 이상
    # P1 (Codex): draft.py의 NUM_RE와 동일한 패턴 사용
    nums = [m.group(0) for m in NUM_RE_VALIDATE.finditer(full)]
    numbers = len(nums) >= 2
    # limits: 한계·반론 마커 포함
    limits = any(m in full for m in LIMIT_MARKERS)
    # why: takeaway가 있고 왜-중요 마커 포함
    why = len(takeaway) >= 20 and any(m in full for m in WHY_MARKERS)
    return {"what": what, "context": context, "numbers": numbers, "limits": limits, "why": why}


def check_depth(issue: dict, collected_by_url: dict | None = None, *, monitor: bool = False) -> tuple[list[str], list[str]]:
    """깊이 슬롯 + 근거 연결 + 문체 패스. (errors, warnings).

    P2: numbers 슬롯이 missing이고 입력(summary)의 수치 후보가 2개 미만이면
    해당 슬롯을 생략률 계산에서 제외(excused)한다. 입력에 없는 걸 요구하지 않는다.
    조인 불가 시(collected_by_url=None·URL 불일치)는 기존 경로(fail-closed).

    P21 (5차 평가 P2): monitor=True는 발행 후 모니터 전용 모드다. collected
    스냅샷은 gitignore 대상이라 freshness-check의 체크아웃에는 존재할 수 없고,
    따라서 발행 시점의 numbers 제외 판정(입력 수치 후보 대조)을 사후에
    재현할 수 없다. 모니터 모드에서는 numbers 슬롯을 판정 보류(제외)로 두고
    나머지 슬롯·구조만 판정한다. 발행 게이트(기본값)는 기존대로 fail-closed.
    """
    errors: list[str] = []
    warnings: list[str] = []

    analyses = [a for a in (issue.get("analysis") or []) if isinstance(a, dict)]
    if not analyses:
        return errors, warnings

    # 깊이 슬롯: 기사별 생략 ≤1개 (excused 제외 후 적용)
    total_missing = 0
    total_excused = 0
    for i, a in enumerate(analyses):
        status = _slot_status(a)
        missing = [s for s in DEPTH_SLOTS if not status[s]]
        # P2 조건부 제외: numbers 미충족 + 입력 수치 후보 2개 미만 → 제외
        if "numbers" in missing:
            n_cand = _input_number_count(a, collected_by_url)
            if n_cand is not None and n_cand < 2:
                missing.remove("numbers")
                total_excused += 1
                warnings.append(
                    f"analysis[{i}].depth: numbers 슬롯 제외 (입력 수치 후보 {n_cand}개 < 2)"
                )
            elif monitor:
                # P21: 모니터 모드 — collected 스냅샷이 없어 발행 시점 제외
                # 판정을 재현할 수 없으므로 numbers 슬롯은 판정 보류(제외).
                missing.remove("numbers")
                total_excused += 1
                warnings.append(
                    f"analysis[{i}].depth: numbers 슬롯 판정 보류 (모니터 모드 — collected 스냅샷 없음)"
                )
        total_missing += len(missing)
        if len(missing) > 1:
            errors.append(
                f"analysis[{i}].depth: 슬롯 {len(missing)}개 미충족 ({', '.join(missing)}) — 최대 1개까지 생략 가능"
            )
        elif len(missing) == 1:
            warnings.append(f"analysis[{i}].depth: 슬롯 1개 생략 ({missing[0]}) — 사유 '근거 없음' 기록 필요")

    # 전체 평균 생략률 ≤10% — P1 (Claude C-3): 소수 analysis의 이산화 문제 해소.
    # P2: excused된 슬롯은 분모에서도 제외 (적용 가능한 슬롯만 카운트).
    # 비율이 아니라 절대 개수로: 허용 생략 = max(2, ceil(적용가능슬롯 × 0.10)).
    total_slots = len(analyses) * len(DEPTH_SLOTS) - total_excused
    allowed_missing = max(2, -(-total_slots // 10))  # ceil(total_slots * 0.10)
    avg_missing = total_missing / total_slots if total_slots else 0
    if total_missing > allowed_missing:
        errors.append(
            f"depth: 전체 슬롯 생략 {total_missing}개 > 허용 {allowed_missing}개 ({avg_missing:.0%})"
        )

    # 근거 연결: 출처 없는 수치 0건 — 수치 있는 문장에 출처 마커가 없으면 warning
    for i, a in enumerate(analyses):
        body = a.get("body") or []
        sources = a.get("sources") or []
        body_text = " ".join(str(x) for x in (body if isinstance(body, list) else [body]))
        nums = [m.group(0) for m in NUM_RE_VALIDATE.finditer(body_text)]
        if nums and not sources:
            warnings.append(f"analysis[{i}].evidence: 수치 {len(nums)}개 있으나 sources 없음")

    # P7 (Claude Critical): 수치 근거 대조 — 출력 수치가 입력 summary에 실제로 있는지 검사.
    # numbers 슬롯이 채워진 경우에만 검사 (비어 있으면 위 P2 excused 로직이 담당).
    # 입력에 없는 수치를 지어내면 NUMBERS-UNGROUNDED error로 발행 차단.
    _num_ctx = _issue_number_context(analyses, collected_by_url)
    for i, a in enumerate(analyses):
        status = _slot_status(a)
        if not status["numbers"]:
            continue
        _nums, _raw, _matched, _extra = _num_ctx[i]
        grounded, bad = _numbers_grounded(
            a, collected_by_url, _scan=(_nums, _raw, _matched),
            extra_allowed=_extra)
        if not grounded:
            errors.append(
                f"analysis[{i}].numbers: 입력에 없는 수치 {len(bad)}개 검출 "
                f"({', '.join(bad[:5])}) — NUMBERS-UNGROUNDED"
            )

    # 문체 패스: distinct-3 ≥ 0.869
    # 근거: 0주차 원본 실측 (fiv.co.kr 최근 3호 평균 0.919) − 5%p 허용 오차.
    # 상세: ~/workspace/fiv-panel/q_baseline_0week.md
    all_text = " ".join(
        str(b.get("headline") or "") + " " + str(b.get("summary") or "")
        for b in (issue.get("briefing") or []) if isinstance(b, dict)
    )
    for a in analyses:
        body = a.get("body") or []
        all_text += " " + " ".join(str(x) for x in (body if isinstance(body, list) else [body]))
    toks = all_text.split()
    grams = [tuple(toks[j:j+3]) for j in range(len(toks) - 2)]
    if grams:
        d3 = len(set(grams)) / len(grams)
        if d3 < 0.869:
            warnings.append(f"style: distinct-3 {d3:.3f} < 0.869 (반복 과다)")

    return errors, warnings


# P39 (발행 실패 진단 건 2): 구조화 항목의 심각도. sidecar의 errors에는
# 발행 차단(hard) 게이트와 피드백 전용(warn) 코드가 섞여 있어, P37 실패
# 리포트가 WARN까지 "실패 게이트"로 합산해 원인을 오독하게 했다
# (11/28 진단에서 SRC-ORPHAN이 첫 의심 대상이 된 것이 그 사례).
# 판정의 단일 소스는 validate이므로, 여기서 severity를 확정해 sidecar에
# 싣고 run.py 리포트가 그대로 나눠 표기한다.
_WARN_ONLY_CODES = {
    "SRC-REL-001", "SRC-REL-101",  # 보류(hold) — 수동 검토 대상
    "SRC-TOPIC", "SRC-ORPHAN-001",  # 출처 정합 경고 (P32)
    "SOURCES-THIN",                 # 출처 보충 피드백 전용 (P22)
    "TERM-001", "TRANS-001", "HEAD-001",  # 말투 교정 경고 (P33)
}


def _annotate_severity(entries: list[dict], *, is_final: bool,
                       monitor: bool) -> list[dict]:
    """구조화 에러 항목에 severity(hard|warn)를 붙인다.

    BODY-TOTAL만 문맥 의존이다: 최종 attempt(또는 monitor)에서는 500자
    이상이면 경고로 완화되고(check_quality의 2단계 게이트와 동일 기준),
    그 외에는 hard. 나머지는 코드로 고정된다."""
    for e in entries:
        code = e.get("code")
        if code in _WARN_ONLY_CODES:
            e["severity"] = "warn"
        elif code == "BODY-TOTAL":
            e["severity"] = ("warn" if (monitor or (is_final
                             and (e.get("length") or 0) >= 500)) else "hard")
        else:
            e["severity"] = "hard"
    return entries


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--date", help="기대 발행일 (KST YYYY-MM-DD). 기본값: 오늘(KST)")
    ap.add_argument("--collected", type=Path, help="수집 스냅샷 JSON (URL ⊆ 검사)")
    ap.add_argument("--prev", type=Path, help="전날 호 JSON (재탕 검사)")
    ap.add_argument("--json-out", type=Path, help="P9: 구조화 에러 리포트를 JSON으로 저장 (피드백 sidecar)")
    ap.add_argument("--monitor", action="store_true",
                    help="P21: 발행 후 모니터 모드 (freshness-check 전용). collected 스냅샷 없이 "
                         "이미 발행된 호를 검증할 때, 발행 시점 판정을 재현할 수 없는 numbers 슬롯만 "
                         "판정 보류하고 나머지는 그대로 검사한다. 발행 게이트에는 쓰지 말 것.")
    ap.add_argument("--attempt", type=int, default=None,
                    help="P23: run.py 재시도 루프의 현재 attempt (1부터). "
                         "없으면 최종 attempt 의미로 BODY-TOTAL을 완화 판정한다.")
    ap.add_argument("--attempts-total", type=int, default=3,
                    help="P23: 재시도 총 횟수 (기본 3). attempt와 함께 BODY-TOTAL "
                         "2단계 게이트의 최종 여부를 가른다.")
    args = ap.parse_args()
    date_str = args.date or datetime.now(KST).strftime("%Y-%m-%d")
    collected_urls: set[str] | None = None
    collected_by_url: dict[str, dict] | None = None
    if args.collected and args.collected.exists():
        try:
            snap = json.loads(args.collected.read_text(encoding="utf-8"))
            collected_by_url = {}
            for it in snap.get("items", []):
                if it.get("url"):
                    collected_by_url.setdefault(url_core(str(it.get("url"))), it)
            collected_urls = set(collected_by_url.keys())
        except Exception as e:
            print(f"WARN collected snapshot unreadable: {e}")
    prev: dict | None = None
    if args.prev and args.prev.exists():
        try:
            prev = json.loads(args.prev.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"WARN prev issue unreadable: {e}")
    failed = 0
    for f in args.files:
        issue = json.loads(f.read_text(encoding="utf-8"))
        bag = check(issue, collected_by_url)
        qerr, qwarn = check_quality(issue, collected_urls, prev, date_str, collected_by_url,
                                    monitor=args.monitor, attempt=args.attempt,
                                    attempts_total=args.attempts_total)
        bag.extend(qerr)
        if bag:
            failed += 1
            print(f"FAIL {f}")
            for line in bag:
                print("  -", line)
        else:
            nsrc = sum(len(a.get("sources") or []) for a in issue["analysis"])
            print(
                f"OK   {f.name} brief={len(issue['briefing'])} analysis={len(issue['analysis'])} "
                f"keynums={len(issue['keynums'])} tips={len(issue['tips'])} sources={nsrc}"
            )
        for line in qwarn:
            print(f"  ! WARN {f.name}: {line}")
        # P9: 피드백 sidecar — 구조화 에러 리포트 저장 (다음 attempt의 --feedback 소스)
        if args.json_out:
            try:
                rep = {
                    "file": str(f),
                    "date": issue.get("date"),
                    "failed": bool(bag),
                    "errors": _annotate_severity(
                        collect_structured_errors(issue, collected_by_url),
                        is_final=(args.monitor or args.attempt is None
                                  or args.attempt >= args.attempts_total),
                        monitor=args.monitor),
                }
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(
                    json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            except Exception as e:
                print(f"WARN --json-out failed: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
