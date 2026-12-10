"""Select one Seoul publication date for every step of an Actions run."""
from argparse import ArgumentParser
from datetime import date, datetime, time, timedelta, timezone
import sys

KST = timezone(timedelta(hours=9))
PRIMARY = time(5, 30)
MONITOR = time(10)


def workflow_date(now: datetime, mode: str, scheduled: bool) -> tuple[date, bool]:
    seoul = now.astimezone(KST)
    day = seoul.date()
    if scheduled and mode == "monitor" and seoul.time() < MONITOR:
        day -= timedelta(days=1)
    return day, scheduled and mode == "publish" and seoul.time() < PRIMARY


def exact_date(value: str) -> date:
    """Require canonical YYYY-MM-DD; reject untrusted path/newline values."""
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("issue date must be YYYY-MM-DD") from None
    return result


def manual_publish_current(now: datetime, issue_date: str) -> bool:
    """Manual publication may target only the current Seoul calendar date."""
    return exact_date(issue_date) == now.astimezone(KST).date()


def resolve(now: datetime, mode: str, scheduled: bool,
            issue_date: str = "") -> tuple[date, bool, bool]:
    """Return pinned date, existing scheduled cutoff, and manual mismatch."""
    day, before_primary = workflow_date(now, mode, scheduled)
    if mode == "publish" and not scheduled:
        pinned = exact_date(issue_date)
        return pinned, False, not manual_publish_current(now, issue_date)
    if issue_date:
        if scheduled or mode != "monitor":
            raise ValueError("manual date is not permitted for a scheduled run")
        override = exact_date(issue_date)
        if override > day:
            raise ValueError("issue date must not be in the future")
        day = override
    return day, before_primary, False


def main() -> int:
    parser = ArgumentParser()
    parser.add_argument("mode", choices=["monitor", "publish", "check-manual-publish"])
    parser.add_argument("trigger", choices=["schedule", "workflow_dispatch"])
    parser.add_argument("--issue-date", default="")
    args = parser.parse_args()
    scheduled = args.trigger == "schedule"
    now = datetime.now(KST)
    try:
        if args.mode == "check-manual-publish":
            if scheduled:
                parser.error("manual publication guard requires workflow_dispatch")
            if not manual_publish_current(now, args.issue_date):
                print(f"::notice::Manual issue {args.issue_date} is not current KST date; no backfill",
                      file=sys.stderr)
                return 3
            return 0
        day, before_primary, mismatch = resolve(now, args.mode, scheduled, args.issue_date)
    except ValueError as e:
        parser.error(str(e))
    print(f"ISSUE_DATE={day.isoformat()}")
    if args.mode == "publish":
        print(f"BEFORE_PRIMARY={str(before_primary).lower()}")
        if mismatch:
            print("SKIP_PUBLISH=true")
            print(f"::notice::Manual issue {day.isoformat()} is not current KST date; no backfill",
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
