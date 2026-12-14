"""WSGI entrypoint for Gunicorn / AWS EC2 production deployment."""

import os

from app import create_app


app = create_app(os.environ.get("FLASK_ENV", "production"))
