"""Radar Jobs : offres US (RemoteOK + We Work Remotely) comme signal budget."""

import requests
from common import (
    REQUEST_TIMEOUT, USER_AGENT, clean_text, fetch_rss_items,
    get_webhook_url, score_with_gemini, send_discord_alert,
)

REMOTEOK_API_URL = "https://remoteok.com/api"
WWR_FEED_URL = "https://weworkremotely.com/remote-jobs.rss"
KEYWORDS = [
    "operations", "ops", "automation", "data entry", "video editor", "workflow",
    "no-code", "internal tools", "web", "lead generation", "zapier", "n8n",
]
ITEMS_PER_SOURCE = 30
MIN_SCORE = 8

PROMPT_CONTEXT = (
    "Tu es un analyste de leads B2B senior (marché US). Donne une note élevée (8-10) si "
    "l'offre vient d'une PME ou startup US qui cherche quelqu'un pour des tâches manuelles "
    "répétitives, de l'automatisation, des outils internes ou du montage vidéo B2B qu'un "
    "prestataire freelance peut livrer vite au forfait. Note basse (<5) pour les grandes "
    "entreprises corporate, postes senior full-time ultra-spécialisés ou hors US. "
    "draft_reply : message court en anglais proposant une alternative rapide au forfait / "
    "prestation B2B au lieu d'un recrutement long (zéro cliché IA)."
)


def _collect_jobs() -> list[dict]:
    jobs = []
    try:
        resp = requests.get(REMOTEOK_API_URL, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        for row in resp.json()[1 : ITEMS_PER_SOURCE + 1]:
            jid = str(row.get("id") or row.get("slug") or "").strip()
            if jid:
                tags = ", ".join(row.get("tags") or [])
                title = f"{row.get('company', '').strip()} - {row.get('position', '').strip()}".strip(" -")
                jobs.append({
                    "key": f"jobs:{jid}", "label": "RemoteOK", "title": clean_text(title, 300),
                    "link": row.get("url") or row.get("apply_url") or "",
                    "body": clean_text(f"Location: {row.get('location', '')} | Tags: {tags} | {row.get('description', '')}", 1500),
                })
    except (requests.RequestException, ValueError, TypeError) as exc:
        print(f"[WARN] RemoteOK: {exc}")

    for item in fetch_rss_items(WWR_FEED_URL, limit=ITEMS_PER_SOURCE):
        ref = item["id"] or item["link"]
        if ref:
            jobs.append({
                "key": f"jobs:wwr:{ref}", "label": "WeWorkRemotely",
                "title": item["title"], "link": item["link"], "body": item["summary"],
            })
    return jobs


def run(seen_ids: list[str]) -> dict:
    """Exécute la veille offres d'emploi US et retourne les compteurs."""
    webhook = get_webhook_url("jobs")
    stats = {"scanned": 0, "prefiltered": 0, "alerts": 0}

    for job in _collect_jobs():
        if job["key"] in seen_ids:
            continue
        stats["scanned"] += 1
        if not any(kw in f"{job['title']} {job['body']}".lower() for kw in KEYWORDS):
            seen_ids.append(job["key"])
            continue
        stats["prefiltered"] += 1
        text = f"Source: {job['label']}\nTitle: {job['title']}\nURL: {job['link']}\nDescription:\n{job['body']}"
        res = score_with_gemini(PROMPT_CONTEXT, text)
        if not res:
            continue
        if res["score"] >= MIN_SCORE and send_discord_alert(
            webhook, job["title"], job["link"], job["label"], res["score"], res["reason"], res["draft_reply"]
        ):
            stats["alerts"] += 1
        seen_ids.append(job["key"])
    return stats
