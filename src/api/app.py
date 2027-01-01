"""
FastAPI Application Entry Point

Main application setup for the Newsletter Aggregator API.
Includes all routers, middleware, and configuration.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRouter

from src.api.agent_routes import router as agent_router
from src.api.audio_digest_routes import router as audio_digest_router
from src.api.auth_routes import router as auth_router
from src.api.browser_session_routes import router as browser_session_router
from src.api.chat_routes import router as chat_router
from src.api.connection_status_routes import router as connection_status_router
from src.api.content_routes import router as content_router
from src.api.digest_routes import router as digest_router
from src.api.evaluation_routes import router as evaluation_router
from src.api.files_routes import router as files_router
from src.api.health_routes import router as health_router
from src.api.image_generation_routes import router as image_generation_router
from src.api.ingestion_routes import router as ingestion_router
from src.api.job_routes import router as job_router
from src.api.kb_routes import router as kb_router
from src.api.middleware.audit import AuditMiddleware
from src.api.middleware.auth import AuthMiddleware
from src.api.middleware.error_handler import register_error_handlers
from src.api.middleware.nul_byte_guard import NulByteGuardMiddleware
from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.middleware.telemetry import TraceIdMiddleware
from src.api.middleware.web_app import WebAppMiddleware
from src.api.model_registry_routes import router as model_registry_router
from src.api.model_settings_routes import router as model_settings_router
from src.api.notification_preferences_routes import router as notification_preferences_router
from src.api.notification_routes import router as notification_router
from src.api.operation_routes import router as operation_router
from src.api.otel_proxy_routes import router as otel_proxy_router
from src.api.podcast_routes import router as podcast_router
from src.api.pricing_routes import router as pricing_router
from src.api.reference_routes import router as reference_router
from src.api.routes.article_type_routes import router as article_type_router
from src.api.routes.audit_routes import router as audit_router
from src.api.routes.graph_routes import router as graph_router
from src.api.routes.kb_routes import router as kb_lint_router
from src.api.routes.kb_search_routes import router as kb_search_router
from src.api.routes.link_question_routes import router as link_question_router
from src.api.routes.publication_routes import router as publication_router
from src.api.routes.reference_routes import router as references_router
from src.api.routes.theme_label_routes import router as theme_label_router
from src.api.routes.theme_list_routes import router as theme_list_router
from src.api.routes.theme_map_routes import router as theme_map_router
from src.api.routes.theme_match_routes import router as theme_match_router
from src.api.save_routes import router as save_router
from src.api.script_routes import router as script_router
from src.api.search_routes import router as search_router
from src.api.settings_override_routes import router as settings_override_router
from src.api.settings_routes import router as settings_router
from src.api.share_routes import router as share_router
from src.api.shared_routes import router as shared_router
from src.api.source_routes import router as source_router
from src.api.source_write_routes import router as source_write_router
from src.api.status_routes import router as status_router
from src.api.summary_routes import router as summary_router
from src.api.theme_routes import router as theme_router
from src.api.upload_routes import router as upload_router
from src.api.voice_cleanup_routes import router as voice_cleanup_router
from src.api.voice_settings_routes import router as voice_settings_router
from src.api.voice_stream_routes import router as voice_stream_router
from src.api.workflow_routes import router as workflow_router
from src.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan management."""
    import asyncio

    from src.utils.logging import get_logger, setup_logging

    # Must run before any application logger is used. Uvicorn does not
    # configure the root logger; without this call, log_level, JSON
    # formatting, noise suppression, and trace_id emission are all inert.
    setup_logging()
    logger = get_logger(__name__)

    # Startup: Initialize ConfigRegistry with all settings domains
    from src.config.config_registry import register_all_domains

    try:
        register_all_domains()
        logger.info("ConfigRegistry initialized with all settings domains")
    except Exception:
        logger.warning(
            "ConfigRegistry initialization failed, services will use fallback YAML loading",
            exc_info=True,
        )

    # Startup: Initialize telemetry before instrumented clients and heartbeat health.
    from src.queue.worker import create_telemetry_lifecycle, run_telemetry_heartbeat

    telemetry_lifecycle = create_telemetry_lifecycle(
        service_name="aca-api", lifecycle_kind="long_running"
    )
    telemetry_lifecycle.initialize(app=app)
    telemetry_health_task = asyncio.create_task(run_telemetry_heartbeat(telemetry_lifecycle))

    # Check embedding configuration matches database state (non-blocking)
    if settings.enable_search_indexing:
        try:
            from src.services.embedding_check import check_embedding_config_mismatch
            from src.storage.database import get_db_session

            db = get_db_session()
            try:
                check_embedding_config_mismatch(db)
            finally:
                db.close()
        except Exception:
            logger.debug("Embedding config check skipped", exc_info=True)

    # Auto-cleanup old notification events (>90 days)
    try:
        from src.services.notification_cleanup import auto_cleanup_notifications

        # Off the event loop: the cleanup is a synchronous operational entrypoint,
        # and its durable-evidence bridge must not block the loop it would need.
        await asyncio.to_thread(auto_cleanup_notifications)
    except Exception:
        logger.debug("Notification cleanup skipped", exc_info=True)

    # Start embedded queue worker if enabled
    worker_task: asyncio.Task | None = None
    if settings.worker_enabled:
        from src.queue.setup import ensure_queue_schema_compatible
        from src.queue.worker import register_all_handlers, run_worker

        await ensure_queue_schema_compatible()
        concurrency = min(max(settings.worker_concurrency, 1), 20)
        register_all_handlers()
        worker_task = asyncio.create_task(run_worker(concurrency=concurrency))

    try:
        yield
    finally:
        # Shutdown always runs, even if the app raises during its run phase,
        # so the worker, telemetry, and queue connection are released cleanly.
        # Shutdown: Stop embedded worker
        if worker_task is not None:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
            logger.info("Embedded worker stopped")

        # Shutdown: stop heartbeat then perform one bounded flush/final health write.
        telemetry_health_task.cancel()
        await asyncio.gather(telemetry_health_task, return_exceptions=True)
        from src.queue.worker import shutdown_process_telemetry

        await shutdown_process_telemetry(telemetry_lifecycle)

        # Close queue connection if it was opened
        try:
            from src.queue.setup import close_queue

            await close_queue()
        except ImportError:
            pass  # Queue module not available


app = FastAPI(
    title="Newsletter Aggregator API",
    description="API for the AI Newsletter Aggregator - ingestion, summarization, and digest generation",
    version="0.1.0",
    lifespan=lifespan,
)

# Auth middleware — enforces session cookie or X-Admin-Key on all non-exempt endpoints
app.add_middleware(AuthMiddleware)

# Audit middleware — logs every /api/v1/* request (incl. auth failures) to audit_log.
# MUST be registered AFTER AuthMiddleware so it wraps Auth (outer layer runs first
# in Starlette's LIFO middleware stack). This places audit OUTSIDE auth so 401/403
# responses are still captured — per spec audit-log §D3a.
app.add_middleware(AuditMiddleware)

# Web app — serves the built frontend when WEB_APP_DIR is set. Outside auth, so the
# login page loads; inside the security headers, so pages carry them.
if settings.web_app_dir:
    app.add_middleware(WebAppMiddleware, directory=settings.web_app_dir)

# Security headers — adds X-Content-Type-Options, X-Frame-Options, CSP, etc.
app.add_middleware(SecurityHeadersMiddleware, environment=settings.environment)

# NUL-byte guard — rejects \x00 in the path/query with 422 before routing.
# MUST be registered AFTER AuditMiddleware so it wraps audit (Starlette LIFO):
# a request that Postgres can never store is rejected before the audit writer
# tries to cast it into an inet/text column. Registered BEFORE CORSMiddleware
# so CORS still wraps it and the 422 carries CORS headers.
app.add_middleware(NulByteGuardMiddleware)

# CORS configuration - configurable via ALLOWED_ORIGINS env var
# Use "*" for iOS Shortcuts and other mobile clients
# Must be added AFTER AuthMiddleware so CORS wraps Auth (Starlette LIFO order).
# This ensures 401/403 responses from AuthMiddleware still get CORS headers.
allowed_origins = settings.get_allowed_origins_list()
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Telemetry middleware — adds X-Trace-Id header to responses
app.add_middleware(TraceIdMiddleware)

# Structured error handling — includes trace_id in error responses
register_error_handlers(app)

# Include routers
app.include_router(auth_router)  # Auth endpoints (login, logout, session)
app.include_router(operation_router)
app.include_router(ingestion_router)
app.include_router(workflow_router)


def _without_legacy_mutations(router: APIRouter, retired: set[tuple[str, str]]) -> APIRouter:
    """Compose resource reads/reviews without retired workflow mutations."""
    filtered = APIRouter()
    filtered.routes.extend(
        route
        for route in router.routes
        if not any((route.path, method) in retired for method in getattr(route, "methods", set()))
    )
    return filtered


app.include_router(
    _without_legacy_mutations(audio_digest_router, {("/api/v1/digests/{digest_id}/audio", "POST")})
)
app.include_router(
    _without_legacy_mutations(
        content_router,
        {
            ("/api/v1/contents/ingest", "POST"),
            ("/api/v1/contents/ingest/status/{task_id}", "GET"),
            ("/api/v1/contents/summarize", "POST"),
            ("/api/v1/contents/summarize/status/{task_id}", "GET"),
        },
    )
)
app.include_router(
    _without_legacy_mutations(
        summary_router,
        {
            ("/api/v1/summaries/{summary_id}/regenerate", "POST"),
            ("/api/v1/summaries/{summary_id}/regenerate-with-feedback", "POST"),
            ("/api/v1/summaries/{summary_id}/commit-preview", "POST"),
        },
    )
)
app.include_router(
    _without_legacy_mutations(
        script_router,
        {
            ("/api/v1/scripts/generate", "POST"),
            ("/api/v1/scripts/{script_id}/regenerate", "POST"),
        },
    )
)
app.include_router(
    _without_legacy_mutations(
        digest_router,
        {
            ("/api/v1/digests/generate", "POST"),
            ("/api/v1/digests/{digest_id}/regenerate", "POST"),
        },
    )
)
app.include_router(
    _without_legacy_mutations(podcast_router, {("/api/v1/podcasts/generate", "POST")})
)
app.include_router(_without_legacy_mutations(theme_router, {("/api/v1/themes/analyze", "POST")}))
app.include_router(chat_router)
app.include_router(settings_router)
app.include_router(settings_override_router)
app.include_router(model_settings_router)
app.include_router(model_registry_router)  # Model catalog + pricing extraction
app.include_router(pricing_router)  # Infrastructure cost predictions (Neon, Resend, LLM)
app.include_router(voice_settings_router)
app.include_router(voice_cleanup_router)
app.include_router(voice_stream_router)  # WebSocket voice streaming (cloud STT)
app.include_router(connection_status_router)  # Redirects to /api/v1/status/connections
app.include_router(status_router)  # System status endpoints
app.include_router(_without_legacy_mutations(upload_router, {("/api/v1/documents/upload", "POST")}))
app.include_router(files_router)
app.include_router(
    _without_legacy_mutations(
        save_router,
        {
            ("/api/v1/content/save-url", "POST"),
            ("/api/v1/content/save-page", "POST"),
        },
    )
)
app.include_router(source_router)
app.include_router(source_write_router)  # Source override write endpoints (add/delete/enable)
app.include_router(browser_session_router)  # PUT /api/v1/browser-sessions/{substack,x}
app.include_router(health_router)  # Health and readiness probes
app.include_router(
    _without_legacy_mutations(job_router, {("/api/v1/jobs/{job_id}/retry", "POST")})
)  # Legacy queue reads retained during coordinated cutover
app.include_router(search_router)  # Hybrid document search
app.include_router(image_generation_router)  # AI image generation
app.include_router(share_router)  # Share management (enable/disable/status)
app.include_router(shared_router)  # Public shared content (no auth)
app.include_router(notification_router)  # Notification events and SSE stream
app.include_router(notification_preferences_router)  # Notification preferences
app.include_router(reference_router)  # Content reference tracking
app.include_router(otel_proxy_router)  # Frontend OTLP trace proxy
app.include_router(agent_router)  # Agentic analysis (tasks, insights, approvals)
app.include_router(evaluation_router)  # LLM router evaluation and calibration
app.include_router(kb_router)  # Knowledge base compilation, topics, notes, Q&A
app.include_router(theme_list_router)  # Managed theme list: areas, groups, themes
app.include_router(article_type_router)  # Single article or collection of items
app.include_router(publication_router)  # Which publications are left out
app.include_router(link_question_router)  # Pairs for comparing models that find links
app.include_router(theme_label_router)  # Questions for comparing theme matching models
app.include_router(theme_match_router)  # Which themes articles have
app.include_router(theme_map_router)  # When and where the themes are written about
app.include_router(audit_router)  # Audit log query endpoint (/api/v1/audit)
app.include_router(kb_search_router)  # GET /api/v1/kb/search (cloud-db-source-of-truth)
app.include_router(kb_lint_router)  # GET/POST /api/v1/kb/lint* (cloud-db-source-of-truth)
app.include_router(graph_router)  # POST /api/v1/graph/{query,extract-entities}
app.include_router(references_router)  # POST /api/v1/references/{extract,resolve}


@app.get("/api/v1/system/config", tags=["system"])
async def get_system_config():
    """Get system configuration for frontend."""
    return {
        "version": "0.1.0",
        "features": {
            "sse_enabled": True,
            "chat_enabled": True,
            "themes_enabled": True,
        },
    }
