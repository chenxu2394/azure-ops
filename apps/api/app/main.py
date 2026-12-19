from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.auth import authorize_principal
from app.routers import actions, health, plans, resource_groups
from app.settings import get_settings

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0")


@app.middleware("http")
async def protect_production_site(request: Request, call_next):
    is_public_health_request = request.method == "GET" and request.url.path == "/api/v1/health"
    if settings.environment in {"prod", "production"} and not is_public_health_request:
        try:
            authorize_principal(
                request.headers.get("X-MS-CLIENT-PRINCIPAL"),
                request.headers.get("X-MS-CLIENT-PRINCIPAL-IDP"),
            )
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(resource_groups.router, prefix="/api/v1")
app.include_router(plans.router, prefix="/api/v1")
app.include_router(actions.router, prefix="/api/v1")

static_dir = Path(__file__).parent / "static"
if (static_dir / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")


@app.get("/", include_in_schema=False)
async def root():
    index_file = static_dir / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"service": "azureops-api", "docs": "/docs"}


@app.get("/{full_path:path}", include_in_schema=False)
async def frontend_fallback(full_path: str):
    index_file = static_dir / "index.html"
    if index_file.exists() and not full_path.startswith("api/"):
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Not found")
