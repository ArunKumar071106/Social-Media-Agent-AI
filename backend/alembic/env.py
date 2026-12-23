import app.models  # noqa: F401
from alembic import context
from app.db import Base, engine

# LangGraph creates and migrates its own checkpoint tables; leave them alone.
IGNORED = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}

with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_object=lambda obj, name, type_, *_: (
            not (type_ == "table" and name in IGNORED)
            and getattr(getattr(obj, "table", None), "name", None) not in IGNORED
        ),
    )
    with context.begin_transaction():
        context.run_migrations()
