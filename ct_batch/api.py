"""Tiny FastAPI control plane for ct_batch.

Endpoints
  GET  /health                            — liveness + scheduler status
  POST /feeds/{id}/run                    — submit an ad-hoc run (triggered_by='manual')
  POST /feeds/{id}/cancel                 — set the cooperative cancel flag
  POST /sources/{source_type}/discover    — list source columns for the UI's introspect button
  POST /connections/test                  — open a saved or inline connection, report ok/detail
  POST /connections/discover              — list source columns for a saved or inline connection
"""

import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from conn_config import ConnConfig
from scheduler import FeedScheduler
from sinks import REGISTRY as SINK_REGISTRY
from sources import REGISTRY


logger = logging.getLogger(__name__)


def _safe_detail(e: Exception) -> str:
    """Operator-facing failure hint that does NOT echo the raw driver message.

    Raw exception strings from DB drivers can contain host/DSN fragments; this
    endpoint is reachable without the internal token (it is proxied for the UI),
    so we return only the exception type and log the full detail server-side."""
    return type(e).__name__


class DiscoverRequest(BaseModel):
    source_config: dict = Field(default_factory=dict)


class ConnTestRequest(BaseModel):
    connection_id: str | None = None
    conn_type: str | None = None
    params: dict = Field(default_factory=dict)
    secrets: dict = Field(default_factory=dict)
    source_config: dict = Field(default_factory=dict)


def build_app(scheduler: FeedScheduler, config, connection_client=None) -> FastAPI:
    app = FastAPI(title="CT Batch", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "scheduled_feeds": scheduler.scheduled_feed_ids(),
            "known_source_types": list(REGISTRY.known_types()),
        }

    @app.post("/feeds/{feed_id}/run", status_code=202)
    def run_now(feed_id: str):
        try:
            job_id = scheduler.trigger_now(feed_id, triggered_by="manual")
        except ValueError as e:
            raise HTTPException(404, str(e))
        return {"job_id": job_id}

    @app.post("/feeds/{feed_id}/cancel", status_code=202)
    def cancel(feed_id: str):
        scheduler.request_cancel(feed_id)
        return {"requested": True}

    @app.post("/sources/{source_type}/discover")
    def discover(source_type: str, body: DiscoverRequest):
        """Open the source briefly, list its columns, close. Used by the Config UI
        to pre-populate the column-mapping form when adding a new feed."""
        try:
            source = REGISTRY.create(source_type, config)
        except ValueError as e:
            raise HTTPException(400, str(e))
        try:
            source.open()
            columns = source.discover_columns(body.source_config)
        except Exception as e:
            logger.exception("discover failed for source_type=%s", source_type)
            raise HTTPException(502, f"source error: {_safe_detail(e)}")
        finally:
            try:
                source.close()
            except Exception:
                pass
        return {"columns": columns}

    def _resolve(body: ConnTestRequest) -> ConnConfig:
        if body.connection_id:
            if connection_client is None:
                raise HTTPException(500, "connection client not configured")
            resolved = connection_client.resolve(body.connection_id)
            if resolved is None:
                raise HTTPException(404, "connection not found")
            try:
                return ConnConfig(resolved)
            except ValueError as e:
                raise HTTPException(400, str(e))
        if not body.conn_type:
            raise HTTPException(400, "connection_id or conn_type required")
        try:
            return ConnConfig({"conn_type": body.conn_type, "params": body.params, "secrets": body.secrets})
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/connections/test")
    def test_connection(body: ConnTestRequest):
        cfg = _resolve(body)
        source_types = set(REGISTRY.known_types())
        try:
            if cfg.conn_type in source_types:
                handler = REGISTRY.create(cfg.conn_type, cfg)
            else:
                handler = SINK_REGISTRY.create(cfg.conn_type, cfg)
            handler.open()
            detail = "connected"
            try:
                handler.close()
            except Exception:
                pass
            return {"ok": True, "detail": detail}
        except Exception as e:
            logger.warning("connection test failed for conn_type=%s", cfg.conn_type, exc_info=True)
            return {"ok": False, "detail": _safe_detail(e)}

    @app.post("/connections/discover")
    def discover_by_connection(body: ConnTestRequest):
        cfg = _resolve(body)
        try:
            source = REGISTRY.create(cfg.conn_type, cfg)
        except ValueError as e:
            raise HTTPException(400, str(e))
        try:
            source.open()
            columns = source.discover_columns(body.source_config)
        except Exception as e:
            logger.exception("discover failed for connection")
            raise HTTPException(502, f"source error: {_safe_detail(e)}")
        finally:
            try:
                source.close()
            except Exception:
                pass
        return {"columns": columns}

    return app
