import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.routes import router
from api.internal_routes import router as internal_router
from api.mcp_routes import router as mcp_router

# Setup logging
logging.basicConfig(level=logging.INFO)

# Docs off: the agent is reachable through the gateway's /api/agent proxy.
app = FastAPI(title="Smart Home OS - Agent Service", docs_url=None, redoc_url=None, openapi_url=None)

# Allow the frontend to connect
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(internal_router)  # gateway-only (scheduler); see api/internal_routes.py
app.include_router(mcp_router)  # gateway-only (/mcp, Claude connector); see api/mcp_routes.py

@app.get("/")
async def health_check():
    return {"status": "Agent Service is running"}