"""
Thin connection helper. Nothing fancy — a single psycopg connection per script run
is enough at v1 scale (one user, one daily job).
"""
import os
import psycopg
from psycopg.rows import dict_row


def get_connection():
    """
    Reads DATABASE_URL from the environment, e.g.:
    postgresql://user:password@host:5432/dbname?sslmode=require
    (Neon/Supabase both give you this connection string directly in their dashboard.)
    """
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env and fill it in, "
            "or export it in your shell."
        )
    return psycopg.connect(dsn, row_factory=dict_row)


def init_schema(schema_path: str = None):
    """Apply schema.sql — safe to run repeatedly (uses IF NOT EXISTS everywhere)."""
    if schema_path is None:
        schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, "r") as f:
        sql = f.read()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
    print(f"Schema applied from {schema_path}")


if __name__ == "__main__":
    init_schema()
