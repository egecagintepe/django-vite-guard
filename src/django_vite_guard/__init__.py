"""Django Vite Guard: validate collected Vite frontend builds before deploy."""

from .checker import (
    AppReport,
    AppSpec,
    GuardOptions,
    VerificationReport,
    verify_app,
    verify_apps,
)

__all__ = [
    "AppReport",
    "AppSpec",
    "GuardOptions",
    "VerificationReport",
    "verify_app",
    "verify_apps",
]

__version__ = "0.1.0"
