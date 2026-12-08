"""WSGI entry point for production: gunicorn wsgi:app"""
from main import handlers
from server import create_app

app = create_app(handlers)
