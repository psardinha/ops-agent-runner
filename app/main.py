from fastapi import FastAPI

from app.routers.sources import router as sources_router

app = FastAPI(title="Mobile Voice Operations API",
              description= "Mock monitoring API for a mobile voice operations copilot",
              version="1.0.0")

app.include_router(sources_router)


@app.get("/health")
async def health():
  return {"status": "healthy", "application": "mobile-voice-api"}
