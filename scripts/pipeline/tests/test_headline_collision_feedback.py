"""Headline collisions must remain hard failures and reach retry diagnostics."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import draft
import run
import validate


def test_collision_locations():
    issue = {"briefing": [None, {"headline": ""}, {"headline": "가 A"}, {"headline": "가-a"}],
             "analysis": [{"title": "가a!"}, {"title": "다른 제목"}, {"title": "다른제목"}]}
    assert list(validate.headline_collisions(issue)) == [
        (("briefing", 2, "headline"), ("briefing", 3, "headline")),
        (("briefing", 2, "headline"), ("analysis", 0, "title")),
        (("analysis", 1, "title"), ("analysis", 2, "title")),
    ]


def test_hard_error_sidecar_feedback_and_profile(tmp_path):
    issue = {"briefing": [{"headline": "UNTRUSTED title"}], "analysis": [{"title": "untrusted-title!"}]}
    errors, _ = validate.check_quality(issue, None, None, None)
    assert [e for e in errors if e.startswith("headline-dup")] == ["headline-dup: analysis 항목이 briefing 항목과 중복"]
    findings = [e for e in validate.collect_structured_errors(issue, None) if e["code"] == "HEADLINE-DUP"]
    assert findings == [{"code": "HEADLINE-DUP", "fields": ["briefing[0].headline", "analysis[0].title"]}]
    validate._annotate_severity(findings, is_final=True, monitor=False)
    report = tmp_path / "2099-01-01.validate-errors.attempt1.json"
    report.write_text(json.dumps({"errors": findings}))
    assert run.attempt_profile(tmp_path, "2099-01-01", {"attempt": 1})["hard_total"] == 1
    feedback = draft.render_feedback(report)
    assert all(path in feedback for path in findings[0]["fields"])
    assert "UNTRUSTED" not in feedback.upper()
    findings[0]["fields"][0] = "UNTRUSTED"
    report.write_text(json.dumps({"errors": findings}))
    assert not draft.render_feedback(report)
    issue["analysis"][0]["title"] = "Distinct"
    assert not any(e.startswith("headline-dup") for e in validate.check_quality(issue, None, None, None)[0])
    assert not any(e["code"] == "HEADLINE-DUP" for e in validate.collect_structured_errors(issue, None))

    # A later attempt may reorder rows: historical coordinates are not edit instructions.
    older = {"code": "HEADLINE-DUP", "fields": ["briefing[3].headline", "analysis[1].title"]}
    report.write_text(json.dumps({"errors": [older]}))
    latest = tmp_path / "2099-01-01.validate-errors.attempt2.json"
    latest.write_text(json.dumps({"errors": []}))
    old_feedback = draft.render_feedback(latest)
    assert "이전 초안" in old_feedback and "이미 다르면 그대로" in old_feedback
    assert all(path in old_feedback for path in older["fields"])
