# reddit-leads-radar

Veille d'intention B2B sur Reddit (marché US) avec scoring Gemini Flash et alertes Discord.

1. `pip install -r requirements.txt`
2. Copie `.env.example` vers `.env` et remplis `GEMINI_API_KEY` + `DISCORD_WEBHOOK_URL` (`GEMINI_MODEL` optionnel).
3. Une passe : `python radar.py`
4. Boucle (toutes les 15 min) : `python radar.py --loop`
5. Modifie `SUBREDDITS`, `INTENT_KEYWORDS` et `MIN_SCORE` en haut de `radar.py`.
6. Les IDs déjà traités sont stockés dans `seen_ids.txt` (2000 max).
