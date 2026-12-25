"""Scoped NHG envelope regressions. Synthetic mocks; no network or publication."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import correction_review as review

url = "https://www.synapxe.sg/media-releases/cybersecurity/cybersecurity-incident-involving-customer-relationship-management-system"
day = "2026-12-25"
story = "singapore-nhg-breach"
base = {
    "date": day,
    "analysis": [{"id": story, "body": ["before", "scope unknown", "unmodified"], "title": "unchanged",
                  "sources": [{"url": "https://example.com/collected"}]}],
    "briefing": [{"id": story, "headline": "unchanged"}],
    "timeline": [{"t": str(i), "d": "original"} for i in range(6)],
}
candidate = deepcopy(base)
candidate["analysis"][0]["body"][:2] = ["corrected", "scope known"]
candidate["analysis"][0]["sources"].append({"url": url, "kind": "doc"})
candidate["timeline"][4]["d"] = "news report"

def field(c, path):
    sec, i, key = path
    return dict(path=path, old=base[sec][i][key], new=c[sec][i][key], claim="fixture", urls={url:"fixture"})

def h(raw):
    return hashlib.sha256(raw).hexdigest()

with TemporaryDirectory() as directory:
    temp = Path(directory)
    snapshot = temp / "snapshot.json"
    snapshot.write_text(json.dumps({"items":[{"url":"https://example.com/collected"}]}))
    manifest_path, candidate_path = temp/"manifest.json", temp/"candidate.json"
    orig = json.dumps(base).encode()
    manifest = {
        "base": "a"*40, "day": day, "story": story, "run": 2, "artifact": 1, "attempt": 1, "total": 3,
        "snapshotSHA256": h(snapshot.read_bytes()),
        "sources": {url: dict(claim="fixture",locator="fixture",reviewer="test",sourceDate="2026-12-24",reviewedAt="2026-12-25T00:00:00+09:00")},
        "fields": [field(candidate,p) for p in [["analysis",0,"body"],["analysis",0,"sources"],["timeline",4,"d"]]],
    }
    def git(args):
        return b"" if "ls-tree" in args else orig
    def go(c,m,wrong_digest=False):
        candidate_path.write_text(json.dumps(c))
        m = deepcopy(m)
        m["candidateSHA256"] = h(candidate_path.read_bytes())
        manifest_path.write_text(json.dumps(m))
        with patch.object(review,"replay"), patch.object(review.subprocess,"check_output",side_effect=git), patch.dict(review.ORIGINALS,{day:(2,1,h(snapshot.read_bytes()),1,3)}), patch.dict(review.BASE_ISSUES,{day:h(orig)}), patch.object(review,"check",return_value=[]), patch.object(review,"check_quality",return_value=([],[])):
            review.run(manifest_path, "b"*64 if wrong_digest else h(manifest_path.read_bytes()), candidate_path, snapshot)
    go(candidate,manifest)
    cases = [
        ("other timeline row",["timeline",5,"d"],"wrong", "unapproved field class"),
        ("timeline clock",["timeline",4,"t"],"wrong", "unapproved field class"),
        ("same-story title",["analysis",0,"title"],"wrong", "unapproved field class"),
        ("same-story briefing",["briefing",0,"headline"],"wrong", "unapproved field class"),
        ("third body paragraph",["analysis",0,"body"],["corrected","scope known","wrong"], "NHG body outside"),
        ("existing source replaced",["analysis",0,"sources"],[{"url":"https://example.com/wrong"},{"url":url,"kind":"doc"}], "NHG source changes beyond"),
    ]
    for label,p,value,error in cases:
        c,m=deepcopy(candidate),deepcopy(manifest)
        sec,i,k=p
        c[sec][i][k]=value
        m["fields"]=[entry for entry in m["fields"] if entry["path"]!=p]+[field(c,p)]
        try:
            go(c,m)
        except ValueError as exc:
            assert error in str(exc),(label,str(exc))
        else:
            raise AssertionError(label)
    try:
        go(candidate,manifest,wrong_digest=True)
    except ValueError as exc:
        assert "manifest differs from reviewed digest" in str(exc)
    else:
        raise AssertionError("wrong reviewed digest")
print("NHG scoped envelope: 1 positive and 7 negative synthetic cases passed")
