"""
classifier.py — Tags jobs based on title patterns defined in config.ROLES.
"""
from config import ROLES


def classify(title: str, description: str = "") -> list[str]:
    """Return list of matching role tags, e.g. ["data_engineer", "python_required"]."""
    text = (title + " " + description).lower()
    return [tag for tag, patterns in ROLES.items() if any(p in text for p in patterns)]


def is_relevant(title: str, description: str = "") -> bool:
    return len(classify(title, description)) > 0
