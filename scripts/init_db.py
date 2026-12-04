"""Create the pgvector extension and all tables.  Run:  python -m scripts.init_db"""
import asyncio

from sqlalchemy import text

from app import models  # noqa: F401  (registers the tables)
from app.db import Base, engine


async def main():
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print("Database ready.")


if __name__ == "__main__":
    asyncio.run(main())
