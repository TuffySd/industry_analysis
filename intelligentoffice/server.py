import os
import uvicorn
from src.app.config import settings
from src.app.main import app



if __name__ == "__main__":
    from src.app.logging_setup import init_logging
    init_logging()

    port = int(os.getenv("PORT", "9000"))
    reload = bool(os.getenv("RELOAD", False))
    print(f"🚀 Starting FastAPI server on http://0.0.0.0:{port}")
    print(f"📝 API docs available at http://0.0.0.0:{port}/docs")
    uvicorn.run("server:app", host="0.0.0.0", reload=reload, port=port, workers=settings.UVICORN_WORKERS)

