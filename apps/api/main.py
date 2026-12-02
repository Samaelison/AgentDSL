"""API composition root.

Only transport-level health behavior exists in the skeleton. Domain routes are
added after their application interfaces and security checks are implemented.
"""

from typing import Any


def create_app() -> Any:
    """Create the FastAPI application without hiding the optional dependency."""
    try:
        from fastapi import FastAPI
    except ImportError as exc:  # pragma: no cover - depends on local environment
        raise RuntimeError("Install AgentDSL runtime dependencies before starting the API") from exc

    app = FastAPI(title="AgentDSL API", version="0.1.0")

    @app.get("/health/live", include_in_schema=False)
    async def liveness() -> dict[str, str]:
        return {"status": "alive"}

    return app


app = create_app()
