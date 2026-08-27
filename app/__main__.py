"""Run the app locally: `python -m app`.

The host uses the `Procfile`, which passes the port it assigned. This is the
local equivalent, and it exists so that `PORT` is read from the environment
with a default in exactly one place rather than being a value you have to
remember to pass by hand.

Both paths start the same ASGI object, so a locally-run app and a deployed one
cannot diverge in behaviour.
"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    # The default is for local development ONLY. In production the Procfile
    # passes the port the platform assigned; setting PORT yourself on the host
    # overrides that assignment and the service becomes unreachable, with a
    # health-check timeout as the only symptom.
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app.web:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
