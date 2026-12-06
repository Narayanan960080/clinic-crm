"""Remote configuration for the Clinic CRM mobile app (splash / force update)."""

from __future__ import annotations

import os


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def get_mobile_app_config() -> dict:
    return {
        "minimum_app_version": os.getenv("APP_MINIMUM_VERSION", "1.0.1").strip(),
        "force_app_update": _flag("APP_FORCE_UPDATE", "true"),
        "is_app_under_maintenance": _flag("APP_UNDER_MAINTENANCE", "true"),
        "maintenance_title": os.getenv("APP_MAINTENANCE_TITLE", "Under maintenance"),
        "maintenance_message": os.getenv(
            "APP_MAINTENANCE_MESSAGE",
            "We're performing scheduled maintenance. Please check back shortly.",
        ),
        "update_title": os.getenv("APP_UPDATE_TITLE", "Update required"),
        "update_message": os.getenv(
            "APP_UPDATE_MESSAGE",
            "A newer version of the app is required. Please update to continue.",
        ),
        "android_store_url": os.getenv("APP_ANDROID_STORE_URL", "").strip(),
        "ios_store_url": os.getenv("APP_IOS_STORE_URL", "").strip(),
    }