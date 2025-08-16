#!/usr/bin/env python3
"""
load_to_sql.py

This script loads a CSV file into a SQL Server table using the `pyodbc`
library.  It is designed to be simple and generic; you can customise
connection details and table names via command line flags or environment
variables.

The script reads the entire CSV into a Pandas DataFrame and then
inserts rows into the specified table.  For large datasets you may
prefer to perform a bulk insert or use SQL Server's native BULK INSERT
command; adapt the script as needed.

Usage:

    python load_to_sql.py --csv path/to/data.csv \
                          --table dbo.QuickBooksIncome \
                          --server myserver \
                          --database mydb \
                          --username sa \
                          --password secret

Any of the connection parameters can also be supplied via environment
variables: `SQL_SERVER`, `SQL_DATABASE`, `SQL_USERNAME`,
`SQL_PASSWORD`, and `SQL_DRIVER` (defaults to `ODBC Driver 17 for SQL
Server`).
"""

import argparse
import os
import sys
from typing import Optional

import pandas as pd
import pyodbc


def connect(server: str, database: str, username: str, password: str, driver: str) -> pyodbc.Connection:
    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        f"UID={username};"
        f"PWD={password}"
    )
    return pyodbc.connect(conn_str, autocommit=False)


def insert_dataframe(df: pd.DataFrame, table: str, conn: pyodbc.Connection) -> None:
    cursor = conn.cursor()
    columns = list(df.columns)
    placeholders = ",".join(["?"] * len(columns))
    col_list = ",".join(f"[{col}]" for col in columns)
    insert_sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"

    # pyodbc cannot directly insert NaN values, convert NaN to None
    rows = [tuple(None if pd.isna(val) else val for val in row) for row in df.itertuples(index=False, name=None)]
    cursor.fast_executemany = True  # boost performance for large inserts
    cursor.executemany(insert_sql, rows)
    conn.commit()
    cursor.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Load a CSV into SQL Server using pyodbc")
    parser.add_argument("--csv", required=True, help="Path to CSV file to load")
    parser.add_argument("--table", required=True, help="Fully qualified table name (e.g. dbo.Income)")
    parser.add_argument("--server", default=os.environ.get("SQL_SERVER"), help="SQL Server hostname")
    parser.add_argument("--database", default=os.environ.get("SQL_DATABASE"), help="SQL Server database name")
    parser.add_argument("--username", default=os.environ.get("SQL_USERNAME"), help="SQL Server username")
    parser.add_argument("--password", default=os.environ.get("SQL_PASSWORD"), help="SQL Server password")
    parser.add_argument("--driver", default=os.environ.get("SQL_DRIVER", "ODBC Driver 17 for SQL Server"), help="ODBC driver name")

    args = parser.parse_args(argv)

    # Validate required parameters
    for param in ["server", "database", "username", "password"]:
        if getattr(args, param) is None:
            print(f"Error: --{param} must be provided either as a flag or environment variable", file=sys.stderr)
            return 1

    # Load CSV
    try:
        df = pd.read_csv(args.csv)
    except Exception as exc:
        print(f"Failed to read CSV: {exc}", file=sys.stderr)
        return 1

    # Connect to SQL Server and insert data
    try:
        conn = connect(args.server, args.database, args.username, args.password, args.driver)
        insert_dataframe(df, args.table, conn)
    except Exception as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            conn.close()
        except Exception:
            pass

    print(f"Loaded {len(df)} rows into {args.table}")
    return 0


if __name__ == "__main__":
    sys.exit(main())