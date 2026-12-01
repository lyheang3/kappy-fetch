"""Confirm the Dell handoff is complete and workbook keys line up. No network access."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REQUIRED=("AGENTS.md","README.md","CODEX_KICKOFF.md","PROJECT_MEMORY.md","CHECKPOINT.md",
          "server.py","research.py","google_photos.py","public/index.html","prompts/research.md",
          "docs/live-testing.md","docs/pilot.md","docs/research.md","docs/telegram.md",".agents/skills/kappy-venue-research/SKILL.md",
          ".agents/skills/kappy-release-verification/SKILL.md","fixtures/kappy-workbook.json")
for relative in REQUIRED:
    path = ROOT / relative
    if not path.is_file() or not path.read_bytes().strip():
        raise SystemExit(f"Missing or empty handoff file: {relative}")
for relative in ("SKILL.md", "references/evidence.md", "scripts/check_batch.py"):
    skill = Path("kappy-venue-research") / relative
    canonical = ROOT / ".agents/skills" / skill
    portable = ROOT / "skill" / skill
    if (not canonical.is_file() or not portable.is_file() or not canonical.read_bytes().strip()
            or portable.read_bytes() != canonical.read_bytes()):
        raise SystemExit(f"Missing, empty or inconsistent venue research skill: {relative}")
data=json.loads((ROOT/"fixtures/kappy-workbook.json").read_text(encoding="utf-8"))
tabs={}
if [sheet["name"] for sheet in data["sheets"]] != ["Venues","Venues Comprehensive"]:
    raise SystemExit("Expected quick and comprehensive tabs.")
for sheet in data["sheets"]:
    if len(sheet["headers"]) != len(set(sheet["headers"])):
        raise SystemExit("Duplicate headers in "+sheet["name"])
    by_key={}
    for row in sheet["rows"]:
        key=row.get("Record key")
        if not key or key in by_key or any(not row.get(k) for k in ("Venue","Branch address")):
            raise SystemExit("Missing or repeated record key/venue/address in "+sheet["name"])
        by_key[key]=(row["Venue"],row["Branch address"])
    tabs[sheet["name"]]=by_key
if len(tabs["Venues"]) != 12 or tabs["Venues"] != tabs["Venues Comprehensive"]:
    raise SystemExit("Branch identities differ across the two tab snapshots.")
print("Handoff preflight passed: 12 matching branch IDs, source, kickoff, checkpoint, and two repository skills.")
