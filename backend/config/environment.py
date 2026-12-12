from pathlib import Path

from dotenv import load_dotenv


def load_project_environment(project_root: Path) -> bool:
    """Load the repository's .env without overriding explicitly exported variables."""
    return load_dotenv(dotenv_path=Path(project_root) / ".env", override=False)
