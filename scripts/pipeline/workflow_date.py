"""Select one Seoul publication date for every step of an Actions run."""
from argparse import ArgumentParser
from datetime import date, datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9))
PRIMARY = time(5, 30)
MONITOR = time(10)


def workflow_date(now: datetime, mode: str, scheduled: bool) -> tuple[date, bool]:
    seoul = now.astimezone(KST)
    day = seoul.date()
    if scheduled and mode == "monitor" and seoul.time() < MONITOR:
        day -= timedelta(days=1)
    return day, scheduled and mode == "publish" and seoul.time() < PRIMARY


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("mode", choices=["monitor", "publish"])
    parser.add_argument("trigger", choices=["schedule", "workflow_dispatch"])
    parser.add_argument("--issue-date")
    args = parser.parse_args()
    scheduled = args.trigger == "schedule"
    day, before_primary = workflow_date(datetime.now(KST), args.mode, scheduled)
    if args.issue_date:
        if scheduled or args.mode != "monitor":
            parser.error("manual date is only supported by the read-only monitor")
        try:
            override = date.fromisoformat(args.issue_date)
            if override.isoformat() != args.issue_date or override > day:
                raise ValueError
        except ValueError:
            parser.error("issue date must be YYYY-MM-DD and not in the future")
        day = override
    print(f"ISSUE_DATE={day.isoformat()}")
    if args.mode == "publish":
        print(f"BEFORE_PRIMARY={str(before_primary).lower()}")
