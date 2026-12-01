"""Compare two operator-approved models on the same public research evidence."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

import research
from scout import onboarding, public_pages
from server import RequestProblem, _validate_request


def review_fields(row):
    fields = {"status": row["status"]}
    if "candidates" in row:
        fields["candidates"] = row["candidates"]
    for key, value in row.get("venue", {}).items():
        if isinstance(value, list):
            # Source or claim ordering alone doesn't change what the team can verify.
            value = sorted(value, key=lambda item: json.dumps(item, sort_keys=True))
        fields[key] = value
    return fields


def _models(other_model, calls):
    reference = os.getenv("KAPPY_MODEL_NAME", "").strip()
    models = (reference, other_model.strip())
    if not all(models) or models[0] == models[1]:
        raise ValueError("Set KAPPY_MODEL_NAME and supply a distinct approved comparison model ID.")
    if not os.getenv("KAPPY_MODEL_URL", "").strip():
        raise ValueError("Set the approved model endpoint before comparison.")
    research.validate_provider_config()
    required = calls * len(models)
    if int(os.environ["KAPPY_MODEL_MAX_CALLS"]) < required:
        raise ValueError(f"This comparison needs room for {required} model calls. Choose fewer cases or an approved higher cap.")
    return models


def _difference(outcomes, sources):
    left, right = (review_fields(row) for row in outcomes)
    changes = sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))
    if not sources:
        comparison = "no_search_evidence"
    elif left["status"] == right["status"] == "unverified":
        comparison = "no_validated_branch"
    else:
        comparison = "different" if changes else "same_validated_output"
    return {"comparison": comparison, "changed_fields": changes}


def compare(inputs, locality, other_model):
    try:
        inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, research.MAX_BATCH)
    except RequestProblem as err:
        raise ValueError(err.message) from None
    search_url = os.getenv("KAPPY_SEARCH_URL", "").strip()
    if not search_url:
        raise ValueError("Set the public search endpoint before comparison.")
    research._provider_url(search_url)
    models = _models(other_model, len(inputs))
    queries = [research.parse_input(item) for item in inputs]
    if any(kind not in {"name", "maps"} for kind, _ in queries):
        raise ValueError("Use venue names or full Google Maps links that contain a venue name.")

    guidance = research._guide()
    for original, (_, query) in zip(inputs, queries):
        query = query[:research.MAX_QUERY]
        sources = research._lookup(query, locality)
        outcomes = {}
        report = {"input": original, "locality": locality, "sources": sources, "models": outcomes}
        try:
            for model in models:
                outcomes[model] = research._result_from_sources(original, query, locality, sources, model, guidance)
        except research.ProviderError as err:
            outcomes[model] = {"status": "error", "message": str(err)}
            yield {**report, "comparison": "incomplete"}
            raise
        yield {**report, **_difference(outcomes.values(), sources)}


def _telegram_cases(cases, default_locality):
    if not isinstance(cases, list) or not 1 <= len(cases) <= research.MAX_BATCH:
        raise ValueError(f"Provide between 1 and {research.MAX_BATCH} frozen Telegram cases in a JSON array.")
    for number, case in enumerate(cases, 1):
        try:
            inputs, locality = _validate_request({"inputs": [case["input"]],
                                                  "locality": case.get("locality", default_locality)}, 1)
        except (KeyError, TypeError, RequestProblem):
            raise ValueError(f"Invalid input or locality for Telegram case {number}.") from None
        original, = inputs
        kind, query = research.parse_input(original)
        if kind not in {"name", "maps"}:
            raise ValueError(f"Telegram case {number} needs a venue name or full Maps link containing a name.")
        sources = case.get("sources")
        if not isinstance(sources, list) or len(sources) > 6:
            raise ValueError(f"Telegram case {number} needs a list of at most six source pages.")
        documents = []
        ids, urls = set(), set()
        for source in sources:
            doc = source if isinstance(source, dict) else {}
            identifier, title, text = doc.get("id"), doc.get("title", ""), doc.get("snippet")
            url = public_pages.page_url(doc.get("url"))
            if (type(identifier) is not int or not 1 <= identifier <= 99 or identifier in ids
                    or not url or url in urls or not isinstance(title, str) or len(title) > 250
                    or not isinstance(text, str) or not text.strip() or len(text) > public_pages.PAGE_TEXT):
                raise ValueError(f"Invalid or duplicate source in Telegram case {number}.")
            (title + text).encode("utf-8")
            ids.add(identifier)
            urls.add(url)
            documents.append({"id": identifier, "title": title, "url": url, "snippet": text})
        report = {"input": original, "locality": locality, "sources": documents}
        if "expected" in case:
            if not isinstance(case["expected"], dict):
                raise ValueError(f"Expected review notes must be an object in Telegram case {number}.")
            report["expected"] = case["expected"]
        yield report, query[:research.MAX_QUERY]


def compare_telegram(cases, other_model, locality="Phnom Penh"):
    """Exercise Telegram extraction and verification on frozen pages without discovery."""
    cases = list(_telegram_cases(cases, locality))
    models = _models(other_model, sum(bool(report["sources"]) for report, _ in cases))
    policy = onboarding.extraction_policy(onboarding.FULL)
    for report, query in cases:
        original, city, sources = report["input"], report["locality"], report["sources"]
        outcomes = report["models"] = {}
        for model in models:
            result = {"status": "unverified"}
            outcome = outcomes[model] = {"result": result, "valid_candidate_json": None, "elapsed_ms": None}
            if not sources:
                continue
            usage = {}
            start = time.monotonic()
            try:
                output = research._ask_model(query, city, sources, model, "", policy=policy, timeout=14, usage=usage)
            except research.ModelOutputError:
                outcome["valid_candidate_json"] = False
            except research.ProviderError as error:
                outcome["elapsed_ms"] = round((time.monotonic() - start) * 1000, 1)
                outcome["result"] = {"status": "error", "message": str(error)}
                yield {**report, "comparison": "incomplete"}
                raise
            else:
                outcome["valid_candidate_json"] = True
                venues = onboarding._evidence_groups(
                    output, {source["id"]: source for source in sources}, query, city, onboarding.FULL,
                    onboarding.maps_pin(original), place_id=onboarding._maps_place_id(onboarding._maps_listing(original)),
                )
                if len(venues) == 1:
                    result.update(status="matched", venue=venues[0])
                elif venues:
                    result.update(status="ambiguous", candidates=[
                        research._candidate(venue["name"], venue["address"]) for venue in venues
                    ])
            outcome["elapsed_ms"] = round((time.monotonic() - start) * 1000, 1)
            if usage:
                outcome["usage"] = usage
        yield {**report, **_difference((outcome["result"] for outcome in outcomes.values()), sources)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--with-model", required=True, help="Second approved model ID on the same configured endpoint")
    cli.add_argument("--locality", default="Phnom Penh")
    cli.add_argument("--telegram-cases", type=Path, help="Frozen Telegram page evidence as a JSON array")
    cli.add_argument("venues", nargs="*", help="One quoted venue name or full Maps URL per argument")
    args = cli.parse_args()
    if bool(args.telegram_cases) == bool(args.venues):
        cli.error("Supply venue arguments or --telegram-cases.")
    try:
        if args.telegram_cases:
            with args.telegram_cases.open(encoding="utf-8") as stream:
                case_text = stream.read(1_000_001)
            if len(case_text) > 1_000_000:
                raise ValueError("The frozen Telegram case file is too large.")
            reports = compare_telegram(json.loads(case_text), args.with_model, args.locality)
        else:
            reports = compare(args.venues, args.locality, args.with_model)
        for report in reports:
            print(json.dumps(report, ensure_ascii=False), flush=True)
    except (OSError, ValueError, research.ProviderError) as err:
        print(str(err), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
