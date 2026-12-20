"""Start the server: python run.py

Environment variables (all optional):
  HOST    address to listen on (default 127.0.0.1; use 0.0.0.0 to allow other devices on the network)
  PORT    port number (default 8000)
  RELOAD  "1" to auto-restart when code changes (development only, default off)
"""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        reload=os.environ.get("RELOAD", "0") == "1",
    )
