import re
import unicodedata

from django.db import connections, transaction
from django.db.models import Case, Exists, OuterRef, Q, Value, When
from django.utils import timezone

from research import _public_url, is_maps_source
from .models import Alias, Branch, ImportBatch, Lead

KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PLACE_ID = re.compile(r"[A-Za-z0-9_-]{5,255}")


def name_key(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(char if unicodedata.category(char)[0] in "LMN" else " " for char in text).split())


def address_key(value):
    return re.sub(r"\bst\b", "street", name_key(value))


def key(value, limit=100):
    if not isinstance(value, str) or len(value) > limit or not KEY.fullmatch(value):
        raise ValueError("Use a lowercase key with letters, numbers and hyphens.")
    return value


def clean(value, limit, required=True):
    if not isinstance(value, str) or len(value.strip()) > limit or any(
            unicodedata.category(char) in {"Cc", "Cs"} for char in value):
        raise ValueError("A text field is invalid or too long.")
    value = value.strip()
    if required and not value:
        raise ValueError("A required text field is empty.")
    return value


def catalog_source(value):
    url = _public_url(clean(value, 2048))
    if not url or is_maps_source(url):
        raise ValueError("Use an independently sourced public evidence URL.")
    return url


def search(query, district="", batch=""):
    normalized = name_key(clean(query, 150))
    if not normalized:
        raise ValueError("Enter a venue or brand name.")
    rows = Branch.objects.filter(closed=False)
    if district:
        rows = rows.filter(district=key(district, 80))
    if batch:
        proven = Lead.objects.filter(branch=OuterRef("pk"), batch__key=key(batch), review="verified")
        rows = rows.filter(Exists(proven))
    aliases = Alias.objects.filter(branch=OuterRef("pk"))
    similar = Q(name_key__contains=normalized)
    if len(normalized) >= 3:
        similar |= Q(name_key__trigram_similar=normalized)
    return list(rows.annotate(
        alias_exact=Exists(aliases.filter(name_key=normalized)),
        alias_match=Exists(aliases.filter(similar)),
        rank=Case(
            When(name_key=normalized, then=Value(0)),
            When(alias_exact=True, then=Value(1)),
            When(name_key__startswith=normalized, then=Value(2)),
            default=Value(3),
        ),
    ).filter(similar | Q(alias_match=True) | Q(brand__name_key__contains=normalized))
        .select_related("brand").order_by("rank", "name_key", "address_key", "key")[:8])


@transaction.atomic(using="catalog")
def import_rows(batch_key, district, source, acquired_on, rows):
    batch_key, district = key(batch_key), key(district, 80)
    source = clean(source, 150)
    if not 0 < len(rows) <= 100:
        raise ValueError("Import one to 100 rows per batch.")
    batch, _ = ImportBatch.objects.get_or_create(key=batch_key, defaults={
        "district": district, "source": source, "acquired_on": acquired_on,
    })
    if (district, source, acquired_on) != (batch.district, batch.source, batch.acquired_on):
        raise ValueError("This batch already has different provenance. Use a new batch key.")
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    existing = set(batch.leads.values_list("source_id", flat=True))
    proposed = set()
    inserted = 0
    for row in rows:
        source_id = clean(row["source_id"], 250)
        if source_id in proposed:
            raise ValueError("The import repeats a source ID.")
        proposed.add(source_id)
        name = clean(row["name"], 150)
        if not name_key(name) or len(name_key(name)) > 150:
            raise ValueError("A lead needs a searchable venue name.")
        aliases = row.get("aliases", [])
        if not isinstance(aliases, list) or len(aliases) > 20:
            raise ValueError("Provide a list of up to 20 aliases per lead.")
        stored = {
            "name": name, "address": clean(row.get("address", ""), 250, False),
            "category": clean(row["category"], 60), "source_url": catalog_source(row["source_url"]),
            "aliases": sorted(set(clean(alias, 150) for alias in aliases if alias)),
            "key_hint": key(row["key_hint"]) if row.get("key_hint") else "",
        }
        lead, created = Lead.objects.get_or_create(batch=batch, source_id=source_id, defaults={"data": stored})
        if {field: lead.data.get(field) for field in stored} != stored:
            raise ValueError("An imported source changed. Keep the old evidence and use a new batch.")
        inserted += created
    if len(existing | proposed) > 100:
        raise ValueError("This batch exceeds 100 leads. Use a new batch key.")
    return inserted


@transaction.atomic(using="catalog")
def review_lead(lead_id, note, *, branch_key="", existing_key="", address="", evidence="", place_id=""):
    note = clean(note, 400)
    with connections["catalog"].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [96375502])
    lead = Lead.objects.select_related("batch").select_for_update().get(pk=lead_id)
    if lead.review != "pending":
        raise ValueError("This lead already has a review decision.")
    if branch_key or existing_key:
        source = catalog_source(evidence)
        verified_address = clean(address or lead.data["address"], 250)
        if not address_key(verified_address) or len(address_key(verified_address)) > 250:
            raise ValueError("A verified street address or independently checked location is required.")
        normalized_name = name_key(lead.data["name"])
        previous = set(Lead.objects.filter(source_id=lead.source_id, review="verified")
                       .values_list("branch_id", flat=True))
        if place_id and not PLACE_ID.fullmatch(place_id):
            raise ValueError("Invalid Places identifier.")
        if existing_key:
            branch = Branch.objects.select_for_update().get(key=key(existing_key))
            if branch.closed or branch.district != lead.batch.district or branch.address_key != address_key(verified_address):
                raise ValueError("The verified address or district conflicts with the existing branch.")
            if place_id and place_id != branch.place_id:
                raise ValueError("The Places identifier conflicts with the existing branch.")
        else:
            if lead.data["key_hint"] and branch_key != lead.data["key_hint"]:
                raise ValueError("Preserve the original workbook record key.")
            if previous:
                raise ValueError("This source was already verified. Link it to its existing branch.")
            duplicates = Branch.objects.filter(district=lead.batch.district, address_key=address_key(verified_address))
            if duplicates.filter(Q(name_key=normalized_name) | Q(aliases__name_key=normalized_name)).exists():
                raise ValueError("This name or alias already has a branch at that address. Link the lead.")
            branch = Branch.objects.create(
                key=key(branch_key), name=lead.data["name"], name_key=normalized_name,
                address=verified_address, address_key=address_key(verified_address), district=lead.batch.district,
                category=lead.data["category"], source_url=source, checked_on=timezone.localdate(), place_id=place_id or None,
            )
        if previous - {branch.pk}:
            raise ValueError("This source was verified against another branch. Leave it for review.")
        for alias in [lead.data["name"], *lead.data["aliases"]]:
            normalized = name_key(alias)
            if len(normalized) > 150:
                raise ValueError("An alias is too long after normalization.")
            if normalized and normalized != branch.name_key:
                Alias.objects.get_or_create(branch=branch, name_key=normalized, defaults={"name": alias})
        lead.branch = branch
        lead.review = "verified"
        lead.data = {**lead.data, "review_evidence": source}
    else:
        lead.review = "rejected"
    lead.decision_note = note
    lead.reviewed_at = timezone.now()
    lead.save(update_fields=["branch", "review", "decision_note", "reviewed_at", "data"])
