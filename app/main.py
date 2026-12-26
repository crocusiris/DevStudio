from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.container import get_container
from app.api.projects_tasks import router as projects_tasks_router
from app.api.rag_memory import router as rag_memory_router
from app.api.skills_marketplace import router as skills_marketplace_router
from app.api.workflows_mcp_llm_bench import router as workflows_mcp_llm_bench_router
from app.config import get_settings


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        get_container()
        yield

    app = FastAPI(
        title="DevStudio API",
        version="0.1.0",
        description="Open-source Multi-Agent Workbench for Software Understanding & Engineering Governance",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(projects_tasks_router)
    app.include_router(rag_memory_router)
    app.include_router(skills_marketplace_router)
    app.include_router(workflows_mcp_llm_bench_router)

    # Serve built frontend SPA when available
    dist_dir = get_settings().resource_root / "web" / "dist"
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(dist_dir / "index.html")

        @app.get("/{asset_path:path}", include_in_schema=False)
        def serve_frontend_asset(asset_path: str) -> FileResponse:
            if asset_path.split("/", 1)[0] == "api":
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = (dist_dir / asset_path).resolve()
            if candidate.is_file() and dist_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = get_settings()
    uvicorn.run("app.main:app", host=s.host, port=s.port, reload=False)
