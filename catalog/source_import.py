import re


OSM_CATEGORIES = {"restaurant": "Restaurant", "cafe": "Café", "fast_food": "Fast food",
                  "food_court": "Food court", "ice_cream": "Ice cream", "bar": "Bar",
                  "pub": "Pub", "bakery": "Bakery", "confectionery": "Confectionery",
                  "coffee": "Coffee shop", "tea": "Tea shop"}


def osm_rows(snapshot):
    if snapshot.get("type") != "FeatureCollection" or not isinstance(snapshot.get("features"), list):
        raise ValueError("Expected district-clipped Osmium GeoJSON.")
    rows = {}
    for feature in snapshot["features"]:
        tags = feature.get("properties") or {}
        category = OSM_CATEGORIES.get(tags.get("amenity")) or OSM_CATEGORIES.get(tags.get("shop"))
        name = tags.get("name") or tags.get("name:km") or tags.get("name:en")
        kind, identifier = tags.get("@type"), tags.get("@id")
        if not category or not name:
            continue
        if kind not in {"node", "way", "relation"} or not re.fullmatch(r"[1-9]\d*", str(identifier)):
            raise ValueError("Re-export with Osmium's type and id attributes.")
        source_id = f"osm:{kind}:{identifier}"
        number = tags.get("addr:housenumber", "")
        street = tags.get("addr:street") or tags.get("addr:place", "")
        rows[source_id] = {
            "name": name, "address": " ".join(part for part in (number, street) if part) if street else "",
            "category": category, "source_id": source_id,
            "source_url": f"https://www.openstreetmap.org/{kind}/{identifier}",
            "aliases": [tags.get(field, "") for field in ("name:km", "name:en", "alt_name")],
        }
    return [rows[identifier] for identifier in sorted(rows)]


def workbook_rows(snapshot):
    sheets = snapshot["sheets"]
    quick, comprehensive = ({row["Record key"]: (row["Venue"], row["Branch address"])
                             for row in sheet["rows"]} for sheet in sheets)
    if len(quick) != 12 or quick != comprehensive or any(len(sheet["rows"]) != 12 for sheet in sheets):
        raise ValueError("Expected the twelve matching workbook keys.")
    for row in sheets[0]["rows"]:
        yield {
            "source_id": "workbook:" + row["Record key"], "key_hint": row["Record key"],
            "name": row["Venue"], "address": row["Branch address"], "category": row["Type"],
            "source_url": snapshot["sourceUrl"],
        }
