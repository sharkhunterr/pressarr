"""Application configuration with YAML file + environment variable override."""

import os
import secrets
from pathlib import Path

import yaml


# Prompt par défaut vision — module-level pour être réutilisable dans
# la migration au load (remplace l'ancien prompt user avec exemple).
_DEFAULT_VISION_PROMPT: str = (
    "Tu es un OCR. Transcris MOT POUR MOT tout le texte "
    "lisible sur l'image. Rien d'autre.\n\n"
    "### Règles strictes\n"
    "1. Lis l'image ligne par ligne, de haut en bas.\n"
    "2. Transcris chaque ligne visible, y compris les petits "
    "caractères (dates, numéros, prix, mentions légales).\n"
    "3. N'invente RIEN. Si tu ne vois pas un caractère "
    "clairement, ne le devine pas — laisse un espace.\n"
    "4. Si l'image ne contient AUCUN texte lisible (floue, "
    "photo sans texte, illisible), réponds avec raw_text "
    "vide (\"\").\n"
    "5. INTERDIT : les balises HTML/XML (<...>), les "
    "placeholders (<TITRE>, <MAGAZINE>…), les caractères "
    "de la zone Unicode « Private Use Area ». N'écris QUE "
    "des caractères latins standard + accents FR + "
    "chiffres + ponctuation courante + € $ £ ¥.\n\n"
    "### Format JSON strict\n"
    "{\"title\": str|null, \"raw_text\": str}\n\n"
    "- title : le nom du magazine si visible en gros dans "
    "l'image (masthead), sinon null. JAMAIS un placeholder.\n"
    "- raw_text : tout le texte lu, lignes séparées par \\n. "
    "Chaîne vide si rien de lisible."
)


class Config:
    """Configuration loaded from YAML with PRESSARR__* env overrides."""

    def __init__(self) -> None:
        self.config_path = Path(
            os.environ.get("PRESSARR__CONFIG_PATH", "/config/pressarr.yml")
        )
        self.db_path = Path(
            os.environ.get("PRESSARR__DB_PATH", "/config/pressarr.db")
        )
        self.port: int = 8585
        self.log_level: str = "info"
        self.api_key: str = ""
        self.auth_enabled: bool = False

        # Scheduler intervals (seconds)
        self.rss_sync_interval: int = 1800  # 30 minutes
        self.download_check_interval: int = 30
        self.history_purge_interval: int = 86400  # 24 hours
        self.forecast_refresh_interval: int = 86400
        self.metadata_refresh_interval: int = 86400
        self.history_retention_days: int = 365

        # Naming template
        self.naming_template: str = (
            "{magazine_title}/{magazine_title} - {number} ({year}-{month:02d}).{format}"
        )

        # Metadata sources
        self.google_books_api_key: str = ""
        self.internet_archive_enabled: bool = True
        self.annas_archive_enabled: bool = False
        self.annas_archive_mirror: str = "annas-archive.li"

        # FlareSolverr-compatible bypass endpoint (default of
        # ``http://flaresolverr:8191/v1`` matches grabarr's
        # docker-compose so a single sidecar serves both apps).
        # When set + reachable, scrapers that hit anti-bot walls
        # (Bookys is behind CHEQ AI; future French scene sites
        # often hide behind Cloudflare) route their HTTP through
        # this endpoint instead of httpx. Empty string disables
        # bypass — those scrapers then fail gracefully.
        self.flaresolverr_url: str = "http://flaresolverr:8191/v1"
        self.flaresolverr_timeout_ms: int = 60000

        # Scene magazine indexers. These scrape HTML — no public
        # API exists — so they're disabled by default; operators
        # turn them on explicitly. Credentials are stored in
        # plaintext, same pattern as other provider settings;
        # pressarr can grow a real secrets store later without
        # touching this file's contract.
        self.bookys_enabled: bool = False
        # Bookys defaults to bookys-gratuit.com; some operators
        # use a mirror so it stays configurable. Trailing slash
        # is stripped at load time so the rest of the code can
        # concatenate paths freely.
        self.bookys_url: str = "https://www7.bookys-ebooks.com"
        self.bookys_username: str = ""
        self.bookys_password: str = ""
        self.telecharger_magazines_enabled: bool = False
        self.telecharger_magazines_url: str = (
            "https://www.telecharger-magazines.org"
        )

        # JDownloader 2 folder-watch dispatcher. When enabled,
        # ``POST /api/v1/magazine/{id}/releases/{rid}/grab``
        # writes a ``.crawljob`` file (JD2's native batch format,
        # plain text key=value) into ``jdownloader_folderwatch``
        # and JD2 — running side-by-side with pressarr in
        # docker-compose — picks it up via its Folder Watch
        # extension. No HTTP API call needed; far more robust
        # than the My JDownloader cloud client and friendlier
        # to self-hosters.
        self.jdownloader_enabled: bool = False
        self.jdownloader_folderwatch: str = "/downloads/jd2/folderwatch"
        # Where finished downloads land. Used by both JD2 (final
        # ``downloaddir`` of every dispatched job) and pressarr
        # (the importer polls this dir to mark releases as
        # ``imported``).
        self.jdownloader_output_path: str = "/downloads/jd2/complete"
        # JD2's *internal* view of the same output dir. The
        # ``.crawljob`` ``downloadFolder=`` field is read by JD2
        # which lives in its own container with its own mounts.
        # Default matches the upstream ``jlesage/jdownloader-2``
        # image where downloads land at ``/jdownloader/downloads``.
        # If the operator runs a different JD2 image they adjust
        # this; the dispatcher writes this value verbatim into the
        # crawljob so the path is whatever JD2 expects.
        self.jdownloader_output_path_in_jd2: str = "/jdownloader/downloads"
        # JD2's local API (Settings > Advanced > RemoteAPI: "deprecated
        # API", port 3128 — no MyJDownloader account needed), e.g.
        # ``http://jdownloader2:3128``. Lets pressarr follow each
        # dispatched download (progress, offline mirror, captcha) and
        # import it like a torrent. Empty: dispatch only, the output
        # folder is swept for finished files.
        self.jdownloader_api_url: str = ""

        # Import mode: copy, move, or copy_delete
        self.import_mode: str = "copy"

        # Download path for IA direct downloads
        self.download_path: str = "/tmp/pressarr_downloads"

        # --- AI (Ollama) ---
        # Local LLM enrichment of metadata + search ranking. Disabled
        # by default — enable in Settings → IA. All models must exist
        # on the Ollama server (pressarr does NOT pull models on its
        # own; the operator is responsible for `ollama pull <name>`
        # before enabling). Missing model → the pipeline logs a warning
        # and falls back gracefully (regex parser for enrichment, native
        # scorer for ranker) without failing the parent job.
        # "ollama" or "openai" (any OpenAI-compatible API, e.g. Fireworks). Set in
        # pressarr.yml or PRESSARR__AI_* only, never through the settings API.
        self.ai_provider: str = "ollama"
        self.ai_base_url: str = "https://api.fireworks.ai/inference/v1"
        self.ai_api_key_file: str = ""
        self.ai_ollama_url: str = "http://localhost:11434"
        self.ai_ollama_timeout_s: int = 300

        # Metadata enrichment (torrent name → text LLM + PDF cover →
        # vision LLM + arbiter that merges the two).
        self.ai_enrichment_enabled: bool = False
        # 3 modes : "remplace" (overwrite), "complete" (fill nulls only),
        # "propose" (store as proposals for user validation, don't touch
        # the imported metadata directly).
        self.ai_enrichment_mode: str = "remplace"
        # Pages passed to vision — negatives count from the end.
        # Example: [1] = cover only ; [1, -1] = cover + back cover.
        self.ai_enrichment_vision_pages: list[int] = [1]
        # Zone crop de la couverture envoyée au vision LLM.
        # Utile pour concentrer le modèle sur la partie qui contient
        # les infos éditoriales (titre + N° + date). Chaque magazine
        # a un layout différent :
        #   "full"       : page entière (défaut, safe pour tout)
        #   "top"        : les 45 % supérieurs (quotidiens FR type
        #                  L'Équipe, Le Figaro, Le Monde — logo +
        #                  infos en haut, photo dessous)
        #   "bottom"     : les 45 % inférieurs (rare)
        #   "top_bottom" : 2 crops (haut + bas), 2 appels vision par
        #                  page — plus lent mais robuste pour les
        #                  magazines dont le numéro est en pied de
        #                  couverture (GEO, Sciences & Vie, etc.)
        self.ai_enrichment_vision_crop: str = "full"
        # ---- Python OCR (source déterministe #3) ---------------
        # Lance un moteur OCR algorithmique sur la MÊME image que
        # celle envoyée au vision LLM. Sortie brute versée dans le
        # pool text que Python regex parse (issue_number, date) et
        # que l'arbiter LLM voit comme source 4. Redondance qui
        # rattrape les échecs vision (loops, hallucinations) et
        # inversement (Tesseract râte souvent les textes stylisés
        # que la vision lit bien).
        self.ai_python_ocr_enabled: bool = True
        # "tesseract" | "rapidocr" | "easyocr". Défaut easyocr pour
        # sa robustesse sur textes stylisés/inclinés au prix d'un
        # temps de warm-up (~5 s premier appel, cache ensuite).
        self.ai_python_ocr_engine: str = "easyocr"
        # Si Python OCR renvoie ≥ N caractères propres pour une zone,
        # skip la vision LLM sur cette même zone (30-120 s économisés
        # par zone, souvent). Utile quand minicpm-v produit surtout
        # du bruit sur les crops petits que Tesseract sait déjà lire.
        # 0 = jamais skip (comportement historique, les 3 sources
        # alimentent l'arbiter).
        self.ai_vision_skip_if_pyocr_ge: int = 0
        # Sauvegarde le PNG de chaque zone envoyée aux OCR sur disque
        # (`<config_dir>/ai_run_crops/<run_id>/`) pour l'afficher dans
        # l'History. Utile pour debug visuel du recadrage / de la
        # rotation, mais consomme du disque (garde 30 runs récents).
        # Défaut OFF — l'onglet History affiche « Image indisponible »
        # tant que non activé.
        self.ai_save_run_crops: bool = False
        # ---- Modèles Ollama par étape (chaque étape est éditable
        #      individuellement dans Settings → IA) --------------
        # ``ai_text_model`` : legacy — était utilisé pour l'analyse
        # du nom torrent ET pour l'arbiter. Conservé comme fallback
        # historique quand les champs par-étape ne sont pas définis.
        self.ai_text_model: str = "mistral:7b"
        self.ai_vision_model: str = "minicpm-v:8b"
        # Analyse du nom torrent — modèle rapide (peu de contexte
        # nécessaire, juste parser un filename → JSON structuré).
        # Défaut = None → tombe sur ``ai_text_model``.
        self.ai_torrent_model: str | None = None
        # Arbiter final — voit torrent + vision × N zones + python
        # OCR × N zones + regex candidates. Nécessite un modèle avec
        # gros contexte + bon reasoning. Défaut None → fallback sur
        # ``ai_text_model``. Recommandation : qwen3:8b (128k ctx,
        # reasoning natif) ou mieux si VRAM > 8 Go.
        self.ai_arbiter_model: str | None = None
        # Prompts — operator-editable. Kept short + explicit JSON
        # contract so small models don't drift.
        self.ai_text_prompt: str = (
            "Analyse ce nom de fichier torrent d'un magazine et "
            "extrais UNIQUEMENT les informations claires et précises. "
            "Si un élément est ambigu ou absent, mets `null`.\n\n"
            "Réponds avec un objet JSON strict :\n"
            "{\"title\": str|null, \"issue_number\": int|null, "
            "\"year\": int|null, \"month\": int|null, \"day\": int|null, "
            "\"is_hs\": bool, \"series_number\": int|null}\n\n"
            "`is_hs` = true si c'est un hors-série (mots clés : HS, "
            "Hors-Série, Spécial, Numéro spécial). `series_number` = "
            "numéro de la série si HS numéroté."
        )
        self.ai_vision_prompt: str = _DEFAULT_VISION_PROMPT
        self.ai_arbiter_prompt: str = (
            "Tu reçois deux extractions de métadonnées pour le même "
            "magazine : l'une venant du nom du fichier torrent (source "
            "PRIMAIRE), l'autre de l'OCR vision de la couverture "
            "(source SECONDAIRE, sert à compléter les trous).\n\n"
            "Règles :\n"
            "- Si `torrent` a une valeur non-null, garde-la.\n"
            "- Sinon utilise la valeur de `vision`.\n"
            "- Pour la date : convertis toute expression texte en "
            "year/month/day numériques.\n"
            "- Ne remplis JAMAIS une valeur `null` par une invention.\n\n"
            "Réponds avec un objet JSON strict :\n"
            "{\"title\": str|null, \"issue_number\": int|null, "
            "\"year\": int|null, \"month\": int|null, \"day\": int|null, "
            "\"is_hs\": bool, \"series_number\": int|null, "
            "\"confidence\": float}\n\n"
            "`confidence` entre 0 et 1 = ton estimation globale de la "
            "fiabilité du résultat."
        )

        # Search ranker (compare N releases et donne un avis).
        self.ai_ranker_enabled: bool = False
        # 3 modes : "ai_wins" (IA tranche), "ai_veto_only" (IA peut
        # refuser le top scorer mais ne modifie pas l'ordre), "ai_advisory"
        # (log seulement, ne change rien — mode observation par défaut).
        self.ai_ranker_mode: str = "ai_advisory"
        self.ai_ranker_batch_size: int = 5
        self.ai_ranker_top_k: int = 15  # candidats du scorer envoyés à l'IA
        self.ai_ranker_confidence_threshold: float = 0.6
        # Wanted-issue search pipeline (Prowlarr → python score → rules
        # → IA batch/arbiter). Toggle global : False désactive le
        # scheduler wanted_search_sync ET les auto-triggers sur
        # création d'issue. Les recherches manuelles restent
        # possibles (bouton UI par issue).
        self.wanted_search_enabled: bool = True
        # Toggle SÉPARÉ pour l'auto-grab automatique. Défaut FALSE
        # après incident : un mauvais pick IA (ex. Le Monde 19/08
        # pour l'issue 13/08 avec IA en advisory boostée par bug) a
        # écrasé un fichier existant via le grab_registry qui a
        # rattaché un download hash déjà présent à la nouvelle issue.
        # L'utilisateur doit explicitement opt-in ET s'assurer que
        # les rules include/exclude sont solides sur ses mags.
        self.wanted_search_auto_grab_enabled: bool = False
        # The RSS sync grabs every match by default. True makes it follow
        # auto_grab_enabled too: with that off, matches are only reported.
        self.wanted_search_rss_follows_auto_grab: bool = False
        # Seuil au-dessus duquel le meilleur résultat est considéré
        # assez fiable pour un auto-grab sans confirmation utilisateur.
        # En dessous, l'issue reste en wanted et attend qu'un humain
        # ou un run futur relance.
        self.wanted_search_auto_grab_threshold: float = 78.0
        # Plancher de fuzzy-match titre magazine sur le release. En
        # dessous, l'auto-grab est bloqué même si le composite est haut
        # — garde-fou contre "Le Figaro Magazine" pour "Le Monde".
        # Le score python inclut déjà un fuzzy titre (50 pts max), mais
        # un release quality+seeds pouvait franchir le seuil sans
        # ressembler au titre attendu. Ce gate est indépendant.
        self.wanted_search_min_title_match: float = 80.0
        # Plancher de score Python indépendant. Le composite peut être
        # gonflé par l'IA (mode ai_wins boost jusqu'à +40 pts), mais si
        # le python natif reste bas c'est que le release ne colle pas
        # (mauvais titre, mauvaise quality, aucun seed). Sous ce plancher
        # l'auto-grab est BLOQUÉ — l'IA seule ne peut pas décider.
        # Défaut 55.0 = ~la moitié du score max, exige une base solide
        # côté python même si l'IA est enthousiaste.
        self.wanted_search_min_python_score: float = 55.0
        # Refuse files written in another language than this one, or than the
        # magazine's own when it has one ("en" also prefers USA then UK
        # releases). Empty: no language check at all.
        self.wanted_search_edition_language: str = ""
        # Rank an acceptable Usenet release above a higher-scoring torrent.
        self.wanted_search_prefer_usenet: bool = False
        # Cadence du scheduler wanted_search_sync (minutes entre 2
        # cycles). Défaut 4h : sur beaucoup d'issues wanted, un
        # intervalle court réquisitionne les indexeurs + Ollama trop
        # souvent. Le changement est appliqué à chaud (reschedule)
        # au save des settings, pas besoin de restart backend.
        self.wanted_search_interval_minutes: int = 240
        # Cooldown par-issue : une fois scannée, une issue n'est
        # re-picked qu'après ce délai (via issue.last_searched_at).
        # Découplé de l'intervalle scheduler pour permettre "je scan
        # souvent mais chaque issue rare" (ex. interval=60min +
        # cooldown=12h → chaque issue vue 2×/jour au max).
        self.wanted_search_cooldown_hours: int = 12
        # Cap d'issues traitées par cycle. Évite qu'un backlog de 500
        # wanted sature l'IA sur un seul run (chaque issue coûte 30-60s
        # avec vision + arbiter). Le reste attend le cycle suivant.
        self.wanted_search_max_per_cycle: int = 30
        # Templates de query envoyés à Prowlarr. Chaque template dont
        # tous les placeholders sont disponibles est rendu → une query
        # Prowlarr distincte. Résultats mergés par GUID pour éviter les
        # doublons entre queries. Permet de couvrir les conventions de
        # nommage variables des uploaders (FR/EN, jour-mois vs mois-jour,
        # numéro N123 vs #123, mois nommé vs numérique).
        #
        # Placeholders reconnus :
        #   {title} {number} {year} {month} {day}
        #   {month_pad} {day_pad}  → zero-padded ("08", "02")
        #   {month_fr} {month_en}  → nom du mois ("août", "august")
        #
        # Un template contenant un placeholder dont la valeur est None
        # (ex: {number} sur une issue sans numéro) est skippé.
        self.wanted_search_query_templates: list[str] = [
            # Par numéro (priorité si le magazine numérote)
            "{title} N{number}",
            "{title} N°{number}",
            "{title} #{number}",
            # Par date — formats variés (FR / EN / US / avec séparateurs)
            "{title} {year} {month_pad} {day_pad}",
            "{title} {day_pad} {month_pad} {year}",
            "{title} {day_pad}-{month_pad}-{year}",
            "{title} {day_pad}/{month_pad}/{year}",
            "{title} {month_pad}-{day_pad}-{year}",
            "{title} {day_pad} {month_fr} {year}",
            "{title} {day_pad} {month_en} {year}",
            # Fallback mois seul (numéro annuel / hebdo sans jour connu)
            "{title} {month_fr} {year}",
            # Mensuels : les uploaders Usenet écrivent "Title - December 2026"
            # ou "Title 2026" (jamais de jour).
            "{title} {month_en} {year}",
            "{title} {month_pad}.{year}",
            "{title} {year}",
        ]
        self.ai_ranker_prompt: str = (
            "Tu reçois une liste de releases candidates pour un "
            "magazine. Ton job : choisir la MEILLEURE correspondance ou "
            "refuser TOUS les candidats s'ils sont manifestement hors-"
            "sujet.\n\n"
            "Critères de choix (par ordre décroissant) :\n"
            "1. Le titre du magazine et le numéro d'issue correspondent\n"
            "2. La date de publication colle avec le numéro attendu\n"
            "3. Pas de mention parasite (best-of, compilation, etc.) "
            "sauf demande explicite\n\n"
            "Réponds avec un objet JSON strict :\n"
            "{\"picked_index\": int|null, \"confidence\": float, "
            "\"reason\": str}\n\n"
            "`picked_index` = 0-based index du candidat choisi, ou "
            "`null` si tu refuses toute la liste. `confidence` entre 0 "
            "et 1. `reason` = phrase courte expliquant ton choix."
        )

        self._load_yaml()
        self._apply_env_overrides()

    def _load_yaml(self) -> None:
        """Load configuration from YAML file if it exists."""
        if not self.config_path.exists():
            return

        with open(self.config_path) as f:
            data = yaml.safe_load(f) or {}

        self.port = data.get("port", self.port)
        self.log_level = data.get("log_level", self.log_level)
        self.api_key = data.get("api_key", self.api_key)
        self.auth_enabled = data.get("auth_enabled", self.auth_enabled)
        self.db_path = Path(data.get("db_path", str(self.db_path)))
        self.naming_template = data.get("naming_template", self.naming_template)

        metadata = data.get("metadata", {})
        self.google_books_api_key = metadata.get(
            "google_books_api_key", self.google_books_api_key
        )
        self.internet_archive_enabled = metadata.get(
            "internet_archive_enabled", self.internet_archive_enabled
        )
        self.annas_archive_enabled = metadata.get(
            "annas_archive_enabled", self.annas_archive_enabled
        )
        self.annas_archive_mirror = metadata.get(
            "annas_archive_mirror", self.annas_archive_mirror
        )

        bypass = data.get("bypass", {})
        self.flaresolverr_url = bypass.get(
            "flaresolverr_url", self.flaresolverr_url
        )
        self.flaresolverr_timeout_ms = bypass.get(
            "flaresolverr_timeout_ms", self.flaresolverr_timeout_ms
        )

        indexers = data.get("indexers", {})
        bookys = indexers.get("bookys", {})
        self.bookys_enabled = bookys.get("enabled", self.bookys_enabled)
        self.bookys_url = bookys.get("url", self.bookys_url).rstrip("/")
        self.bookys_username = bookys.get("username", self.bookys_username)
        self.bookys_password = bookys.get("password", self.bookys_password)
        tm = indexers.get("telecharger_magazines", {})
        self.telecharger_magazines_enabled = tm.get(
            "enabled", self.telecharger_magazines_enabled
        )
        self.telecharger_magazines_url = tm.get(
            "url", self.telecharger_magazines_url
        ).rstrip("/")

        download_clients = data.get("download_clients", {})
        jd = download_clients.get("jdownloader", {})
        self.jdownloader_enabled = jd.get(
            "enabled", self.jdownloader_enabled
        )
        self.jdownloader_folderwatch = jd.get(
            "folderwatch", self.jdownloader_folderwatch
        )
        self.jdownloader_output_path = jd.get(
            "output_path", self.jdownloader_output_path
        )
        self.jdownloader_output_path_in_jd2 = jd.get(
            "output_path_in_jd2", self.jdownloader_output_path_in_jd2
        )
        self.jdownloader_api_url = (
            jd.get("api_url", self.jdownloader_api_url) or ""
        ).rstrip("/")

        self.import_mode = data.get("import_mode", self.import_mode)
        self.download_path = data.get("download_path", self.download_path)

        ai = data.get("ai", {})
        self.ai_provider = ai.get("provider", self.ai_provider)
        self.ai_base_url = ai.get("base_url", self.ai_base_url)
        self.ai_api_key_file = ai.get("api_key_file", self.ai_api_key_file)
        self.ai_ollama_url = ai.get("ollama_url", self.ai_ollama_url)
        self.ai_ollama_timeout_s = ai.get("ollama_timeout_s", self.ai_ollama_timeout_s)
        enr = ai.get("enrichment", {})
        self.ai_enrichment_enabled = enr.get("enabled", self.ai_enrichment_enabled)
        self.ai_enrichment_mode = enr.get("mode", self.ai_enrichment_mode)
        self.ai_enrichment_vision_pages = enr.get(
            "vision_pages", self.ai_enrichment_vision_pages
        )
        self.ai_enrichment_vision_crop = enr.get(
            "vision_crop", self.ai_enrichment_vision_crop
        )
        self.ai_python_ocr_enabled = enr.get(
            "python_ocr_enabled", self.ai_python_ocr_enabled
        )
        self.ai_python_ocr_engine = enr.get(
            "python_ocr_engine", self.ai_python_ocr_engine
        )
        self.ai_vision_skip_if_pyocr_ge = enr.get(
            "vision_skip_if_pyocr_ge", self.ai_vision_skip_if_pyocr_ge
        )
        self.ai_save_run_crops = enr.get(
            "save_run_crops", self.ai_save_run_crops
        )
        self.ai_text_model = enr.get("text_model", self.ai_text_model)
        self.ai_vision_model = enr.get("vision_model", self.ai_vision_model)
        self.ai_torrent_model = enr.get("torrent_model", self.ai_torrent_model)
        self.ai_arbiter_model = enr.get("arbiter_model", self.ai_arbiter_model)
        self.ai_text_prompt = enr.get("text_prompt", self.ai_text_prompt)
        self.ai_vision_prompt = enr.get("vision_prompt", self.ai_vision_prompt)
        # Migration : l'ancien prompt vision contenait une section
        # « Exemple générique de FORMAT » avec des placeholders
        # <TITRE>/<SOUS-TITRE>/<MAGAZINE> que minicpm-v ET granite
        # recopient littéralement dans leur sortie. Le prompt par
        # défaut a été purgé mais la config du user peut encore
        # contenir l'ancien. On détecte via des marqueurs UNIQUES
        # à l'ancien exemple (pas juste "<TITRE>" qui apparaît aussi
        # dans le nouveau prompt sous forme d'interdiction).
        old_markers = (
            "à NE PAS recopier",
            "Exemple générique de FORMAT",
            "à NE PAS recopier",
            "sous aucun prétexte",
        )
        if any(m in (self.ai_vision_prompt or "") for m in old_markers):
            self.ai_vision_prompt = _DEFAULT_VISION_PROMPT
        self.ai_arbiter_prompt = enr.get("arbiter_prompt", self.ai_arbiter_prompt)
        rnk = ai.get("ranker", {})
        self.ai_ranker_enabled = rnk.get("enabled", self.ai_ranker_enabled)
        self.ai_ranker_mode = rnk.get("mode", self.ai_ranker_mode)
        self.ai_ranker_batch_size = rnk.get("batch_size", self.ai_ranker_batch_size)
        self.ai_ranker_top_k = rnk.get("top_k", self.ai_ranker_top_k)
        self.ai_ranker_confidence_threshold = rnk.get(
            "confidence_threshold", self.ai_ranker_confidence_threshold
        )
        self.ai_ranker_prompt = rnk.get("prompt", self.ai_ranker_prompt)

        wsearch = data.get("wanted_search", {})
        self.wanted_search_enabled = wsearch.get(
            "enabled", self.wanted_search_enabled
        )
        self.wanted_search_rss_follows_auto_grab = wsearch.get(
            "rss_follows_auto_grab", self.wanted_search_rss_follows_auto_grab
        )
        self.wanted_search_auto_grab_enabled = wsearch.get(
            "auto_grab_enabled", self.wanted_search_auto_grab_enabled
        )
        self.wanted_search_auto_grab_threshold = wsearch.get(
            "auto_grab_threshold", self.wanted_search_auto_grab_threshold
        )
        self.wanted_search_min_title_match = wsearch.get(
            "min_title_match", self.wanted_search_min_title_match
        )
        self.wanted_search_edition_language = wsearch.get(
            "edition_language", self.wanted_search_edition_language
        )
        self.wanted_search_prefer_usenet = wsearch.get(
            "prefer_usenet", self.wanted_search_prefer_usenet
        )
        self.wanted_search_min_python_score = wsearch.get(
            "min_python_score", self.wanted_search_min_python_score
        )
        self.wanted_search_interval_minutes = wsearch.get(
            "interval_minutes", self.wanted_search_interval_minutes
        )
        self.wanted_search_cooldown_hours = wsearch.get(
            "cooldown_hours", self.wanted_search_cooldown_hours
        )
        self.wanted_search_max_per_cycle = wsearch.get(
            "max_per_cycle", self.wanted_search_max_per_cycle
        )
        _tpl = wsearch.get("query_templates")
        if isinstance(_tpl, list) and _tpl:
            # Filtre : garde uniquement les strings non-vides.
            self.wanted_search_query_templates = [
                str(t).strip() for t in _tpl if str(t).strip()
            ]

        scheduler = data.get("scheduler", {})
        self.rss_sync_interval = scheduler.get(
            "rss_sync_interval", self.rss_sync_interval
        )
        self.download_check_interval = scheduler.get(
            "download_check_interval", self.download_check_interval
        )
        self.history_purge_interval = scheduler.get(
            "history_purge_interval", self.history_purge_interval
        )
        self.forecast_refresh_interval = scheduler.get(
            "forecast_refresh_interval", self.forecast_refresh_interval
        )
        self.history_retention_days = scheduler.get(
            "history_retention_days", self.history_retention_days
        )

    def _apply_env_overrides(self) -> None:
        """Override config with PRESSARR__* environment variables."""
        prefix = "PRESSARR__"
        for key, value in os.environ.items():
            if not key.startswith(prefix):
                continue
            config_key = key[len(prefix):].lower()
            if config_key == "port":
                self.port = int(value)
            elif config_key == "log_level":
                self.log_level = value
            elif config_key == "api_key":
                self.api_key = value
            elif config_key == "auth_enabled":
                self.auth_enabled = value.lower() in ("true", "1", "yes")
            elif config_key == "db_path":
                self.db_path = Path(value)
            elif config_key == "config_path":
                pass  # Already handled in __init__
            elif config_key == "naming_template":
                self.naming_template = value
            elif config_key in ("ai_provider", "ai_base_url", "ai_api_key_file"):
                setattr(self, config_key, value)

    def generate_api_key(self) -> str:
        """Generate a new API key and persist it to config."""
        self.api_key = secrets.token_hex(16)
        self.save()
        return self.api_key

    # ---- Effective model helpers ---------------------------------
    # Chaque étape IA a un modèle configurable — quand l'utilisateur
    # n'a pas défini de valeur spécifique, on cascade sur ai_text_model
    # (historique) pour la torrent-analysis et l'arbiter. La vision
    # reste toujours ai_vision_model.

    @property
    def effective_torrent_model(self) -> str:
        return self.ai_torrent_model or self.ai_text_model

    @property
    def effective_arbiter_model(self) -> str:
        return self.ai_arbiter_model or self.ai_text_model

    def save(self) -> None:
        """Save current configuration to YAML file."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "port": self.port,
            "log_level": self.log_level,
            "api_key": self.api_key,
            "auth_enabled": self.auth_enabled,
            "db_path": str(self.db_path),
            "naming_template": self.naming_template,
            "import_mode": self.import_mode,
            "download_path": self.download_path,
            "metadata": {
                "google_books_api_key": self.google_books_api_key,
                "internet_archive_enabled": self.internet_archive_enabled,
                "annas_archive_enabled": self.annas_archive_enabled,
                "annas_archive_mirror": self.annas_archive_mirror,
            },
            "bypass": {
                "flaresolverr_url": self.flaresolverr_url,
                "flaresolverr_timeout_ms": self.flaresolverr_timeout_ms,
            },
            "indexers": {
                "bookys": {
                    "enabled": self.bookys_enabled,
                    "url": self.bookys_url,
                    "username": self.bookys_username,
                    "password": self.bookys_password,
                },
                "telecharger_magazines": {
                    "enabled": self.telecharger_magazines_enabled,
                    "url": self.telecharger_magazines_url,
                },
            },
            "download_clients": {
                "jdownloader": {
                    "enabled": self.jdownloader_enabled,
                    "folderwatch": self.jdownloader_folderwatch,
                    "output_path": self.jdownloader_output_path,
                    "output_path_in_jd2": self.jdownloader_output_path_in_jd2,
                    "api_url": self.jdownloader_api_url,
                },
            },
            "scheduler": {
                "rss_sync_interval": self.rss_sync_interval,
                "download_check_interval": self.download_check_interval,
                "history_purge_interval": self.history_purge_interval,
                "forecast_refresh_interval": self.forecast_refresh_interval,
                "history_retention_days": self.history_retention_days,
            },
            "ai": {
                "provider": self.ai_provider,
                "base_url": self.ai_base_url,
                "api_key_file": self.ai_api_key_file,
                "ollama_url": self.ai_ollama_url,
                "ollama_timeout_s": self.ai_ollama_timeout_s,
                "enrichment": {
                    "enabled": self.ai_enrichment_enabled,
                    "mode": self.ai_enrichment_mode,
                    "vision_pages": self.ai_enrichment_vision_pages,
                    "vision_crop": self.ai_enrichment_vision_crop,
                    "python_ocr_enabled": self.ai_python_ocr_enabled,
                    "python_ocr_engine": self.ai_python_ocr_engine,
                    "vision_skip_if_pyocr_ge": self.ai_vision_skip_if_pyocr_ge,
                    "save_run_crops": self.ai_save_run_crops,
                    "text_model": self.ai_text_model,
                    "vision_model": self.ai_vision_model,
                    "torrent_model": self.ai_torrent_model,
                    "arbiter_model": self.ai_arbiter_model,
                    "text_prompt": self.ai_text_prompt,
                    "vision_prompt": self.ai_vision_prompt,
                    "arbiter_prompt": self.ai_arbiter_prompt,
                },
                "ranker": {
                    "enabled": self.ai_ranker_enabled,
                    "mode": self.ai_ranker_mode,
                    "batch_size": self.ai_ranker_batch_size,
                    "top_k": self.ai_ranker_top_k,
                    "confidence_threshold": self.ai_ranker_confidence_threshold,
                    "prompt": self.ai_ranker_prompt,
                },
            },
            "wanted_search": {
                "enabled": self.wanted_search_enabled,
                "auto_grab_enabled": self.wanted_search_auto_grab_enabled,
                "rss_follows_auto_grab": self.wanted_search_rss_follows_auto_grab,
                "auto_grab_threshold": self.wanted_search_auto_grab_threshold,
                "min_title_match": self.wanted_search_min_title_match,
                "min_python_score": self.wanted_search_min_python_score,
                "edition_language": self.wanted_search_edition_language,
                "prefer_usenet": self.wanted_search_prefer_usenet,
                "interval_minutes": self.wanted_search_interval_minutes,
                "cooldown_hours": self.wanted_search_cooldown_hours,
                "max_per_cycle": self.wanted_search_max_per_cycle,
                "query_templates": self.wanted_search_query_templates,
            },
        }
        with open(self.config_path, "w") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)
