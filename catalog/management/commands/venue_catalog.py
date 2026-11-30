import csv
from datetime import date
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError
from django.utils import timezone

import research
from catalog.export import spreadsheet_cell
from catalog.images import add_photo_reference
from catalog.models import Branch, Brand, Lead, PhotoReference
from catalog.service import catalog_source, clean, import_rows, key, name_key, review_lead
from catalog.source_import import osm_rows, workbook_rows


class Command(BaseCommand):
    help = "Import district leads, review exact branches and record image reuse permission."

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="action", required=True)
        intake = commands.add_parser("import")
        intake.add_argument("file", type=Path)
        intake.add_argument("--format", required=True, choices=["osm", "json", "fixture"])
        intake.add_argument("--batch", required=True)
        intake.add_argument("--district", required=True)
        intake.add_argument("--source", required=True)
        intake.add_argument("--date", required=True, type=date.fromisoformat)
        intake.add_argument("--offset", type=int, default=0)
        queue = commands.add_parser("queue")
        queue.add_argument("--batch", required=True)
        enrich = commands.add_parser("enrich")
        enrich.add_argument("--batch", required=True)
        enrich.add_argument("--limit", type=int, required=True)
        review = commands.add_parser("review")
        review.add_argument("lead", type=int)
        outcome = review.add_mutually_exclusive_group(required=True)
        outcome.add_argument("--new")
        outcome.add_argument("--link")
        outcome.add_argument("--reject", action="store_true")
        review.add_argument("--note", required=True)
        review.add_argument("--address", default="")
        review.add_argument("--evidence", default="")
        review.add_argument("--place-id", default="")
        brand = commands.add_parser("brand")
        brand.add_argument("branch")
        brand.add_argument("--key", required=True)
        brand.add_argument("--name", required=True)
        brand.add_argument("--evidence", required=True)
        photo = commands.add_parser("photo")
        photo.add_argument("branch")
        for field in ("source", "image", "credit", "permission", "license"):
            photo.add_argument(f"--{field}", required=True)
        revoke = commands.add_parser("photo-revoke")
        revoke.add_argument("branch")
        revoke.add_argument("--image", required=True)
        close = commands.add_parser("close")
        close.add_argument("branch")
        close.add_argument("--evidence", required=True)

    def handle(self, action, **options):
        try:
            if action == "import":
                file = options["file"]
                if file.stat().st_size > 30 * 1024 * 1024 or options["offset"] < 0:
                    raise ValueError("Use a district file under 30 MiB and a nonnegative offset.")
                snapshot = json.loads(file.read_text(encoding="utf-8"))
                rows = (osm_rows(snapshot) if options["format"] == "osm" else
                        list(workbook_rows(snapshot)) if options["format"] == "fixture" else snapshot)
                if not isinstance(rows, list) or options["format"] == "json" and len(rows) > 100:
                    raise ValueError("A JSON import must be a list of up to 100 lead objects.")
                offset = options["offset"]
                count = import_rows(options["batch"], options["district"], options["source"],
                                    options["date"], rows[offset:offset + 100])
                self.stdout.write(f"Imported {count} new leads. Showing rows {offset + 1}–{min(offset + 100, len(rows))} of {len(rows)}.")
            elif action == "queue":
                writer = csv.writer(self.stdout, lineterminator="\n")
                self.stdout.ending = ""
                writer.writerow(["Lead", "Review", "Name", "Address", "Source", "Branch", "Note"])
                for lead in Lead.objects.filter(batch__key=key(options["batch"])).select_related("branch").order_by("pk"):
                    writer.writerow(map(spreadsheet_cell, [lead.pk, lead.review, lead.data["name"], lead.data["address"],
                                                           lead.data["source_url"], lead.branch.key if lead.branch else "",
                                                           lead.decision_note]))
            elif action == "enrich":
                batch = key(options["batch"])
                limit = options["limit"]
                if not 1 <= limit <= research.MAX_BATCH or research.config()["mode"] != "live":
                    raise ValueError("Select a live source and a limit between 1 and 10.")
                research.validate_provider_config()
                if research.config()["modelEnabled"] and limit > int(research._value("KAPPY_MODEL_MAX_CALLS")):
                    raise ValueError("The requested enrichment exceeds the configured model-call cap.")
                leads = list(Lead.objects.filter(batch__key=batch, review="pending").order_by("pk")[:limit])
                if not leads:
                    raise ValueError("This batch has no pending leads.")
                queries = [", ".join(filter(None, [lead.data["name"], lead.data["address"]])) for lead in leads]
                results = research.research(queries, "Phnom Penh", independent_sources=True)
                for lead, row in zip(leads, results["results"], strict=True):
                    self.stdout.write(json.dumps({"lead": lead.pk, "result": row}, ensure_ascii=False))
            elif action == "review":
                review_lead(options["lead"], options["note"], branch_key=options["new"] or "",
                            existing_key=options["link"] or "", address=options["address"],
                            evidence=options["evidence"], place_id=options["place_id"])
            elif action == "brand":
                branch = Branch.objects.get(key=key(options["branch"]), closed=False)
                title = clean(options["name"], 150)
                values = {"name": title, "name_key": name_key(title), "source_url": catalog_source(options["evidence"])}
                brand, _ = Brand.objects.get_or_create(key=key(options["key"]), defaults=values)
                if brand.name_key != values["name_key"] or brand.source_url != values["source_url"]:
                    raise ValueError("This brand key has different verification evidence.")
                branch.brand = brand
                branch.save(update_fields=["brand"])
            elif action == "photo":
                add_photo_reference(Branch.objects.get(key=key(options["branch"]), closed=False), options["source"],
                                    options["image"], options["credit"], options["permission"], options["license"])
            elif action == "photo-revoke":
                matches = PhotoReference.objects.filter(branch__key=key(options["branch"]), image_url=options["image"])
                if not matches.update(active=False):
                    raise ValueError("The branch has no matching photo reference.")
            else:
                if not Branch.objects.filter(key=key(options["branch"])).update(
                        closed=True, source_url=catalog_source(options["evidence"]), checked_on=timezone.localdate()):
                    raise Branch.DoesNotExist
        except ValueError as exc:
            raise CommandError(str(exc) if type(exc) is ValueError else "Invalid catalog input.") from None
        except (KeyError, TypeError, AttributeError, OSError):
            raise CommandError("Invalid catalog input. Check the format, limits, keys, and evidence.") from None
        except (Branch.DoesNotExist, Lead.DoesNotExist, IntegrityError):
            raise CommandError("The catalog record is missing or conflicts with an existing record.") from None
        except research.ProviderError as exc:
            raise CommandError(str(exc)) from None
