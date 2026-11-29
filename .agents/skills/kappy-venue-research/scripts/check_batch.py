"""Validate a KAPPY research batch before using it in a workbook update.
Usage: python check_batch.py prepared_records.json
The checker validates structure and claims' stated evidence, not source truth.
"""
import json
import sys
from urllib.parse import urlparse

def valid(rows):
    errors=[]
    seen=set()
    for n, row in enumerate(rows, 1):
        def bad(message): errors.append(f"row {n}: {message}")
        key=row.get("key")
        resolved=row.get("branch_status") == "resolved"
        if resolved and (not key or not row.get("address")):
            bad("resolved branch needs a stable key and an exact address")
        if not resolved and (key or row.get("save")):
            bad("unresolved branch cannot have a key or be saved")
        if key:
            if key in seen: bad("duplicate key")
            seen.add(key)
        values=row.get("claims", [])
        for c in values:
            field=c.get("field")
            status=c.get("status")
            urls=c.get("sources", [])
            if status not in {"official","reported","conflicting","not_verified","stale"}:
                bad(f"{field} invalid evidence state")
            if status != "not_verified" and (not urls or not c.get("checked")):
                bad(f"{field} requires source and check date")
            if any(urlparse(u).scheme not in ("https","http") or not urlparse(u).netloc for u in urls):
                bad(f"{field} invalid URL")
            if status == "conflicting" and len(set(urls)) < 2:
                bad(f"{field} needs both conflicting sources")
            if field == "hours" and c.get("scope") not in {"walk_in","kitchen","pickup","delivery","holiday","booking"}:
                bad("hours require a service scope")
            if field == "partner" and c.get("value") in (True,False) and c.get("source_kind") not in {"kappy","authorized_internal"}:
                bad("partner boolean needs KAPPY confirmation, not directory omission")
            if field == "pets" and c.get("scope") == "routine" and c.get("source_kind") == "dated_event":
                bad("a dated event cannot establish routine pet policy")
            if c.get("app_ready"):
                if not resolved or status != "official": bad(f"{field} not supported for app use")
                if field == "photo" and not c.get("rights_documented"): bad("photo reuse needs rights")
                if field == "deal" and (not c.get("terms") or not c.get("validity")):
                    bad("deal requires terms and validity")
    return errors

def test():
    date="2026-11-29"
    def claim(field, **extra):
        return {"field":field,"status":"official","checked":date,"sources":["https://example.test/one"],**extra}
    def row(*claims):
        return {"key":"example","address":"1 Street 1","branch_status":"resolved","claims":list(claims)}
    allowed=[[row(claim("hours",scope="pickup"),claim("hours",scope="walk_in"))],[{"branch_status":"ambiguous","save":False}], [row(claim("partner",value=True,source_kind="kappy"))]]
    blocked=[[row(claim("hours"))],[row(claim("photo",app_ready=True))],[row(claim("partner",value=False,source_kind="directory_omission"))],[row(claim("pets",scope="routine",source_kind="dated_event"))],[{"branch_status":"ambiguous","save":True}],[row(claim("deal",app_ready=True,terms="One per member"))],[row(),row()]]
    for i,x in enumerate(allowed): assert not valid(x), (i, valid(x))
    for i,x in enumerate(blocked): assert valid(x), i
    print(f"{len(allowed)+len(blocked)} checks passed ({len(allowed)} allowed, {len(blocked)} blocked).")

if __name__ == "__main__":
    if len(sys.argv)==2 and sys.argv[1]=="--self-test":
        test()
    else:
        with open(sys.argv[1],encoding="utf-8") as inp:
            problems=valid(json.load(inp))
        print("\n".join(problems) if problems else "Validated.")
        sys.exit(bool(problems))
