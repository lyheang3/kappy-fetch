"""Check a prepared research batch before a workbook update. No network or writes."""
from datetime import date
import json
import sys
from urllib.parse import urlsplit


def text(value):
    return isinstance(value, str) and bool(value.strip())


def source_url(value):
    if not text(value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme in ("https", "http") and bool(url.hostname)
                and url.username is None and url.password is None and url.port != 0)
    except ValueError:
        return False


def valid(rows):
    if not isinstance(rows, list) or not rows:
        return ["Expected a nonempty list of venue rows."]
    errors = []
    seen = set()
    for n, row in enumerate(rows, 1):
        def bad(message):
            errors.append(f"row {n}: {message}")

        if not isinstance(row, dict) or not text(row.get("branch_status")):
            bad("expected a venue row with a branch status")
            continue
        key = row.get("key")
        resolved = row["branch_status"] == "resolved"
        if resolved and (not text(key) or not text(row.get("address"))):
            bad("resolved branch needs a stable key and an exact address")
        if not resolved and (key or row.get("save")):
            bad("unresolved branch cannot have a key or be saved")
        if text(key):
            if key in seen:
                bad("duplicate key")
            seen.add(key)
        claims = row.get("claims", [])
        if not isinstance(claims, list):
            bad("expected a list of claims")
            continue
        for claim in claims:
            if not isinstance(claim, dict) or not text(claim.get("field")):
                bad("expected a named claim")
                continue
            field = claim["field"]
            status = claim.get("status")
            urls = claim.get("sources", [])
            if status not in ("official", "reported", "conflicting", "not_verified", "stale"):
                bad(f"{field} invalid evidence state")
            if not isinstance(urls, list) or not all(source_url(url) for url in urls):
                bad(f"{field} expected a list of source URLs")
                continue
            if status != "not_verified":
                if not urls:
                    bad(f"{field} requires a source")
                try:
                    date.fromisoformat(claim.get("checked"))
                except (TypeError, ValueError):
                    bad(f"{field} requires a check date")
            if status == "conflicting" and len(set(urls)) < 2:
                bad(f"{field} needs both conflicting sources")
            if field == "hours" and claim.get("scope") not in ("walk_in", "kitchen", "pickup", "delivery", "holiday", "booking"):
                bad("hours require a service scope")
            if field == "partner" and claim.get("value") in (True, False) and claim.get("source_kind") not in ("kappy", "authorized_internal"):
                bad("partner boolean needs KAPPY confirmation, not directory omission")
            if field == "pets" and claim.get("scope") == "routine" and claim.get("source_kind") == "dated_event":
                bad("a dated event cannot establish routine pet policy")
            if claim.get("app_ready"):
                if not resolved or status != "official":
                    bad(f"{field} not supported for app use")
                if field == "photo" and claim.get("rights_documented") is not True:
                    bad("photo reuse needs documented rights")
                if field == "deal" and (not claim.get("terms") or not claim.get("validity")):
                    bad("deal requires terms and validity")
    return errors


def test():
    def claim(field, **extra):
        return {"field": field, "status": "official", "checked": "2026-11-29",
                "sources": ["https://example.test/one"], **extra}

    def row(*claims):
        return {"key": "example", "address": "1 Street 1", "branch_status": "resolved", "claims": list(claims)}

    allowed = [
        [row(claim("hours", scope="pickup"), claim("hours", scope="walk_in"))],
        [{"branch_status": "ambiguous", "save": False}],
        [row(claim("partner", value=True, source_kind="kappy"))],
        [row(claim("photo", app_ready=True, rights_documented=True))],
    ]
    blocked = [
        [row(claim("hours"))], [row(claim("photo", app_ready=True))],
        [row(claim("partner", value=False, source_kind="directory_omission"))],
        [row(claim("pets", scope="routine", source_kind="dated_event"))],
        [{"branch_status": "ambiguous", "save": True}],
        [row(claim("deal", app_ready=True, terms="One per member"))], [row(), row()],
        [], {}, [{}], [None], [{**row(), "claims": None}], [row(None)],
        [row(claim("hours", scope="walk_in", sources=[{}]))],
        [row(claim("photo", app_ready=True, rights_documented="false"))],
        [row(claim("menu", checked="yesterday"))], [row(claim("menu", sources=["https://["]))],
    ]
    for case in allowed:
        assert not valid(case), valid(case)
    for case in blocked:
        assert valid(case), case
    print(f"{len(allowed) + len(blocked)} checks passed ({len(allowed)} allowed, {len(blocked)} blocked).")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        test()
    elif len(sys.argv) == 2:
        try:
            with open(sys.argv[1], encoding="utf-8") as inp:
                problems = valid(json.load(inp))
        except (OSError, ValueError) as error:
            sys.exit(f"Could not read the batch: {error}")
        print("\n".join(problems) if problems else "Validated.")
        sys.exit(bool(problems))
    else:
        sys.exit("Usage: python check_batch.py prepared_records.json | --self-test")
