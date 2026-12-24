"""Radar Funding : levées de fonds US Pre-Seed / Seed via RSS."""

from common import fetch_rss_items, get_webhook_url, score_with_gemini, send_discord_alert

RSS_FEEDS = [
    "https://www.finsmes.com/feed",
    "https://www.alleywatch.com/feed/",
]
KEYWORDS = ["raises", "funding", "seed", "pre-seed", "$", "million"]
ITEMS_PER_FEED = 20
MIN_SCORE = 8

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). "
    "Note < 4 (rejet automatique) pour tout ce qui est DeepTech, DevTools, cybersécurité, "
    "infra cloud, IA lourde, biotech/pharma, hardware lourd, Series B+ ou hors US. "
    "Note 8-10 UNIQUEMENT pour les levées US modestes (500k$ à 3M$, Pre-Seed/Seed) dans "
    "des secteurs non-tech ou orientés produit/marketing (e-commerce, services, immobilier, "
    "SaaS très early-stage). "
    "draft_reply : court cold email (3-4 lignes) en anglais naturel adressé au fondateur "
    "(félicitations sobres, zéro cliché IA). BANNIS totalement l'angle dev ou outils internes : "
    "oriente le message uniquement sur un livrable périphérique sans concurrence avec leurs "
    "ingénieurs (vidéo démo/lancement, audit QA + onboarding, ou mini-outil marketing pour leur site)."
)


def run(seen_ids: list[str]) -> dict:
    """Exécute la veille levées de fonds US et retourne les compteurs."""
    webhook = get_webhook_url("funding")
    stats = {"scanned": 0, "prefiltered": 0, "alerts": 0}

    for feed_url in RSS_FEEDS:
        for item in fetch_rss_items(feed_url, limit=ITEMS_PER_FEED):
            ref = item["link"] or item["id"]
            key = f"funding:{ref}"
            if not ref or key in seen_ids:
                continue
            stats["scanned"] += 1
            haystack = f"{item['title']} {item['summary']}".lower()
            if not any(kw in haystack for kw in KEYWORDS):
                seen_ids.append(key)
                continue
            stats["prefiltered"] += 1
            text = f"Title: {item['title']}\nURL: {item['link']}\nSummary:\n{item['summary']}"
            res = score_with_gemini(PROMPT_CONTEXT, text)
            if not res:
                continue
            if res["score"] >= MIN_SCORE:
                if send_discord_alert(
                    webhook, item["title"], item["link"], "Funding US",
                    res["score"], res["reason"], res["draft_reply"],
                ):
                    stats["alerts"] += 1
            seen_ids.append(key)
    return stats
