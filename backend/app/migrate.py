"""Brings the database up to date: our tables first, then LangGraph's checkpoint tables."""

from pathlib import Path

from alembic.config import Config

from alembic import command
from app.graphs.runner import checkpointer


def migrate() -> None:
    root = Path(__file__).parent.parent
    config = Config(root / "alembic.ini")
    config.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(config, "head")
    with checkpointer() as saver:
        saver.setup()


if __name__ == "__main__":
    migrate()
    print("Database is up to date")
