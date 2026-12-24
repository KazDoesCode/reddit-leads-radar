"""Radar HN & Product Hunt : lancements B2B / SaaS des dernières 24h."""

import time
import requests
from common import (
    REQUEST_TIMEOUT, USER_AGENT, clean_text, fetch_rss_items,
    get_webhook_url, score_with_gemini, send_discord_alert,
)

HN_API_URL = "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&hitsPerPage=20"
PH_FEED_URL = "https://www.producthunt.com/feed"
MAX_AGE_HOURS = 24
MIN_SCORE = 8

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). Donne une note élevée (8-10) aux "
    "produits B2B / SaaS / outils pour équipes ayant une vraie traction commerciale potentielle "
    "et pouvant acheter un audit QA/onboarding, une refonte landing page, un outil interactif "
    "ou une vidéo démo. Note basse (<5) pour les projets hobby open-source gratuits, jeux ou "
    "scripts persos. draft_reply : message court et direct au fondateur en anglais "
    "(retour constructif + ouverture légère, zéro cliché IA)."
)


def _collect_items() -> list[dict]:
    items = []
    try:
        resp = requests.get(HN_API_URL, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        for h in resp.json().get("hits", []):
            oid = str(h.get("objectID", "")).strip()
            if oid:
                items.append({
                    "key": f"hn:{oid}", "label": "Show HN",
                    "title": clean_text(h.get("title", ""), 300),
                    "link": h.get("url") or f"https://news.ycombinator.com/item?id={oid}",
                    "body": clean_text(h.get("story_text") or "", 1500),
                    "ts": float(h.get("created_at_i", 0)),
                })
    except (requests.RequestException, ValueError) as exc:
        print(f"[WARN] Show HN: {exc}")

    for e in fetch_rss_items(PH_FEED_URL, limit=20):
        ref = e["id"] or e["link"]
        if ref:
            items.append({
                "key": f"hn:ph:{ref}", "label": "Product Hunt",
                "title": e["title"], "link": e["link"], "body": e["summary"], "ts": e["published_ts"],
            })
    return items


def run(seen_ids: list[str]) -> dict:
    """Exécute la veille Show HN + Product Hunt et retourne les compteurs."""
    webhook = get_webhook_url("hn")
    now, max_age = time.time(), MAX_AGE_HOURS * 3600
    stats = {"scanned": 0, "prefiltered": 0, "alerts": 0}

    for item in _collect_items():
        if item["key"] in seen_ids:
            continue
        stats["scanned"] += 1
        if item["ts"] and (now - item["ts"]) > max_age:
            seen_ids.append(item["key"])
            continue
        stats["prefiltered"] += 1
        text = f"Source: {item['label']}\nTitle: {item['title']}\nURL: {item['link']}\nText:\n{item['body']}"
        res = score_with_gemini(PROMPT_CONTEXT, text)
        if not res:
            continue
        if res["score"] >= MIN_SCORE and send_discord_alert(
            webhook, item["title"], item["link"], item["label"], res["score"], res["reason"], res["draft_reply"]
        ):
            stats["alerts"] += 1
        seen_ids.append(item["key"])
    return stats
