from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.environ.get("MOCK_HOST", "127.0.0.1")
    port = int(os.environ.get("MOCK_PORT", "8080"))
    uvicorn.run("mock_icas.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
