"""Compare two operator-approved models against one set of public search excerpts."""
import argparse
import json
import os
import sys

import research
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


def compare(inputs, locality, other_model):
    try:
        inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, research.MAX_BATCH)
    except RequestProblem as err:
        raise ValueError(err.message) from None
    reference = os.getenv("KAPPY_MODEL_NAME", "").strip()
    models = (reference, other_model.strip())
    if not all(models) or models[0] == models[1]:
        raise ValueError("Set KAPPY_MODEL_NAME and supply a distinct approved comparison model ID.")
    if not os.getenv("KAPPY_MODEL_URL", "").strip() or not os.getenv("KAPPY_SEARCH_URL", "").strip():
        raise ValueError("Set both the approved model endpoint and the public search endpoint before comparison.")
    research.validate_provider_config()
    research._provider_url(os.environ["KAPPY_SEARCH_URL"].strip())
    required = len(inputs) * len(models)
    if int(os.environ["KAPPY_MODEL_MAX_CALLS"]) < required:
        raise ValueError(f"This comparison needs room for {required} model calls. Choose fewer cases or an approved higher cap.")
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
        left, right = (review_fields(row) for row in outcomes.values())
        changes = sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))
        if not sources:
            comparison = "no_search_evidence"
        elif left["status"] == right["status"] == "unverified":
            comparison = "no_validated_branch"
        else:
            comparison = "different" if changes else "same_validated_output"
        yield {**report, "comparison": comparison, "changed_fields": changes}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--with-model", required=True, help="Second approved model ID on the same configured endpoint")
    cli.add_argument("--locality", default="Phnom Penh")
    cli.add_argument("venues", nargs="+", help="One quoted venue name or full Maps URL per argument")
    args = cli.parse_args()
    try:
        for report in compare(args.venues, args.locality, args.with_model):
            print(json.dumps(report, ensure_ascii=False), flush=True)
    except (ValueError, research.ProviderError) as err:
        print(str(err), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
