import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from opslens.config import BASE_DIR


def get_engine():
    missing = [k for k in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD") if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"Missing database settings: {', '.join(missing)}. Copy .env.example to .env.")

    url = URL.create(
        drivername="postgresql+psycopg2",
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT")),
        database=os.getenv("DB_NAME"),
    )
    return create_engine(url)


def run_sql_file(engine, relative_path):
    sql = (BASE_DIR / relative_path).read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def upsert(conn, df, table, key_columns):
    """Insert rows, updating existing ones that share the key. Rerunning with the
    same data therefore leaves the table unchanged instead of duplicating it."""
    if df.empty:
        return 0
    schema, name = table.split(".")
    temp = f"tmp_{name}"
    df.to_sql(temp, conn, if_exists="replace", index=False)

    cols = list(df.columns)
    col_list = ", ".join(cols)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in key_columns)
    conflict = ", ".join(key_columns)
    action = f"DO UPDATE SET {updates}" if updates else "DO NOTHING"
    conn.execute(text(
        f"INSERT INTO {table} ({col_list}) SELECT {col_list} FROM {temp} "
        f"ON CONFLICT ({conflict}) {action}"
    ))
    conn.execute(text(f"DROP TABLE {temp}"))
    return len(df)
