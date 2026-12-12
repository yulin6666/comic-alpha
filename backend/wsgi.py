"""Production entry point. Never launch an unprotected local app accidentally."""
import os
if os.environ.get("APP_MODE") != "cloud":
    raise RuntimeError("The public WSGI entry point requires APP_MODE=cloud")
from app import app as app
