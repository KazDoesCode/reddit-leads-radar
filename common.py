"""Fonctions partagées : seen_ids, RSS/Atom, scoring Gemini REST et alertes Discord."""

import email.utils
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests

USER_AGENT = "python:b2b-intent-radar:v2.0"
REQUEST_TIMEOUT = 25
MAX_SEEN_IDS = 5000
SEEN_IDS_FILE = Path(__file__).with_name("seen_ids.txt")


def load_seen_ids() -> list[str]:
    """Charge les IDs déjà traités (ordre d'insertion conservé)."""
    if not SEEN_IDS_FILE.exists():
        return []
    lines = SEEN_IDS_FILE.read_text(encoding="utf-8").splitlines()
    return list(dict.fromkeys(line.strip() for line in lines if line.strip()))[-MAX_SEEN_IDS:]


def save_seen_ids(seen_ids: list[str]) -> None:
    """Sauvegarde au maximum les 5000 derniers IDs dans seen_ids.txt."""
    trimmed = list(dict.fromkeys(seen_ids))[-MAX_SEEN_IDS:]
    SEEN_IDS_FILE.write_text("\n".join(trimmed) + ("\n" if trimmed else ""), encoding="utf-8")


def get_webhook_url(source: str) -> str:
    """Retourne le webhook spécifique à la source ou le webhook par défaut."""
    override = os.getenv(f"DISCORD_WEBHOOK_{source.upper()}", "").strip()
    return override or os.getenv("DISCORD_WEBHOOK_URL", "").strip()


def clean_text(text: str, max_len: int = 1500) -> str:
    """Nettoie le HTML/espaces et tronque le texte."""
    unescaped = html.unescape(text or "")
    plain = re.sub(r"<[^>]+>", " ", unescaped)
    return re.sub(r"\s+", " ", plain).strip()[:max_len]


def _parse_date(raw: str) -> float:
    """Convertit une date RSS (RFC 2822) ou Atom (ISO 8601) en timestamp UTC."""
    raw = (raw or "").strip()
    if not raw:
        return 0.0
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return 0.0


def fetch_rss_items(url: str, limit: int = 20) -> list[dict]:
    """Lit un flux RSS 2.0 ou Atom via xml.etree.ElementTree sans crasher."""
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
    except (requests.RequestException, ET.ParseError) as exc:
        print(f"[WARN] Flux RSS {url}: {exc}")
        return []

    def child_text(elem: ET.Element, *names: str) -> str:
        for child in elem:
            tag = child.tag.rsplit("}", 1)[-1].lower()
            if tag in names and child.text:
                return child.text.strip()
        return ""

    def child_link(elem: ET.Element) -> str:
        for child in elem:
            if child.tag.rsplit("}", 1)[-1].lower() == "link":
                href = child.attrib.get("href", "").strip()
                if href:
                    return href
                if child.text and child.text.strip():
                    return child.text.strip()
        return ""

    entries = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() in ("item", "entry")]
    items = []
    for entry in entries[:limit]:
        link = child_link(entry)
        guid = child_text(entry, "guid", "id") or link
        items.append({
            "id": guid,
            "title": clean_text(child_text(entry, "title"), 300),
            "link": link,
            "summary": clean_text(child_text(entry, "description", "summary", "content"), 1500),
            "published_ts": _parse_date(child_text(entry, "pubdate", "published", "updated")),
        })
    return items


def score_with_gemini(prompt_context: str, item_text: str) -> dict | None:
    """Appelle Gemini REST (JSON strict) et renvoie {score, reason, draft_reply}."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY manquante.")

    prompt = (
        f"{prompt_context}\n\n"
        "Retourne UNIQUEMENT un objet JSON avec ces 3 clés :\n"
        '- "score": entier de 1 à 10.\n'
        '- "reason": 1 phrase courte en français expliquant le problème ou l\'opportunité.\n'
        '- "draft_reply": message court en anglais naturel (zéro cliché IA).\n\n'
        f"Contenu à analyser :\n{item_text[:1800]}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            print("[WARN] Gemini rate limit (HTTP 429).")
            return None
        resp.raise_for_status()
        raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        data = json.loads(raw)
        return {
            "score": max(1, min(10, int(data["score"]))),
            "reason": str(data.get("reason", "")).strip(),
            "draft_reply": str(data.get("draft_reply", "")).strip(),
        }
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        print(f"[WARN] Erreur Gemini: {exc}")
        return None


def send_discord_alert(
    webhook_url: str,
    title: str,
    url: str,
    source_label: str,
    score: int,
    reason: str,
    draft_reply: str,
) -> bool:
    """Envoie un embed Discord propre (champs tronqués à 1000 caractères max)."""
    if not webhook_url:
        print(f"[WARN] Aucun webhook Discord configuré pour {source_label}.")
        return False

    clean_reason = (reason or "Opportunité B2B détectée.")[:1000]
    clean_draft = (draft_reply or "(aucun brouillon)").replace("```", "'''")[:990]
    embed = {
        "title": f"[{score}/10] {source_label} - {title}"[:256],
        "url": url,
        "color": 0x22C55E if score >= 9 else 0xF59E0B,
        "fields": [
            {"name": "Pourquoi c'est chaud", "value": clean_reason, "inline": False},
            {"name": "Brouillon de réponse (à adapter)", "value": f"```\n{clean_draft}\n```", "inline": False},
        ],
    }

    try:
        resp = requests.post(webhook_url, json={"embeds": [embed]}, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            print(f"[WARN] Discord rate limit (HTTP 429) pour {source_label}.")
            return False
        resp.raise_for_status()
        return True
    except requests.RequestException as exc:
        print(f"[WARN] Erreur Discord ({source_label}): {exc}")
        return False
