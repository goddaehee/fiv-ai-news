"""Replay a pinned editorial baseline. Success is NOT approval of a correction."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def replay(base, day, snapshot, digest, attempt, total):
    if not re.fullmatch(r"[0-9a-f]{40}", base) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("expected full commit and snapshot SHA256")
    if day != datetime.date.fromisoformat(day).isoformat() or not 1 <= attempt <= total:
        raise ValueError("invalid edition or attempt")
    root = Path(__file__).resolve().parents[2]

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args])

    if git("rev-parse", "HEAD").decode().strip() != base:
        raise ValueError("base differs from checkout")
    raw = Path(snapshot).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("collection digest mismatch")
    data = json.loads(raw)
    if data.get("date") != day or not data.get("items") or not isinstance(data["items"], list):
        raise ValueError("missing or mismatched dated collection")
    if not all(isinstance(x, dict) and isinstance(x.get("url"), str) and x["url"] for x in data["items"]):
        raise ValueError("invalid collected items")
    previous = (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        prev_exists = bool(git("ls-tree", "--name-only", base, "--", f"content/issues/{previous}.json").strip())
        for edition in ([day, previous] if prev_exists else [day]):
            contents = git("show", f"{base}:content/issues/{edition}.json")
            if json.loads(contents).get("date") != edition:
                raise ValueError("wrong historical issue")
            (temp / f"{edition}.json").write_bytes(contents)
        (temp / "collection.json").write_bytes(raw)
        subprocess.run([sys.executable, str(root / "scripts/pipeline/validate.py"),
                        str(temp / f"{day}.json"), "--date", day,
                        *(["--prev", str(temp / f"{previous}.json")] if prev_exists else []), "--collected", str(temp / "collection.json"),
                        "--attempt", str(attempt), "--attempts-total", str(total)], check=True)
    print("Baseline replayed; candidate not checked. No publication approval.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "day", "snapshot", "digest"):
        p.add_argument("--" + key, required=True)
    for key in ("attempt", "total"):
        p.add_argument("--" + key, required=True, type=int)
    replay(**vars(p.parse_args()))
