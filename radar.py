"""Ultra-lightweight B2B intent radar for Reddit (US market) -> Discord."""

import argparse
import json
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

# =============================================================================
# CONFIGURATION (modifiable facilement)
# =============================================================================
SUBREDDITS = [
    "smallbusiness",
    "entrepreneur",
    "SaaS",
    "agency",
    "shopify",
    "ecommerce",
    "digital_marketing",
]

INTENT_KEYWORDS = [
    "looking for",
    "recommend",
    "need help",
    "automate",
    "automation",
    "website",
    "landing page",
    "internal tool",
    "developer",
    "freelancer",
    "agency",
    "frustrated with",
    "tired of",
    "manual",
    "workflow",
    "scraper",
    "dashboard",
    "calculator",
]

MIN_SCORE = 8
MAX_POST_AGE_HOURS = 24

# Paramètres techniques
USER_AGENT = "python:b2b-intent-radar:v1.0"
POSTS_PER_SUBREDDIT = 20
REQUEST_DELAY_SECONDS = 2
LOOP_INTERVAL_MINUTES = 15
MAX_SEEN_IDS = 2000
MAX_BODY_CHARS = 1500
REQUEST_TIMEOUT = 15
SEEN_IDS_FILE = Path(__file__).with_name("seen_ids.txt")


# =============================================================================
# GESTION DES IDS DÉJÀ TRAITÉS (fichier texte léger)
# =============================================================================
def load_seen_ids() -> list[str]:
    """Charge les IDs déjà vus en conservant l'ordre d'insertion."""
    if not SEEN_IDS_FILE.exists():
        return []
    lines = SEEN_IDS_FILE.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip()][-MAX_SEEN_IDS:]


def save_seen_ids(seen_ids: list[str]) -> None:
    """Sauvegarde au maximum les MAX_SEEN_IDS derniers IDs."""
    trimmed = seen_ids[-MAX_SEEN_IDS:]
    SEEN_IDS_FILE.write_text("\n".join(trimmed) + ("\n" if trimmed else ""), encoding="utf-8")


# =============================================================================
# COLLECTE REDDIT (API JSON publique, sans clé OAuth)
# =============================================================================
def fetch_subreddit_posts(subreddit: str) -> list[dict]:
    """Récupère les derniers posts d'un subreddit sans crasher en cas d'erreur."""
    url = f"https://www.reddit.com/r/{subreddit}/new.json"
    headers = {"User-Agent": USER_AGENT}
    params = {"limit": POSTS_PER_SUBREDDIT}

    try:
        response = requests.get(url, headers=headers, params=params, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            print(f"[WARN] r/{subreddit}: rate limit (HTTP 429), ignoré pour cette passe.")
            return []
        response.raise_for_status()
        payload = response.json()
        return [child["data"] for child in payload.get("data", {}).get("children", [])]
    except (requests.RequestException, ValueError, KeyError) as exc:
        print(f"[WARN] r/{subreddit}: erreur de collecte ({exc})")
        return []


def matches_keywords(post: dict) -> bool:
    """Filtre local gratuit (insensible à la casse) sur le titre et le texte."""
    haystack = f"{post.get('title', '')} {post.get('selftext', '')}".lower()
    return any(keyword.lower() in haystack for keyword in INTENT_KEYWORDS)


# =============================================================================
# SCORING IA VIA GEMINI REST API
# =============================================================================
def score_post_with_gemini(post: dict, api_key: str, model: str) -> dict | None:
    """Évalue l'intention B2B d'un post et retourne {score, reason, draft_reply}."""
    subreddit = post.get("subreddit", "")
    title = post.get("title", "").strip()
    body = (post.get("selftext") or "").strip()[:MAX_BODY_CHARS]

    prompt = (
        "Tu es un analyste de leads B2B senior spécialisé sur le marché US.\n"
        "Analyse ce post Reddit et retourne UNIQUEMENT un objet JSON avec ces 3 clés :\n"
        "- \"score\": entier de 1 à 10 évaluant l'intention d'achat réelle d'un fondateur "
        "ou dirigeant US ayant besoin d'un site web, d'un outil interne, d'un calculateur "
        "interactif, de scraping/data ou d'une automatisation B2B. Donne une note basse (<5) "
        "aux étudiants, chercheurs de trucs gratuits, auto-promo, ou discussions trop vagues.\n"
        "- \"reason\": 1 phrase courte en français expliquant le problème concret du prospect.\n"
        "- \"draft_reply\": brouillon de réponse en anglais naturel (3 à 5 lignes max), "
        "ton pair-à-pair humain et direct : 80% conseil concret utile sur son problème, "
        "20% ouverture légère non commerciale. Interdiction absolue des clichés IA comme "
        "\"Great question!\", \"I'd love to help\", \"Game-changer\".\n\n"
        f"Subreddit: r/{subreddit}\n"
        f"Title: {title}\n"
        f"Body:\n{body}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
        },
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            print(f"[WARN] Gemini rate limit (HTTP 429) pour {post.get('id')}.")
            return None
        response.raise_for_status()
        data = response.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        result = json.loads(raw_text)

        score = max(1, min(10, int(result["score"])))
        reason = str(result.get("reason", "")).strip()
        draft_reply = str(result.get("draft_reply", "")).strip()
        return {"score": score, "reason": reason, "draft_reply": draft_reply}
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        print(f"[WARN] Gemini erreur sur post {post.get('id')}: {exc}")
        return None


# =============================================================================
# NOTIFICATION DISCORD (Webhook)
# =============================================================================
def send_discord_alert(post: dict, analysis: dict, webhook_url: str) -> bool:
    """Envoie un embed Discord propre pour un prospect qualifié."""
    subreddit = post.get("subreddit", "")
    title = post.get("title", "").strip()
    permalink = post.get("permalink", "")
    post_url = f"https://www.reddit.com{permalink}" if permalink else post.get("url", "")
    score = analysis["score"]
    reason = analysis["reason"] or "Intention B2B détectée."
    draft_reply = analysis["draft_reply"].replace("```", "'''") or "(aucun brouillon)"

    embed_title = f"[{score}/10] r/{subreddit} - {title}"[:256]
    embed = {
        "title": embed_title,
        "url": post_url,
        "color": 0x22C55E if score >= 9 else 0xF59E0B,
        "fields": [
            {
                "name": "Pourquoi c'est chaud",
                "value": reason[:1024],
                "inline": False,
            },
            {
                "name": "Brouillon de réponse (à adapter)",
                "value": f"```\n{draft_reply[:1000]}\n```",
                "inline": False,
            },
        ],
    }

    try:
        response = requests.post(webhook_url, json={"embeds": [embed]}, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            print(f"[WARN] Discord rate limit (HTTP 429) pour {post.get('id')}.")
            return False
        response.raise_for_status()
        return True
    except requests.RequestException as exc:
        print(f"[WARN] Discord erreur sur post {post.get('id')}: {exc}")
        return False


# =============================================================================
# BOUCLE PRINCIPALE
# =============================================================================
def run_once(gemini_api_key: str, gemini_model: str, discord_webhook_url: str) -> None:
    """Exécute une passe complète de veille sur tous les subreddits configurés."""
    seen_ids = load_seen_ids()
    seen_set = set(seen_ids)
    now = time.time()
    max_age_seconds = MAX_POST_AGE_HOURS * 3600

    scanned = 0
    prefiltered = 0
    scored = 0
    alerts_sent = 0

    print(f"[INFO] Début de passe ({len(SUBREDDITS)} subreddits, modèle={gemini_model})")

    for index, subreddit in enumerate(SUBREDDITS):
        if index > 0:
            time.sleep(REQUEST_DELAY_SECONDS)

        posts = fetch_subreddit_posts(subreddit)
        for post in posts:
            post_id = str(post.get("id", "")).strip()
            if not post_id or post_id in seen_set:
                continue

            scanned += 1
            created_utc = float(post.get("created_utc", 0))
            is_too_old = (now - created_utc) > max_age_seconds

            # Filtre local gratuit : âge + mots-clés
            if is_too_old or not matches_keywords(post):
                seen_ids.append(post_id)
                seen_set.add(post_id)
                continue

            prefiltered += 1
            analysis = score_post_with_gemini(post, gemini_api_key, gemini_model)
            if analysis is None:
                # Ne pas marquer comme vu en cas d'échec API pour retenter plus tard
                continue

            scored += 1
            score = analysis["score"]
            print(f"[SCORE] {score}/10 | r/{post.get('subreddit')} | {post.get('title', '')[:70]}")

            if score >= MIN_SCORE:
                if send_discord_alert(post, analysis, discord_webhook_url):
                    alerts_sent += 1
                    print(f"[ALERT] Envoyé sur Discord : {post_id} ({score}/10)")

            seen_ids.append(post_id)
            seen_set.add(post_id)

    save_seen_ids(seen_ids)
    print(
        f"[DONE] Scannés: {scanned} | Pré-filtrés: {prefiltered} | "
        f"Scorés IA: {scored} | Alertes Discord: {alerts_sent}"
    )


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Veille d'intention B2B Reddit -> Discord.")
    parser.add_argument(
        "--loop",
        action="store_true",
        help=f"Relance la veille toutes les {LOOP_INTERVAL_MINUTES} minutes.",
    )
    args = parser.parse_args()

    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    discord_webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()

    if not gemini_api_key or not discord_webhook_url:
        raise SystemExit(
            "[ERROR] Configure GEMINI_API_KEY et DISCORD_WEBHOOK_URL dans ton fichier .env."
        )

    if not args.loop:
        run_once(gemini_api_key, gemini_model, discord_webhook_url)
        return

    print(f"[INFO] Mode boucle actif (intervalle: {LOOP_INTERVAL_MINUTES} min). Ctrl+C pour arrêter.")
    try:
        while True:
            run_once(gemini_api_key, gemini_model, discord_webhook_url)
            print(f"[INFO] Prochaine passe dans {LOOP_INTERVAL_MINUTES} minutes...")
            time.sleep(LOOP_INTERVAL_MINUTES * 60)
    except KeyboardInterrupt:
        print("\n[INFO] Arrêt propre.")


if __name__ == "__main__":
    main()
