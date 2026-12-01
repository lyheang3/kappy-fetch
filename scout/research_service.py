"""Authenticated venue research shared by the web and Telegram entry points."""
from datetime import timedelta
import hashlib
import json
import threading

from django.db import transaction
from django.db.models import F
from django.utils import timezone

import research
from server import MAX_RESPONSE, RequestProblem, _safe_config, _validate_request
from .models import Access, Audit, Batch, Rate

# Research slots are per process. Both channels spend the same database-backed quotas.
RESEARCH_SLOTS = threading.BoundedSemaphore(2)


def limited(key, cap, seconds=60):
    now = timezone.now()
    bucket = int(now.timestamp()) // seconds
    digest = hashlib.sha256(key.encode()).hexdigest()
    entry, _ = Rate.objects.get_or_create(key=f"{digest}:{bucket}",
                                          defaults={"expires": now + timedelta(seconds=seconds)})
    Rate.objects.filter(pk=entry.pk).update(count=F("count") + 1)
    entry.refresh_from_db()
    Rate.objects.filter(expires__lt=now).delete()
    return entry.count > cap


def run_research(user, inputs, locality="Phnom Penh", *, independent_sources=False, selection=None, progress=None):
    generation = Access.active_generation(user) if user.is_authenticated else None
    if generation is None:
        raise RequestProblem(403, "An approved Scout membership is required.")

    inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, _safe_config(research)["maxBatch"])
    if limited(f"research:{user.pk}", 10) or limited("research-global", 50, 3600):
        raise RequestProblem(429, "Research limit reached. Try again later.")
    if not RESEARCH_SLOTS.acquire(blocking=False):
        raise RequestProblem(503, "Research is busy. Try again shortly.")

    try:
        if selection is not None:
            from .onboarding import run
            result = run(inputs, locality, selection, progress=progress)
        else:
            result = (research.research(inputs, locality, independent_sources=True) if independent_sources
                      else research.research(inputs, locality))
        if (not isinstance(result, dict) or result.get("mode") not in ("demo", "live")
                or not isinstance(result.get("results"), list) or len(result["results"]) != len(inputs)):
            raise RequestProblem(502, "Research returned an invalid result.")
        if len(json.dumps(result)) > MAX_RESPONSE:
            raise RequestProblem(502, "The result is too large. Try a smaller batch.")
        with transaction.atomic():
            if Access.active_generation(user) != generation:
                raise RequestProblem(403, "Your access changed. Sign in again to continue.")
            batch = Batch.objects.create(user=user, mode=result["mode"], count=len(inputs),
                                         result=result if result["mode"] == "demo" else None)
            Audit.objects.create(actor=user, action="research", target=batch.pk)
        return result
    except RequestProblem:
        raise
    except Exception:
        raise RequestProblem(502, "Research failed. Check the local provider configuration.") from None
    finally:
        RESEARCH_SLOTS.release()
