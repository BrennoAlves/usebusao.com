"""Handlers de erro HTTP da aplicação."""

from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates


def register_error_handlers(app: FastAPI, app_path: Path, cache_version: str) -> None:
    """Registra os handlers de erro 401, 404 e 500."""
    templates = Jinja2Templates(directory=app_path / "templates")

    @app.exception_handler(401)
    async def unauthorized_handler(request: Request, exc):
        """Redireciona para login quando sessão admin expira; JSON para APIs."""
        if request.url.path.startswith("/adoado/api/"):
            return Response(
                content='{"detail": "Not authenticated"}',
                status_code=401,
                media_type="application/json",
            )
        if request.url.path.startswith("/adoado"):
            return RedirectResponse(url="/adoado/login", status_code=303)
        return Response(
            content='{"detail": "Not authenticated"}',
            status_code=401,
            media_type="application/json",
        )

    @app.exception_handler(404)
    async def not_found_handler(request: Request, exc):
        if request.url.path.startswith("/api"):
            return Response(
                content='{"detail": "Not found"}',
                status_code=404,
                media_type="application/json",
            )
        return templates.TemplateResponse(
            request,
            "errors/404.html",
            {"request": request, "cache_v": cache_version},
            status_code=404,
        )

    @app.exception_handler(500)
    async def server_error_handler(request: Request, exc):
        from .config import get_logger

        get_logger().error(f"Internal server error: {exc}")
        if request.url.path.startswith("/api"):
            return Response(
                content='{"detail": "Internal server error"}',
                status_code=500,
                media_type="application/json",
            )
        return templates.TemplateResponse(
            request,
            "errors/500.html",
            {"request": request, "cache_v": cache_version},
            status_code=500,
        )
