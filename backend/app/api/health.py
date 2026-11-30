from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from app.core.health import ReadinessCheck, get_readiness_checks

router = APIRouter(prefix="/health", tags=["health"])


class LiveResponse(BaseModel):
    status: Literal["ok"]


class ReadyResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["ok", "failed"]]


@router.get("/live", response_model=LiveResponse)
def live() -> LiveResponse:
    """Liveness: the process is running. Deliberately checks no dependencies."""
    return LiveResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse)
def ready(
    response: Response,
    checks: Annotated[dict[str, ReadinessCheck], Depends(get_readiness_checks)],
) -> ReadyResponse:
    """Readiness: dependencies are reachable. Failure details go to logs, not to clients."""
    results: dict[str, Literal["ok", "failed"]] = {
        name: ("ok" if check() else "failed") for name, check in checks.items()
    }
    healthy = all(v == "ok" for v in results.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status="ok" if healthy else "unavailable", checks=results)
