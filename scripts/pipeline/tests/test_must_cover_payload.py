"""Required stories must carry their own bounded evidence, independent of bucket caps."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster import must_cover_stories
from draft import must_cover_payload, payload_items


def item(source, title, slug, day):
    return {
        "source": source, "title": title, "url": f"https://{source}.test/{slug}",
        "summary": f"Source excerpt for {slug}", "published": f"2026-12-{day:02d}T09:00:00+09:00",
    }


def serialize(it, coverage):
    return {"url": it["url"], "summary": it["summary"], "coverage": coverage}


class RequiredStoryPayload(unittest.TestCase):
    def test_omitted_story_keeps_evidence(self):
        stories = [
            ("OpenAI unveils Maplewriter document editor for researchers", "maplewriter"),
            ("OpenAI announces Junipercanvas design tool for teams", "junipercanvas"),
            ("OpenAI releases Birchreader reading assistant for students", "birchreader"),
            ("OpenAI introduces Cedarplanner calendar tool for schools", "cedarplanner"),
        ]
        items = []
        for i, (title, slug) in enumerate(stories, 1):
            items += [item(source, title + suffix, slug + "-" + source, i)
                      for source, suffix in (("journal", " worldwide"), ("reporter", " this week"),
                                             ("daily", " in detail"), ("review", " explained"))]
        gate = must_cover_stories(items)
        self.assertEqual(len(gate), 4)
        ordinary = {it["url"] for it, _ in payload_items(items)}
        missing = [st for st in gate if not ordinary.intersection(st["urls"])]
        self.assertTrue(missing)
        payload = must_cover_payload(items, serialize)
        self.assertEqual([st["title"] for st in gate], [st["title"] for st in payload])
        for st, out in zip(gate, payload):
            self.assertTrue(out["evidence"])
            self.assertLessEqual(len(out["evidence"]), 2)
            self.assertTrue({x["url"] for x in out["evidence"]} <= st["urls"])
        for st in missing:
            out = next(x for x in payload if x["title"] == st["title"])
            self.assertTrue(any(x["url"] not in ordinary for x in out["evidence"]))

    def test_no_expanded_or_syndicated_evidence(self):
        a = item("journal", "OpenAI Maplewriter document editor reaches university research teams", "maplewriter", 1)
        copy = item("mirror", a["title"], "different-path", 1)
        b = item("reporter", "OpenAI Maplewriter tool for university research receives new features", "maplewriter-review", 1)
        unrelated = item("other", "Different story", "unrelated", 1)
        story = {"title": a["title"], "coverage": 3, "bucket": "openai", "signal": "coverage",
                 "urls": {x["url"] for x in (a, copy, b, unrelated)},
                 "rep_urls": (a["url"], copy["url"], b["url"])}
        with patch("draft.must_cover_stories", return_value=[story]):
            out = must_cover_payload([a, copy, b, unrelated], serialize)[0]
        self.assertEqual([x["url"] for x in out["evidence"]], [a["url"], b["url"]])


if __name__ == "__main__":
    unittest.main()
