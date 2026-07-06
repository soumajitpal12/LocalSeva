# WSGI entrypoint for production servers.
#
# Local development: keep using `python app.py` (auto-reload, debug mode).
# Production:         run this module through a WSGI server instead of
#                      Flask's built-in dev server, e.g.:
#
#   gunicorn -w 4 -b 0.0.0.0:$PORT wsgi:app
#
# The app.py module already creates/migrates the database and reads all
# config from environment variables at import time, so nothing else is
# needed here.

from app import app

if __name__ == "__main__":
    app.run()
