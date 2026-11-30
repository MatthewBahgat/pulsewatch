from fastapi import APIRouter

from app.api.v1.alerts import router as alerts_router
from app.api.v1.auth import router as auth_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.incidents import router as incidents_router
from app.api.v1.preferences import router as preferences_router
from app.api.v1.tests import router as tests_router
from app.api.v1.websites import router as websites_router

# Feature routers (auth, tests, websites, ...) are included here as later phases add them.
api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(websites_router)
api_router.include_router(dashboard_router)
api_router.include_router(incidents_router)
api_router.include_router(alerts_router)
api_router.include_router(preferences_router)
api_router.include_router(tests_router)
