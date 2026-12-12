"""FastAPI application: public pages (landing, sign-in), the signed-in app, and the API under /api."""
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from jobbot.api import scheduler
from jobbot.core import config, safekeep
from jobbot.api.routes import (admin, auth, community, contacts, extension, jobs, preferences, questions,
                               resumes, run, setup, status, system, tracker)
from jobbot.api.headers import SecurityHeadersMiddleware
from jobbot.api.security import AuthMiddleware

STATIC = config.FRONTEND  # the web UI (frontend/ at the repository root)


class UIFiles(StaticFiles):
    """Static files that the browser re-checks on every load, so UI updates show up without a hard refresh."""

    async def get_response(self, path, scope):
        if scope["path"].startswith("/api/"):  # an unknown API address stays a JSON error, not the 404 page
            raise HTTPException(404, "Not found")
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _page(name: str):
    def serve():
        return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})
    return serve


def create_app() -> FastAPI:
    app = FastAPI(title="AutoApply", docs_url=None, redoc_url=None)
    for module in (auth, admin, status, setup, resumes, preferences, run, questions, jobs, contacts, tracker,
                   system, extension, community):
        app.include_router(module.router)
    for path in ("/login", "/signup", "/forgot"):
        app.add_api_route(path, _page("auth.html"), include_in_schema=False)
    app.add_api_route("/docs", _page("docs.html"), include_in_schema=False)  # public documentation
    app.add_api_route("/about", _page("about.html"), include_in_schema=False)
    app.add_api_route("/privacy", _page("privacy.html"), include_in_schema=False)
    app.add_api_route("/terms", _page("terms.html"), include_in_schema=False)
    app.add_api_route("/app", _page("app.html"), include_in_schema=False)  # signed-in only (middleware)
    app.mount("/", UIFiles(directory=STATIC, html=True), name="static")
    app.add_middleware(AuthMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    safekeep.check_all()  # before anything opens the databases
    scheduler.start()
    return app
