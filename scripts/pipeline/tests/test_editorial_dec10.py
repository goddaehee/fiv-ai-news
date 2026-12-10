"""Regression checks for the documented 2026-12-10 editorial correction.

The assertions are edition-specific; they are not a general factual verifier.
"""
import json
import unittest
from pathlib import Path

ISSUE = Path(__file__).resolve().parents[3] / "content" / "issues" / "2026-12-10.json"


class Dec10EditorialCorrection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.issue = json.loads(ISSUE.read_text(encoding="utf-8"))
        cls.briefs = {entry["id"]: entry for entry in cls.issue["briefing"]}
        cls.analyses = {entry["id"]: entry for entry in cls.issue["analysis"]}

    def visible_story(self, id_):
        return json.dumps([self.briefs[id_], self.analyses[id_]], ensure_ascii=False)

    def urls(self, id_):
        return {source["url"] for source in self.analyses[id_]["sources"]}

    def test_issue_dates_and_correction_visible(self):
        self.assertEqual("2026-12-10", self.issue["date"])
        self.assertFalse(self.issue["draft"])
        self.assertIn("12월 10일 정정", self.issue["intro"])
        self.assertEqual((7, 6, 3), tuple(len(self.issue[k]) for k in ("briefing", "analysis", "keynums")))

    def test_insight_notification_date_count_and_sources(self):
        story = self.visible_story("insight-cu-breach")
        for fact in ("11월 6일", "9월 4일", "6만 7,487명", "인디애나주 180명"):
            self.assertIn(fact, story)
        self.assertFalse(any("인사이트" in item["d"] for item in self.issue["timeline"]))
        for item in self.issue["timeline"]:
            self.assertRegex(item["t"], r"^12/(09|10)$")
            self.assertIn("보도일", item["d"])
        self.assertEqual(self.urls("insight-cu-breach"), {
            "https://www.in.gov/attorneygeneral/consumer-protection-division/id-theft-prevention/files/DB-Year-to-Date-Report-12_2026.pdf",
            "https://www.mass.gov/doc/2026-1950-insight-credit-union/download",
        })

    def test_jensen_base_salary_and_compensation_conditions(self):
        story = self.visible_story("jensen-salary-dollar")
        for fact in ("2028회계연도 말까지", "연간 기본급", "현금 인센티브", "2027년 3월", "신규 주식 보상", "1억 8,900만 달러"):
            self.assertIn(fact, story)
        self.assertIn("https://www.sec.gov/Archives/edgar/data/1045810/000104581026000100/nvda-20261207.htm",
                      self.urls("jensen-salary-dollar"))
        self.assertFalse(any("alab" in url for url in self.urls("jensen-salary-dollar")))
        self.assertIn("기본급", self.issue["keynums"][2]["lab"])

    def test_changi_source_and_data_type(self):
        story = self.visible_story("changi-breach")
        for fact in ("약 170만 명", "예약 정보", "여권", "은행 정보", "침해되지", "항공편 운항"):
            self.assertIn(fact, story)
        self.assertTrue(any("reuters.com" in url for url in self.urls("changi-breach")))
        self.assertTrue(any("apnews.com" in url for url in self.urls("changi-breach")))

    def test_bunnings_uses_records_not_people(self):
        story = json.dumps(self.briefs["bunnings-breach"], ensure_ascii=False)
        self.assertIn("약 7만 건", story)
        self.assertNotIn("7만 명", story)
        self.assertIn("웨스파머스 공시", story)
        self.assertIn("theguardian.com", self.issue["method"])

    def test_scoped_anthropic_policy(self):
        story = self.visible_story("claude-encryption-ban")
        for fact in ("널리 쓰이는 암호", "12월 8일", "12월 5일", "학습", "구현"):
            self.assertIn(fact, story)
        self.assertIn("https://www.anthropic.com/legal/aup", self.urls("claude-encryption-ban"))
        self.assertIn("https://www.anthropic.com/news/joint-statement-cryptography",
                      self.urls("claude-encryption-ban"))


if __name__ == "__main__":
    unittest.main()
