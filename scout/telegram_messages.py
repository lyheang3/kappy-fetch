"""Plain-text Telegram input and replies for the existing research result format."""

HELP = (
    "Send a venue name in Khmer or English, or a full Google Maps link. "
    "For a batch, put one venue on each line.\n\n"
    "Example\n/research WILD Phnom Penh\n\n"
    "Research defaults to Phnom Penh. For another city, put /near and the city on the first line, "
    "then the venue on the next line.\n\n"
    "If several branches match, resend the command listed for the branch you want."
)

MODE_LABEL = {"demo": "Demo fixture · no live lookup", "live": "Live research"}
STATUS_LABEL = {
    "matched": "Branch matched",
    "ambiguous": "Choose a branch",
    "unverified": "Branch unverified",
    "error": "Research failed",
}


def parse_message(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Send a venue name or a full Google Maps link.")
    text = text.strip()
    locality = "Phnom Penh"
    if text.startswith("/"):
        command, *args = text.split(maxsplit=1)
        if command in ("/help", "/start"):
            return [], locality
        if command == "/near":
            header, _, venues = text.partition("\n")
            locality = header[len("/near"):].strip()
            if not locality or not venues.strip():
                raise ValueError("Put /near and the city on the first line, then a venue on the next line.")
            text = venues
        elif command == "/research":
            if not args:
                raise ValueError("After /research, enter a venue name or a full Google Maps link.")
            text = args[0]
        else:
            raise ValueError("Use /research with a venue name, or /help for an example.")
    return [line.strip() for line in text.split("\n") if line.strip()], locality


def _venue_blocks(venue):
    yield "\n".join([venue["name"], venue["address"], venue["category"],
                     "Record key · " + venue["id"], "Checked · " + venue["checkedAt"]])
    if venue.get("summary"):
        yield venue["summary"]
    for field in venue["fields"]:
        status = field["status"].replace("_", " ").capitalize()
        yield "\n".join(filter(None, [f"{field['label']} · {status}", field["value"],
                                      field["sourceUrl"]]))
    for contact in venue["contacts"]:
        purpose = " · ".join(filter(None, [contact["name"], contact["role"], contact["channel"]]))
        yield "\n".join([purpose, contact["value"], contact["sourceUrl"]])
    if not venue["contacts"]:
        yield "Public business contacts · None verified."
    for photo in venue["photos"]:
        links = dict.fromkeys(filter(None, [photo.get("sourceUrl"), photo.get("url")]))
        yield "\n".join(["Photo reference · " + photo["rights"], *links])
    if venue.get("mapsUrl"):
        yield "Open in Google Maps\n" + venue["mapsUrl"]
    if venue.get("website"):
        yield "Venue website\n" + venue["website"]
    for source in venue["sources"]:
        yield source["title"] + "\n" + source["url"]


def _row_blocks(row, locality):
    if row["status"] == "matched":
        yield from _venue_blocks(row["venue"])
        return
    yield row["input"]
    yield row["message"]
    if row["status"] == "ambiguous":
        yield "Send one command to research its branch."
        prefix = "/research " if locality == "Phnom Penh" else f"/near {locality}\n"
        for branch in row["candidates"]:
            yield prefix + branch["query"]
    for source in row.get("sources", []):
        yield "Research lead · " + source["title"] + "\n" + source["url"]


def _units(text):
    return len(text.encode("utf-16-le")) // 2


def format_result(result, locality="Phnom Penh"):
    replies = []
    for row in result["results"]:
        heading = MODE_LABEL[result["mode"]] + " · " + STATUS_LABEL[row["status"]]
        page = heading
        limit = 4096 - _units(heading) - 2
        for block in _row_blocks(row, locality):
            # Only an oversized single block needs splitting. A code point takes at most two units.
            step = limit // 2 if _units(block) > limit else len(block) or 1
            for start in range(0, len(block), step):
                part = block[start:start + step]
                if _units(page) + 2 + _units(part) > 4096:
                    replies.append(page)
                    page = heading
                page += "\n\n" + part
        replies.append(page)
    return replies
