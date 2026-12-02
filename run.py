#!/usr/bin/env python3
"""Start C.C.E. Production: gunicorn (see DEPLOY.md). This launcher uses Waitress if installed, else Flask's threaded server."""
import os
from server.app import create_app

app = create_app()
if __name__ == "__main__":
    host, port = os.environ.get("CCE_HOST", "127.0.0.1"), int(os.environ.get("CCE_PORT", "8080"))
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=32)
    except ImportError:
        app.run(host=host, port=port, threaded=True)
