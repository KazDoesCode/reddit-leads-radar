# reddit-leads-radar (Multi-Radar B2B US)

Veille B2B US ultra-légère (Reddit, Levées de fonds, Show HN / Product Hunt, Jobs) scorée par Gemini Flash et envoyée sur Discord.

- **Installation** : `pip install -r requirements.txt` (uniquement `requests` et `python-dotenv`).
- **Config** : copie `.env.example` vers `.env` et remplis `GEMINI_API_KEY` + `DISCORD_WEBHOOK_URL` (overrides `DISCORD_WEBHOOK_*` optionnels).
- **Lancer tous les radars** : `python run.py`
- **Tester un seul radar** : `python run.py --only funding` (`reddit`, `funding`, `hn`, `jobs`).
- **Activer/désactiver** : édite `ENABLED_RADARS` en haut de `run.py`.
- **Déduplication** : fichier `seen_ids.txt` partagé (5000 derniers IDs, préfixés par source).
- **24/7 gratuit** : workflow GitHub Actions horaire (`0 * * * *`) avec auto-commit de `seen_ids.txt`.
