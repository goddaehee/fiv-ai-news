"""The correction switch affects exactly one full URL in one source slot."""
import copy
import json
import sys
from pathlib import Path

pipeline = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pipeline))
from validate import check_quality, url_core

issue = json.loads((pipeline.parents[1] / "content/issues/2026-12-24.json").read_text())
refs = issue["analysis"]
known = {url_core(s["url"]) for a in refs for s in a["sources"]}
one = "https://evidence.example/" + "a" * 100 + "-one"
two = one[:-3] + "two"
def result(item, allow=frozenset()):
    return check_quality(item, known, None, issue["date"], {},
                         attempt=2, attempts_total=3, correction_citations=allow)
item = copy.deepcopy(issue)
for i,j in [(0,0), (1,0), (0,1)]:
    item["analysis"][i]["sources"][j]["url"] = one
allow = frozenset({(0,0,one)})
strict,warn = result(item)
limited,warn2 = result(item,allow)
assert sum("수집되지 않은 URL" in e for e in strict) == 3
assert sum("수집되지 않은 URL" in e for e in limited) == 2
assert warn == warn2 and [e for e in strict if "수집되지 않은 URL" not in e] == [e for e in limited if "수집되지 않은 URL" not in e]
item["analysis"][0]["sources"][0]["url"] = two
assert result(item, allow) == result(item)
print("Scoped citation: exact slot, cross-story, same-story sibling, long URL prefix and unchanged unrelated checks passed")

from correction_review import load, same
for invalid in ('{"a":0,"a":1}', '{"nested":{"key":1,"key":2}}', '{"x":NaN}', '[Infinity]'):
    try:
        load(invalid)
    except ValueError:
        continue
    raise AssertionError(invalid)
assert not same(True,1) and not same(1,1.0)

# Exercise the envelope against a synthetic corpus; no real artifact or network.
from unittest.mock import patch
from tempfile import TemporaryDirectory
import hashlib
import correction_review as review

with TemporaryDirectory() as tmpdir:
    tmp = Path(tmpdir)
    base = copy.deepcopy(issue)
    test = copy.deepcopy(base)
    story = test["analysis"][1]
    link = "https://example.org/notice"
    old_sources = copy.deepcopy(story["sources"])
    story["sources"].append({"url": link, "handle":"fixture", "kind":"news", "origin_url":"https://example.org"})
    cp, mp, sp = [tmp/name for name in ["candidate","manifest","snapshot"]]
    sp.write_text(json.dumps({"items":[{"url":s["url"]} for a in base["analysis"] for s in a["sources"]]}))
    H = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = dict(day=base["date"],story=story["id"],base="a"*40,attempt=2,total=3,
                    artifact=1,run=2,snapshotSHA256=H(sp),sources={link:dict(
                    claim="fixture",locator="fixture",reviewer="test",sourceDate=base["date"],
                    reviewedAt=base["date"]+"T00:00:00+09:00")},fields=[dict(path=["analysis",1,"sources"],
                    claim="fixture",urls={link:"test paragraph"},old=old_sources,new=story["sources"])])
    def go(c,m,*,base_matches=True):
        cp.write_text(json.dumps(c)); m["candidateSHA256"]=H(cp);mp.write_text(json.dumps(m))
        def git(argv):
            if "ls-tree" in argv:return b""
            return json.dumps(base).encode()
        with patch.object(review,"replay"), patch.object(review.subprocess,"check_output",side_effect=git),patch.dict(review.ORIGINALS,{base["date"]:(2,1,H(sp),2,3)}),patch.dict(review.BASE_ISSUES,{base["date"]:hashlib.sha256(json.dumps(base).encode()).hexdigest() if base_matches else "c"*64}),patch.object(review,"check",return_value=[]),patch.object(review,"check_quality",return_value=([],[])):
            review.run(mp,H(mp),cp,sp)
    go(test,copy.deepcopy(manifest))
    try:
        go(test,copy.deepcopy(manifest),base_matches=False)
    except ValueError as exc:
        assert "historical issue differs" in str(exc)
    else:
        raise AssertionError("unreviewed historical issue accepted")
    for case in ("other_story","cross_story_url","unknown_attempt","wrong_snapshot","unknown_day","unknown_story","old_value","field_type","unlisted_slot","changed_flag","unlisted_number"):
        c,m=copy.deepcopy(test),copy.deepcopy(manifest)
        if case=="other_story":c["analysis"][0]["body"][0]+="changed"
        if case=="cross_story_url":c["analysis"][2]["sources"][0]["url"]=link
        if case=="unknown_attempt":m["attempt"]=3
        if case=="wrong_snapshot":m["snapshotSHA256"]="b"*64
        if case=="unknown_day":m["day"]="2026-12-01"
        if case=="unknown_story":m["story"]="other"
        if case=="old_value":m["fields"][0]["old"]=[]
        if case=="field_type":m["fields"][0]["urls"]=link
        if case=="unlisted_slot":m["fields"][0]["path"]=["tips",0,"body"]
        if case=="changed_flag":c["draft"]=0
        if case=="unlisted_number":c["keynums"][0]["val"]="999983"
        try:go(c,m)
        except ValueError:continue
        raise AssertionError(case)
