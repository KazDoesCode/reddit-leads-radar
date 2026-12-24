"""Point d'entrée principal du multi-radar B2B US -> Discord."""

import argparse
import os

from dotenv import load_dotenv

from common import get_webhook_url, load_seen_ids, save_seen_ids
from radars import funding, hn, jobs, reddit

# =============================================================================
# CONFIGURATION : retire un nom de la liste pour désactiver un radar
# =============================================================================
ENABLED_RADARS = ["reddit", "funding", "hn", "jobs"]

RADARS = {
    "reddit": reddit.run,
    "funding": funding.run,
    "hn": hn.run,
    "jobs": jobs.run,
}


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Multi-radar B2B US -> Discord.")
    parser.add_argument(
        "--only",
        choices=list(RADARS),
        help="Lance uniquement un radar précis (ex: --only funding).",
    )
    args = parser.parse_args()

    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise SystemExit("[ERROR] Configure GEMINI_API_KEY dans ton .env ou tes secrets GitHub.")

    targets = [args.only] if args.only else [r for r in ENABLED_RADARS if r in RADARS]
    if not any(get_webhook_url(name) for name in targets):
        raise SystemExit("[ERROR] Configure DISCORD_WEBHOOK_URL (ou un override par source).")

    seen_ids = load_seen_ids()
    summary_lines = []

    try:
        for name in targets:
            try:
                stats = RADARS[name](seen_ids)
                summary_lines.append(
                    f"  - {name:<8} | scannés: {stats['scanned']:<3} | "
                    f"pré-filtrés: {stats['prefiltered']:<3} | alertes: {stats['alerts']}"
                )
            except Exception as exc:
                summary_lines.append(f"  - {name:<8} | ERREUR: {exc}")
    finally:
        save_seen_ids(seen_ids)

    print("[RESUME]")
    for line in summary_lines:
        print(line)


if __name__ == "__main__":
    main()
