"""FastAPI application factory with lifespan and middleware."""

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Config
from app.database import close_database, init_database
from app.dependencies import get_config, set_config

logger = logging.getLogger(__name__)

# Auth-exempt paths
AUTH_EXEMPT_PATHS = {
    "/api/v1/system/status",
    "/api/v1/system/logs",
    "/api/docs",
    "/api/redoc",
    "/openapi.json",
}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """Optional API key authentication via X-Api-Key header."""

    async def dispatch(self, request: Request, call_next) -> Response:
        config = get_config()

        # Skip auth if disabled
        if not config.auth_enabled or not config.api_key:
            return await call_next(request)

        # Skip exempt paths
        path = request.url.path
        if path in AUTH_EXEMPT_PATHS or path.startswith("/api/docs"):
            return await call_next(request)

        # Skip non-API paths (frontend static files)
        if not path.startswith("/api/"):
            return await call_next(request)

        # Check API key. Le header est le canal principal, mais les
        # requêtes servies directement par une balise `<img>` ou `<a>`
        # (cover preview, download) ne peuvent pas porter de header
        # custom — on accepte `?apikey=` en query en fallback.
        api_key = (
            request.headers.get("X-Api-Key")
            or request.query_params.get("apikey")
        )
        if api_key != config.api_key:
            return Response(
                content='{"detail":"Unauthorized"}',
                status_code=401,
                media_type="application/json",
            )

        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: startup and shutdown."""
    # Load config
    config = Config()
    set_config(config)

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Add in-memory ring-buffer handler for remote log viewing
    from app.log_buffer import log_buffer_handler

    logging.getLogger().addHandler(log_buffer_handler)

    # Auto-create /config directory
    config.config_path.parent.mkdir(parents=True, exist_ok=True)
    config.db_path.parent.mkdir(parents=True, exist_ok=True)

    # Create default pressarr.yml if not exists
    if not config.config_path.exists():
        config.save()
        logger.info("Default configuration created at %s", config.config_path)

    # Initialize database
    await init_database(str(config.db_path))

    # Auto-create tables (Alembic used for dev migrations)
    import app.models  # noqa: F401 — register all models
    from app.database import Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Add new columns to existing tables (SQLite ALTER TABLE)
        await conn.run_sync(_migrate_add_columns)
    logger.info("Database tables ensured")

    # Dedicated activity DB (isolated from the main app DB) — évite
    # que les writes activity soient bloqués par le monitor scheduler
    # ou le pack dispatch qui tiennent la DB principale en lock.
    from app.services.activity_service import init_activity_db
    await init_activity_db(str(config.db_path))

    # Auto-generate API key on first start
    if not config.api_key:
        key = config.generate_api_key()
        logger.info("API key generated: %s...%s", key[:4], key[-4:])

    # Create default quality profile if none exists
    await _create_default_quality_profile()

    # Create default root folder /magazines if the directory exists
    await _create_default_root_folder()

    # Load persistent grab registry
    from app.services.download_service import _load_registry
    _load_registry()

    # Cleanup boot orphelins : toute activité restée "running" en DB
    # au moment du boot n'a AUCUNE chance de continuer telle quelle
    # (le process qui l'exécutait est mort). MAIS : les pack_dispatch
    # peuvent durer 15-30 min sur 32 fichiers, et le monitor peut les
    # relancer si on retire leur download_id de _processed_downloads.
    #
    # Stratégie :
    #   1. Kill uniquement les activités avec > STALE_S (15 min) de
    #      running — un dispatch récent (< 15 min) qui vient d'être
    #      interrompu par un reload peut potentiellement reprendre.
    #   2. Pour chaque pack_dispatch fraîchement killé : retire son
    #      download_id de _processed_downloads pour que le monitor
    #      re-fire le dispatch au prochain tick.
    try:
        from app.services import activity_service
        interrupted = await activity_service.mark_interrupted_at_boot()
        if interrupted:
            logger.info(
                "Startup: marked %d interrupted activities + reset pack "
                "downloads so monitor re-fires the dispatch",
                interrupted,
            )
    except Exception:  # noqa: BLE001
        logger.warning("Startup activity cleanup failed (non-fatal)", exc_info=True)

    # Start scheduler
    from app.scheduler import start_scheduler
    start_scheduler()

    logger.info("Pressarr started on port %d", config.port)

    yield

    # Shutdown
    from app.scheduler import stop_scheduler
    stop_scheduler()
    await close_database()
    logger.info("Pressarr stopped")


def _migrate_add_columns(connection) -> None:
    """Add new columns to existing tables (safe for SQLite).

    Mise à jour de la liste dès qu'un modèle SQLAlchemy ajoute une colonne
    (ou bien on lit la migration Alembic pertinente et on la re-formule ici).
    Les installs anciennes qui n'ont jamais fait tourner Alembic dépendent
    entièrement de cette fonction pour être healed — sinon les SELECT
    lèvent `no such column: magazine.<col>` et l'UI Library retourne
    500 sur GET /api/v1/magazine (symptôme user : 0 magazines dans l'UI
    mais /system/status.magazineCount > 0).
    """
    import sqlalchemy as sa
    migrations = [
        ("download_client", "remote_path", "VARCHAR(500)"),
        ("download_client", "local_path", "VARCHAR(500)"),
        ("history", "data", "TEXT"),
        ("history", "pack_id", "INTEGER REFERENCES pack(id) ON DELETE SET NULL"),
        ("indexer_config", "indexer_overrides", "TEXT NOT NULL DEFAULT '{}'"),
        ("issue_file", "magazine_id", "INTEGER REFERENCES magazine(id) ON DELETE CASCADE"),
        # d4e5f6a7b8c9_add_magazine_enrichment_fields.py
        ("magazine", "language", "VARCHAR(2)"),
        ("magazine", "wikidata_qid", "VARCHAR(32)"),
        ("magazine", "zdb_id", "VARCHAR(32)"),
        ("magazine", "wikipedia_url", "VARCHAR(500)"),
        ("magazine", "categories", "VARCHAR(500)"),
        ("magazine", "first_issued", "VARCHAR(10)"),
        ("magazine", "ceased_at", "VARCHAR(10)"),
        ("magazine", "enrichment_status", "VARCHAR(16) NOT NULL DEFAULT 'pending'"),
        # f6a7b8c9d0e1_add_magazine_request_type.py
        ("magazine", "request_type", "VARCHAR(16) NOT NULL DEFAULT 'subscription'"),
        ("magazine", "target_issue_label", "VARCHAR(255)"),
        ("magazine", "target_issue_date", "VARCHAR(10)"),
        # AI custom crop rectangle (drawn visually by user in Refresh IA modal).
        ("magazine", "ai_crop_rect", "VARCHAR(200)"),
        # Publication weekday (0=Mon..6=Sun) for weekly / biweekly frequencies.
        ("magazine", "release_weekday", "INTEGER"),
        # Per-issue ISSN — souvent identique au magazine parent, parfois
        # distinct pour les hors-série / éditions internationales.
        ("issue", "issn", "VARCHAR(9)"),
        # Magazine placeholder (auto-créé par un pack, en attente user).
        ("magazine", "is_placeholder", "BOOLEAN NOT NULL DEFAULT 0"),
        # Pack dispatch confidence badge (confirmed | doubt | rejected).
        ("pack_dispatch_file", "confidence", "VARCHAR(16)"),
        # Extension metadata issue : sous-titre + prix affiché couverture.
        # Prix en STRING (formats libres : "3.50€", "US $ 5.99", "Gratuit").
        ("issue", "subtitle", "VARCHAR(500)"),
        ("issue", "price", "VARCHAR(32)"),
        # Provenance de l'import — sert au reanalyze IA + affichage UI
        # + diagnostic. Default 'torrent' (mode historique).
        ("issue_file", "source_type", "VARCHAR(16) NOT NULL DEFAULT 'torrent'"),
        ("issue_file", "source_pack_id", "INTEGER REFERENCES pack(id) ON DELETE SET NULL"),
        ("issue_file", "source_release_title", "VARCHAR(500)"),
        # Pack — nouveaux toggles pipeline dispatch.
        ("pack", "deep_ai_analysis", "BOOLEAN NOT NULL DEFAULT 1"),
        ("pack", "auto_create_missing_magazines", "BOOLEAN NOT NULL DEFAULT 0"),
        ("pack", "preview_before_import", "BOOLEAN NOT NULL DEFAULT 0"),
        ("pack", "default_new_magazine_frequency", "VARCHAR(20) NOT NULL DEFAULT 'weekly'"),
        # Wanted search cooldown : timestamp du dernier run pipeline pour
        # éviter que le scheduler ré-scanne les mêmes issues à chaque
        # cycle. NULL = jamais scanné → prioritaire dans le prochain run.
        ("issue", "last_searched_at", "DATETIME"),
        # Toggle per-magazine : quand False, le pipeline wanted_search
        # skip toutes les issues de ce magazine (utile pour geler un
        # mag qui pollue les résultats ou dont on ne veut plus rien).
        # Default ON = comportement historique.
        ("magazine", "wanted_search_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
        # Tolérance jours pour magazines à issue combinée weekend
        # (ex: Le Monde "15,16 et 17 août" = 1 issue, tolerance=2).
        ("magazine", "date_tolerance_days", "INTEGER NOT NULL DEFAULT 0"),
        # Weekdays regroupés en 1 issue weekend (CSV "5,6,0" = sam+dim+lun).
        ("magazine", "weekend_days", "VARCHAR(20)"),
        # Tri des candidats vers ranker IA par publish_date desc (default ON).
        ("magazine", "sort_by_recent_date", "BOOLEAN NOT NULL DEFAULT 1"),
        # Override per-mag du plancher fuzzy titre (NULL = suit global).
        ("magazine", "min_title_match_override", "REAL"),
        # Override per-mag du seuil composite auto-grab (NULL = global).
        ("magazine", "auto_grab_threshold_override", "REAL"),
        # JSON : groupes d'issues combinées (remplace weekend_days).
        ("magazine", "issue_groups", "TEXT"),
        # JSON : hébergeurs déjà envoyés à JDownloader pour ce grab.
        ("magazine_release", "tried_hosters", "TEXT"),
    ]
    for table, column, col_type in migrations:
        try:
            connection.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
            logger.info("Migration: added %s.%s", table, column)
        except Exception:
            pass  # Column already exists

    # Magazines saved under a name the calendar does not know ("Hebd.")
    from app.frequency import normalize_frequency

    rows = connection.execute(sa.text("SELECT DISTINCT frequency FROM magazine")).fetchall()
    for (raw,) in rows:
        name = normalize_frequency(raw)
        if name != raw:
            connection.execute(
                sa.text("UPDATE magazine SET frequency = :name WHERE frequency = :raw"),
                {"name": name, "raw": raw},
            )
            logger.info("Migration: frequency %r is now %r", raw, name)

    # Backfill issue_file.magazine_id from the linked issue
    try:
        connection.execute(sa.text(
            "UPDATE issue_file SET magazine_id = ("
            "  SELECT issue.magazine_id FROM issue WHERE issue.id = issue_file.issue_id"
            ") WHERE magazine_id IS NULL AND issue_id IS NOT NULL"
        ))
    except Exception:
        pass

    # Le status "analyzed" disparaît de l'API — les rows historiques
    # remontent en "pending_user" pour rester actionnables via l'UI.
    try:
        connection.execute(sa.text(
            "UPDATE pack_dispatch_file SET status='pending_user' WHERE status='analyzed'"
        ))
    except Exception:
        pass


async def _create_default_quality_profile() -> None:
    """Create the default quality profile if none exists."""
    from sqlalchemy import select

    from app.database import async_session_factory

    if async_session_factory is None:
        return

    async with async_session_factory() as session:
        from app.models.quality_profile import QualityProfile, QualityProfileItem

        result = await session.execute(select(QualityProfile))
        if result.scalars().first() is not None:
            return

        profile = QualityProfile(
            name="Default",
            cutoff="pdf_hq",
            is_default=True,
        )
        session.add(profile)
        await session.flush()

        qualities = [
            ("unknown", True, 0),
            ("scan", True, 1),
            ("pdf_lq", True, 2),
            ("pdf_hq", True, 3),
            ("retail", True, 4),
            ("truepdf", True, 5),
        ]
        for quality, allowed, order in qualities:
            item = QualityProfileItem(
                quality_profile_id=profile.id,
                quality=quality,
                allowed=allowed,
                sort_order=order,
            )
            session.add(item)

        await session.commit()
        logger.info("Default quality profile created")


async def _create_default_root_folder() -> None:
    """Create a default root folder /magazines if the directory exists on the filesystem."""
    magazines_path = Path("/magazines")
    if not magazines_path.is_dir():
        return

    from sqlalchemy import select

    from app.database import async_session_factory

    if async_session_factory is None:
        return

    async with async_session_factory() as session:
        from app.models.root_folder import RootFolder

        result = await session.execute(select(RootFolder))
        if result.scalars().first() is not None:
            return

        folder = RootFolder(
            path=str(magazines_path),
            is_default=True,
        )
        session.add(folder)
        await session.commit()
        logger.info("Default root folder created: %s", magazines_path)


tags_metadata = [
    {"name": "Magazines", "description": "Magazine collection management"},
    {"name": "Issues", "description": "Issue and file management"},
    {"name": "Search", "description": "Search indexers and grab releases"},
    {"name": "Calendar", "description": "Calendar with forecast predictions"},
    {"name": "Queue", "description": "Download queue management"},
    {"name": "History", "description": "Event history"},
    {"name": "Blocklist", "description": "Blocked releases"},
    {"name": "Quality Profiles", "description": "Quality profile management"},
    {"name": "Notifications", "description": "Notification channel management"},
    {"name": "Download Clients", "description": "Download client configuration"},
    {"name": "Indexers", "description": "Indexer configuration"},
    {"name": "Root Folders", "description": "Library root folder management"},
    {"name": "Settings", "description": "Application settings"},
    {"name": "System", "description": "System status and health"},
    {"name": "Commands", "description": "Command execution"},
    {"name": "WebSocket", "description": "Real-time updates"},
]


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    from app.version import __version__
    app = FastAPI(
        title="Pressarr API",
        version=__version__,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/openapi.json",
        openapi_tags=tags_metadata,
        lifespan=lifespan,
    )

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # API key auth middleware
    app.add_middleware(ApiKeyMiddleware)

    # Register API routes
    from app.api.v1.blocklist import router as blocklist_router
    from app.api.v1.calendar import router as calendar_router
    from app.api.v1.command import router as command_router
    from app.api.v1.download_client import router as download_client_router
    from app.api.v1.history import router as history_router
    from app.api.v1.indexer import router as indexer_router
    from app.api.v1.issue import router as issue_router
    from app.api.v1.jdownloader import router as jdownloader_router
    from app.api.v1.magazine import router as magazine_router
    from app.api.v1.notification import router as notification_router
    from app.api.v1.pack import router as pack_router
    from app.api.v1.quality_profile import router as quality_router
    from app.api.v1.ai import router as ai_router
    from app.api.v1.queue import router as queue_router
    from app.api.v1.activity import router as activity_router
    from app.api.v1.root_folder import router as root_folder_router
    from app.api.v1.search import router as search_router
    from app.api.v1.file import router as file_router
    from app.api.v1.filesystem import router as filesystem_router
    from app.api.v1.settings import router as settings_router
    from app.api.v1.system import router as system_router
    from app.api.v1.websocket import router as ws_router

    app.include_router(command_router)
    app.include_router(quality_router)
    app.include_router(system_router)
    app.include_router(root_folder_router)
    app.include_router(indexer_router)
    app.include_router(download_client_router)
    app.include_router(notification_router)
    app.include_router(history_router)
    app.include_router(blocklist_router)
    app.include_router(ws_router)
    app.include_router(magazine_router)
    app.include_router(jdownloader_router)
    app.include_router(pack_router)
    app.include_router(issue_router)
    app.include_router(search_router)
    app.include_router(calendar_router)
    app.include_router(queue_router)
    app.include_router(activity_router)
    app.include_router(settings_router)
    app.include_router(filesystem_router)
    app.include_router(file_router)
    app.include_router(ai_router)

    # Serve frontend static files (after all API routes)
    static_dir = os.path.join(os.path.dirname(__file__), "static")
    if os.path.isdir(static_dir):
        app.mount("/static-assets", StaticFiles(directory=static_dir), name="static-assets")

        # SPA catch-all: serve index.html for any non-API route
        from fastapi.responses import FileResponse

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            # Serve actual static files (js, css, images, etc.)
            root = os.path.realpath(static_dir)
            file_path = os.path.realpath(os.path.join(root, full_path))
            inside = file_path.startswith(root + os.sep)
            if full_path and inside and os.path.isfile(file_path):
                return FileResponse(file_path)
            # Everything else gets index.html (SPA routing)
            return FileResponse(os.path.join(static_dir, "index.html"))

    return app


app = create_app()
