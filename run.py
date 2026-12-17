"""Local development runner for SportSphere."""

import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app


app = create_app(os.environ.get("FLASK_ENV", "development"))

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 5050))
    app.run(host=host, port=port, debug=app.config.get("DEBUG", True))
