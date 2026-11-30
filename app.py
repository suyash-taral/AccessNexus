"""Production entry point for the original AccessNexus Flask dashboard."""
from src.access.webapp import create_app

app = create_app()
