"""Freeze the documented correction across both December DoorDash editions.

This is a regression test for published content, not a general-purpose claim
verifier or a replacement for edition/source validation.
"""
import json
import re
import unittest
from pathlib import Path

ISSUES = Path(__file__).resolve().parents[3] / "content" / "issues"
DOORDASH_NOTICE = "https://help.doordash.com/en-us/dashers/article/dx-november-2026-security-incident"
HIBP = "https://haveibeenpwned.com/Breach/DoorDash2026"


class DoorDashEditorialCorrection(unittest.TestCase):
    def test_corrected_count_unit_and_primary_sources(self):
        for date in ("2026-12-08", "2026-12-09"):
            with self.subTest(date=date):
                issue = json.loads((ISSUES / f"{date}.json").read_text(encoding="utf-8"))
                self.assertEqual(issue["date"], date)
                brief = next(b for b in issue["briefing"] if b["id"] == "doordash-breach")
                analysis = next(a for a in issue["analysis"] if a["id"] == "doordash-breach")
                # Exclude source URL strings and check reader-visible fields.
                story = json.dumps([brief, {k: v for k, v in analysis.items() if k != "sources"}],
                                   ensure_ascii=False)
                self.assertIn("2억 7,390만 개", story)
                self.assertIn("고유 이메일 주소", story)
                self.assertIn("유출 주장 자료", story)
                self.assertIn("피해 인원", story)
                self.assertNotRegex(story, r"2억\s*7[,.]?\d{3}만\s*명")
                self.assertNotRegex(story, r"273[,.]?000[,.]?000\s*명")
                source_urls = {s["url"] for s in analysis["sources"]}
                self.assertTrue({DOORDASH_NOTICE, HIBP} <= source_urls)
                self.assertFalse(any("australia-post" in u for u in source_urls))
                cards = [card for card in issue["keynums"]
                         if "2억" in card["val"] or re.search(r"273[,.]?\d", card["val"])]
                self.assertEqual(len(cards), 1)
                self.assertEqual(cards[0]["val"], "약 2억 7,390만 개")
                self.assertIn("고유 이메일 주소", cards[0]["lab"])
                self.assertIn("HIBP", cards[0]["sub"])
                self.assertIn("유출 주장 자료", cards[0]["sub"])
                self.assertIn("정정", issue["intro"])


if __name__ == "__main__":
    unittest.main()
