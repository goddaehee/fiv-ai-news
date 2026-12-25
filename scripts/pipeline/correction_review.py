"""Offline supplement for one published story. Not a publishing command.
Pass the SHA256 of the independently reviewed evidence manifest, not a digest
computed on demand from the input. An editorial reviewer must verify the
claim, party, dates, ownership of unkeyed slots and the full source text.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from correction_baseline import replay
from validate import check, check_quality, url_core

# Independently verified historical inputs. Add editions only through review.
# (Actions run, artifact, hash of exact collected JSON bytes, attempt, total)
ORIGINALS = {
    "2026-12-23": (51237669759, 17623156662, "90b8739a3454c1ed2f178abc3196a4769c14b25d8695ba5f95deeb582473eeed", 1, 3),
    "2026-12-24": (51474786811, 17722747798, "ffc78ddfc309ad90e9f6170b40a6b618a8d869a2fbeddea25ddb5ba52f8c0a3f", 2, 3),
    "2026-12-25": (51694431245, 17811908366, "4e5e3d0ad231da5d7ad0880f3690134c370ea9a10095b168fff13b2b4ec0e921", 1, 3),
}


# Pin the exact historical edition, not merely its current row indices. A
# subsequent correction or reordering must be independently scoped again.
BASE_ISSUES = {
    "2026-12-23": "252d02734a323b994c23d62a8a1edb2d5bceaf1e941ad81e636def1496c56a14",
    "2026-12-24": "191bcdf8637d8c7e20687ed590bd49f45b276046cab427340ab3636916002f57",
    "2026-12-25": "926bfaed387b7b9fe9ecb51ebb3d7d1772281f1c2335caa1fb893da3adbed6be",
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def load(raw):
    def unique(pairs):
        obj = {}
        for k,v in pairs:
            need(k not in obj, "duplicate key")
            obj[k] = v
        return obj
    def reject(x):
        raise ValueError("invalid numeric constant")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject)


def same(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def run(manifest, approved_digest, candidate, snapshot):
    raw = Path(manifest).read_bytes()
    need(digest(raw) == approved_digest, "manifest differs from reviewed digest")
    m = load(raw)
    base, day, story = (m[k] for k in ("base", "day", "story"))
    need((m["run"], m["artifact"], m["snapshotSHA256"], m["attempt"], m["total"]) == ORIGINALS.get(day), "unverified historical run or attempt")
    slots = {("2026-12-23","pickle-funding"): {3}, ("2026-12-24","att-settlement"): {0,1,2}}
    nhg = (day,story) == ("2026-12-25","singapore-nhg-breach")
    need((day,story) in slots or nhg, "unsupported correction target")
    evidence = m["sources"]
    need(bool(evidence) and isinstance(evidence, dict), "missing reviewed sources")
    if nhg:
        need(set(evidence) == {"https://www.synapxe.sg/media-releases/cybersecurity/cybersecurity-incident-involving-customer-relationship-management-system"}, "unreviewed NHG source")
    for url, record in evidence.items():
        need(urlsplit(url).scheme == "https" and urlsplit(url).hostname and all(
            isinstance(record.get(k), str) and record[k].strip()
            for k in ("locator", "claim", "reviewer", "sourceDate", "reviewedAt")
        ), "invalid source evidence")
        datetime.date.fromisoformat(record["sourceDate"])
        need(datetime.datetime.fromisoformat(record["reviewedAt"]).tzinfo, "missing timezone")
    c = Path(candidate).read_bytes()
    need(digest(c) == m["candidateSHA256"], "candidate changed after review")
    new = load(c)
    # Use one immutable copy of the snapshot for both passes.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "collection.json"
        snap.write_bytes(Path(snapshot).read_bytes())
        replay(base, day, snap, m["snapshotSHA256"], m["attempt"], m["total"])
        collected = {}
        for it in load(snap.read_bytes())["items"]:
            collected.setdefault(url_core(it["url"]), it)
    root = Path(__file__).resolve().parents[2]
    def raw_at(d):
        return subprocess.check_output(["git", "-C", str(root), "show",
                                        f"{base}:content/issues/{d}.json"])
    original_issue = raw_at(day)
    need(digest(original_issue) == BASE_ISSUES.get(day), "historical issue differs from reviewed row scope")
    old = load(original_issue)
    # Only existing target story fields; unkeyed cards require exact per-row
    # reviewer binding. Never permit reorder/insertion, images, issue metadata.
    from copy import deepcopy
    reconstructed = deepcopy(old)
    a, = [i for i,x in enumerate(old["analysis"]) if x["id"] == story]
    b, = [i for i,x in enumerate(old["briefing"]) if x["id"] == story]
    seen = set()
    for edit in m["fields"]:
        need(isinstance(edit["path"], list) and len(edit["path"]) == 3, "invalid path")
        section, index, key = edit["path"]
        need(type(index) is int and index >= 0, "invalid index")
        # Dec 25 is limited to body/source evidence and the media-report label.
        # Historical Dec 23/24 field classes below are unchanged.
        valid = ((section == "analysis" and index == a and key in {"body","sources"})
                 or (section == "timeline" and index == 4 and key == "d")) if nhg else ((section == "analysis" and index == a and key in {"title","bullets","body","takeaway","extra","sources"})
                 or (section == "briefing" and index == b and key in {"headline","summary"})
                 or (section == "keynums" and index in slots[(day,story)] and key in {"val","lab","sub"})
                 or (section == "tips" and (day,story) == ("2026-12-24","att-settlement") and index == 1 and key in {"title","body","via"})
                 or (section == "timeline" and index == 5 and key in {"t","d"}))
        need(valid and (section,index,key) not in seen, "unapproved field class or duplicate")
        seen.add((section,index,key))
        need(isinstance(edit["claim"], str) and edit["claim"].strip(), "missing field claim")
        need(isinstance(edit["urls"], dict) and edit["urls"] and set(edit["urls"]) <= evidence.keys()
             and all(isinstance(x, str) and x.strip() for x in edit["urls"].values()), "missing field evidence locator")
        need(same(edit["old"],old[section][index][key]) and same(edit["new"],new[section][index][key]),
             "field values differ from review")
        need(old[section][index][key] != new[section][index][key], "unchanged listed field")
        if nhg and section == "analysis" and key == "body":
            previous, revised = old[section][index][key], new[section][index][key]
            need(isinstance(revised, list) and len(revised) == len(previous)
                 and same(previous[2:], revised[2:]), "NHG body outside first two paragraphs")
        if nhg and section == "analysis" and key == "sources":
            previous, revised = old[section][index][key], new[section][index][key]
            need(isinstance(revised, list) and len(revised) == len(previous) + 1
                 and same(previous, revised[:-1]), "NHG source changes beyond one appended official URL")
        reconstructed[section][index][key] = new[section][index][key]
    need(seen and json.dumps(reconstructed, sort_keys=True, allow_nan=False) == json.dumps(new, sort_keys=True, allow_nan=False), "change outside exact reviewed fields")
    refs = new["analysis"][a]["sources"]
    original_exact = {s["url"] for s in old["analysis"][a]["sources"]}
    need({s["url"] for s in refs} - original_exact == evidence.keys(),
         "all newly introduced exact URLs require explicit evidence")
    extra = frozenset((a,i,s["url"]) for i,s in enumerate(refs) if url_core(s["url"]) not in collected)
    need({u for _,_,u in extra} == evidence.keys(), "new citations differ from reviewed sources")
    prev_day = (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat()
    prev = load(raw_at(prev_day)) if subprocess.check_output(["git", "-C", str(root), "ls-tree", "--name-only", base, "--", f"content/issues/{prev_day}.json"]).strip() else None
    errors = check(new, collected)
    more, warnings = check_quality(new, set(collected), prev, day, collected,
                                  attempt=m["attempt"], attempts_total=m["total"], correction_citations=extra)
    for warning in warnings:
        print("WARN:",warning)
    need(not errors and not more, str(errors+more))
    print("Scoped checks passed. Independent factual review required; no publication action.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("manifest","approved-digest","candidate","snapshot"):
        p.add_argument("--"+arg, required=True)
    run(**vars(p.parse_args()))
