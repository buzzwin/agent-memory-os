"""Run the Home Inventory web app.

    python -m home_inventory_app.run

Set ANTHROPIC_API_KEY in the environment (or a .env file) to enable
camera-based item identification.
"""

import os

import uvicorn


def main():
    uvicorn.run(
        "home_inventory_app.server:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )


if __name__ == "__main__":
    main()
