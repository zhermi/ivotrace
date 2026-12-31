"""REST API, version 1: one router per domain, mounted under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from ivotrace.server.api import health, projects, scans, sources

API_PREFIX = "/api/v1"

router = APIRouter()
router.include_router(health.router)
router.include_router(projects.router)
router.include_router(sources.router)
router.include_router(scans.router)
