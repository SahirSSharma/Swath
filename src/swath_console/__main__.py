from __future__ import annotations

import os

import uvicorn
from dotenv import load_dotenv

load_dotenv()


def main() -> None:
    host = os.environ.get("CONSOLE_HOST", "127.0.0.1")
    port = int(os.environ.get("CONSOLE_PORT", "8787"))
    uvicorn.run("swath_console.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
