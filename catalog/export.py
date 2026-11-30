import csv
from io import StringIO


def spreadsheet_cell(value):
    value = str(value)
    if value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")) or value.startswith(("\r", "\n", "\t")):
        return "'" + value
    return value


def brief_csv(venue, mode):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Record key", "Name", "Address", "Field", "Value", "Status", "Source", "Checked", "Mode"])
    prefix = [venue["id"], venue["name"], venue["address"]]
    details = [
        (field["label"], field["value"], field["status"], field["sourceUrl"]) for field in venue["fields"]
    ] + [
        (" · ".join(filter(None, [item["role"], item["channel"], item["name"]])),
         item["value"], "published business contact", item["sourceUrl"]) for item in venue["contacts"]
    ] + [
        ("Source", source["title"], "reference", source["url"]) for source in venue["sources"]
    ]
    for label, value, status, url in details or [("Evidence", "", "unverified", "")]:
        writer.writerow(map(spreadsheet_cell, [*prefix, label, value, status, url, venue["checkedAt"], mode]))
    return output.getvalue().encode("utf-8-sig")
