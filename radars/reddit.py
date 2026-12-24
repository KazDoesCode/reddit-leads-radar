"""Radar Reddit : veille d'intention B2B sur des subreddits US."""

import time
import requests
from common import REQUEST_TIMEOUT, USER_AGENT, get_webhook_url, score_with_gemini, send_discord_alert

SUBREDDITS = [
    "smallbusiness", "entrepreneur", "SaaS", "agency",
    "shopify", "ecommerce", "digital_marketing",
]
INTENT_KEYWORDS = [
    "looking for", "recommend", "need help", "automate", "automation",
    "website", "landing page", "internal tool", "developer", "freelancer",
    "agency", "frustrated with", "tired of", "manual", "workflow",
    "scraper", "dashboard", "calculator",
]
MIN_SCORE = 8
MAX_POST_AGE_HOURS = 24
POSTS_PER_SUBREDDIT = 20
REQUEST_DELAY_SECONDS = 2

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). Évalue l'intention d'achat réelle "
    "d'un fondateur ou dirigeant US ayant besoin d'un site web, outil interne, calculateur "
    "interactif, scraping/data ou automatisation B2B. Note basse (<5) pour étudiants, "
    "chercheurs de gratuit, auto-promo ou discussions vagues. "
    "draft_reply : réponse anglais naturel (3-5 lignes max), ton pair-à-pair direct "
    "(80% conseil concret, 20% ouverture légère non commerciale). "
    "Interdit : 'Great question!', 'I'd love to help', 'Game-changer'."
)


def _fetch_posts(sub: str) -> list[dict]:
    url = f"https://www.reddit.com/r/{sub}/new.json"
    try:
        resp = requests.get(
            url, headers={"User-Agent": USER_AGENT},
            params={"limit": POSTS_PER_SUBREDDIT}, timeout=REQUEST_TIMEOUT,
        )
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
