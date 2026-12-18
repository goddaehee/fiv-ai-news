"""Strictly verify a built or served RSS feed: curl -fsS URL | python3 scripts/check_feed.py"""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.stdin.buffer).getroot()
assert root.tag == "rss" and root.attrib.get("version") == "2.0"
channel = root.find("channel")
assert channel is not None
origin = channel.findtext("link")
assert origin
assert channel.find("{http://www.w3.org/2005/Atom}link").get("href") == f"{origin}feed.xml"
issues = [json.loads(p.read_text(encoding="utf-8"))
          for p in (Path(__file__).resolve().parents[1] / "content/issues").glob("*.json")]
issues = sorted((i for i in issues if not i.get("draft")), key=lambda i: i["date"], reverse=True)
items = channel.findall("item")
assert items and len(items) == len(issues)
for item, issue in zip(items, issues):
    link = f"{origin}news/{issue['date']}"
    assert item.findtext("title") == issue["title"], issue["date"]
    assert item.findtext("description") == issue["dek"], issue["date"]
    assert item.findtext("link") == item.findtext("guid") == link, issue["date"]
    assert item.find("guid").get("isPermaLink") == "true", issue["date"]
    assert item.findtext("pubDate") and item.findtext("category") == "AI · 테크", issue["date"]
print(f"RSS XML verified: {len(items)} issues, latest {issues[0]['date']}")
