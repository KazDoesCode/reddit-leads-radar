"""Radar Reddit : veille d'intention B2B sur des subreddits US."""

import time
import requests
from common import REQUEST_TIMEOUT, USER_AGENT, get_webhook_url, score_with_gemini, send_discord_alert

SUBREDDITS = [
    "smallbusiness", "sweatystartup", "CleaningBusiness", "landscaping", "Roofing",
    "HVAC", "Detailing", "pressurewashing", "Contractor", "PropertyManagement",
    "restaurateur", "realtors", "Bookkeeping",
]
INTENT_KEYWORDS = [
    "looking for", "recommend", "need help", "automate", "automation", "website",
    "landing page", "frustrated with", "tired of", "manual", "workflow", "calculator",
    "quote", "estimate", "booking", "scheduling", "crm", "spreadsheet", "excel",
    "invoicing", "follow up", "software", "leads",
]
MIN_SCORE = 8
MAX_POST_AGE_HOURS = 24
POSTS_PER_SUBREDDIT = 20
REQUEST_DELAY_SECONDS = 2

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). Cible UNIQUEMENT des dirigeants "
    "de PME locales / métiers de terrain US peu tech (zéro compétence IT) avec un vrai "
    "problème concret résolvable par du digital : devis/calculateurs, site qui convertit, "
    "suivi clients/CRM, prise de RDV, facturation, tableurs Excel/tâches manuelles. "
    "Note < 4 pour les questions purement matériel/métier physique, les profils tech/DIY, "
    "étudiants, gratuit ou auto-promo. draft_reply : anglais simple sans jargon IT (3-5 lignes), "
    "ton humain pair-à-pair (80% conseil concret, 20% ouverture légère). "
    "Interdit : 'Great question!', 'I'd love to help', 'Game-changer'."
)


def _fetch_posts(sub: str) -> list[dict]:
    url = f"https://www.reddit.com/r/{sub}/new.json"
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, params={"limit": POSTS_PER_SUBREDDIT}, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            print(f"[WARN] r/{sub}: rate limit HTTP 429.")
            return []
        resp.raise_for_status()
        return [c["data"] for c in resp.json().get("data", {}).get("children", [])]
    except (requests.RequestException, ValueError, KeyError) as exc:
        print(f"[WARN] r/{sub}: {exc}")
        return []


def run(seen_ids: list[str]) -> dict:
    """Exécute la veille Reddit et retourne les compteurs de passe."""
    webhook = get_webhook_url("reddit")
    now, max_age = time.time(), MAX_POST_AGE_HOURS * 3600
    stats = {"scanned": 0, "prefiltered": 0, "alerts": 0}

    for idx, sub in enumerate(SUBREDDITS):
        if idx > 0:
            time.sleep(REQUEST_DELAY_SECONDS)
        for post in _fetch_posts(sub):
            key = f"reddit:{post.get('id', '').strip()}"
            if key == "reddit:" or key in seen_ids:
                continue
            stats["scanned"] += 1
            title = (post.get("title") or "").strip()
            body = (post.get("selftext") or "").strip()[:1500]
            haystack = f"{title} {body}".lower()
            if (now - float(post.get("created_utc", 0))) > max_age or not any(k in haystack for k in INTENT_KEYWORDS):
                seen_ids.append(key)
                continue
            stats["prefiltered"] += 1
            res = score_with_gemini(PROMPT_CONTEXT, f"Subreddit: r/{sub}\nTitle: {title}\nBody:\n{body}")
            if not res:
                continue
            if res["score"] >= MIN_SCORE:
                link = f"https://www.reddit.com{post.get('permalink', '')}"
                if send_discord_alert(webhook, title, link, f"r/{sub}", res["score"], res["reason"], res["draft_reply"]):
                    stats["alerts"] += 1
            seen_ids.append(key)
    return stats
