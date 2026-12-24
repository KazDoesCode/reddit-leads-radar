"""Radar Reddit : veille d'intention B2B sur des subreddits US."""

import time
import requests
from common import REQUEST_TIMEOUT, USER_AGENT, get_webhook_url, score_with_gemini, send_discord_alert

SUBREDDITS = [
    "smallbusiness", "sweatystartup", "CleaningBusiness", "landscaping", "Roofing",
    "HVAC", "Detailing", "pressurewashing", "Contractor", "PropertyManagement",
    "restaurateur", "realtors", "Bookkeeping", "squarespace", "Wix", "GoogleSheets", "excel",
]
INTENT_KEYWORDS = [
    "website", "wix", "squarespace", "godaddy", "web guy", "web developer",
    "quote", "estimator", "calculator", "booking", "scheduling", "spreadsheet",
    "excel", "manually", "copy paste", "copying", "track", "tracking", "invoices",
    "leads", "crm", "too expensive", "paying too much", "form", "google reviews",
    "automate", "software",
]
MIN_SCORE = 8
MAX_POST_AGE_HOURS = 24
POSTS_PER_SUBREDDIT = 20
REQUEST_DELAY_SECONDS = 2

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). Note 8 à 10 UNIQUEMENT si l'auteur est "
    "clairement propriétaire ou gérant d'une petite entreprise réelle (services locaux, artisanat, "
    "commerce, immobilier, cabinet, etc.) exprimant une frustration concrète et facile à résoudre : "
    "besoin d'un site simple, refonte d'un site moche/lent, ajout d'un calculateur de devis ou "
    "formulaire de réservation, remplacement d'un fichier Excel pénible, ou suppression de tâches "
    "manuelles de copier-coller. Note < 4 (rejet) si c'est un développeur, startup tech/SaaS, "
    "agence marketing, étudiant (devoirs Excel), chercheur de 100% gratuit sans budget ou auto-promo. "
    "draft_reply : anglais ultra simple, chaleureux et ZÉRO jargon technique (interdiction de parler "
    "d'API, React, IA ou stack technique). Donne une piste claire en 2 phrases + propose de lui "
    "monter une démo rapide gratuitement pour qu'il voie le rendu (zéro cliché IA)."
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
            title, body = (post.get("title") or "").strip(), (post.get("selftext") or "").strip()[:1500]
            if (now - float(post.get("created_utc", 0))) > max_age or not any(k in f"{title} {body}".lower() for k in INTENT_KEYWORDS):
                seen_ids.append(key)
                continue
            stats["prefiltered"] += 1
            res = score_with_gemini(PROMPT_CONTEXT, f"Subreddit: r/{sub}\nTitle: {title}\nBody:\n{body}")
            if not res:
                continue
            link = f"https://www.reddit.com{post.get('permalink', '')}"
            if res["score"] >= MIN_SCORE and send_discord_alert(webhook, title, link, f"r/{sub}", res["score"], res["reason"], res["draft_reply"]):
                stats["alerts"] += 1
            seen_ids.append(key)
    return stats
