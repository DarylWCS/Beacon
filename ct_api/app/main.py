from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db import engine, close_connector
from app.models import Base
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, entity_trackers, entities, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant,
)
from app.api.routes.entities import close_ct_data_connector


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables on startup (use Alembic in production)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()
    await close_connector()
    await close_ct_data_connector()


app = FastAPI(
    title="Control Tower Config API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(event_types.router, prefix="/api/v1")
app.include_router(accumulators.router, prefix="/api/v1")
app.include_router(metrics.router, prefix="/api/v1")
app.include_router(tags.router, prefix="/api/v1")
app.include_router(cdc_mappings.router, prefix="/api/v1")
app.include_router(entity_trackers.router, prefix="/api/v1")
app.include_router(entities.router, prefix="/api/v1")
app.include_router(batch_feeds.router, prefix="/api/v1")
app.include_router(atlas_boards.router, prefix="/api/v1")
app.include_router(atlas_alerts.router, prefix="/api/v1")
app.include_router(atlas_prefs.router, prefix="/api/v1")
app.include_router(atlas_assistant.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}
