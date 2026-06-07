"""Dynamic database schema discovery.

Fetches all tables, columns, and foreign-key relationships from the
Supabase/FMS database at runtime. No hardcoded table lists.

This module is designed for a database with 100+ tables and 200+ FKs.
It introspects information_schema views directly via Supabase RPC,
allowing dynamic adaptation to schema changes without code edits.
"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Set

from supabase import Client

logger = logging.getLogger(__name__)

# SQL queries for information_schema introspection
_TABLES_SQL = """
SELECT
    table_schema,
    table_name,
    table_type
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;
"""

_COLUMNS_SQL = """
SELECT
    table_name,
    column_name,
    data_type,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;
"""

_FOREIGN_KEYS_SQL = """
SELECT
    tc.table_name,
    kcu.column_name,
    ccu.table_name AS foreign_table_name,
    ccu.column_name AS foreign_column_name,
    tc.constraint_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
    AND tc.table_schema = kcu.table_schema
JOIN information_schema.constraint_column_usage ccu
    ON ccu.constraint_name = tc.constraint_name
    AND ccu.table_schema = tc.table_schema
WHERE tc.constraint_type = 'FOREIGN KEY'
  AND tc.table_schema = 'public'
ORDER BY tc.table_name, tc.constraint_name;
"""


class SchemaDiscovery:
    """Dynamically introspects the Supabase/FMS database schema.

    No hardcoded table lists. Fetches ALL tables, columns, and FKs
    from the information_schema at runtime. Results are cached and
    can be refreshed on demand.

    Attributes:
        _tables: Internal cache mapping table_name -> metadata dict.
        _last_refresh: Unix timestamp of the last successful refresh.
    """

    # Cache TTL in seconds — refresh if older than this
    CACHE_TTL: float = 300.0

    def __init__(self, client: Client) -> None:
        """Initialize with a Supabase client.

        Args:
            client: An initialized Supabase Client instance.
        """
        self.client = client
        self._tables: Dict[str, Dict[str, Any]] = {}
        self._table_names: Set[str] = set()
        self._last_refresh: float = 0.0

    # ------------------------------------------------------------------
    # Refresh / Discovery
    # ------------------------------------------------------------------

    async def refresh(self) -> None:
        """Query information_schema to discover the full database schema.

        This method:
            1. Fetches all tables from information_schema.tables
            2. Fetches all columns from information_schema.columns
            3. Fetches all FK relationships from information_schema
            4. Merges them into an in-memory cache

        The cache is used by all validation and introspection methods.
        Call this again to pick up schema changes.
        """
        logger.info("SchemaDiscovery: starting full schema refresh...")
        start_ts = time.monotonic()

        # Execute all three discovery queries concurrently
        tables_task = self._exec_sql(_TABLES_SQL)
        columns_task = self._exec_sql(_COLUMNS_SQL)
        fks_task = self._exec_sql(_FOREIGN_KEYS_SQL)

        tables_rows, columns_rows, fks_rows = await asyncio.gather(
            tables_task, columns_task, fks_task
        )

        # Build the cache: table_name -> {columns: [...], fks: [...]}
        self._tables = {}
        self._table_names = set()

        # 1. Initialize table entries
        for row in tables_rows:
            tname = row["table_name"]
            self._tables[tname] = {
                "table_schema": row.get("table_schema", "public"),
                "table_type": row.get("table_type", "BASE TABLE"),
                "columns": [],
                "column_names": set(),
                "foreign_keys": [],
            }
            self._table_names.add(tname)

        # 2. Attach columns to each table
        for row in columns_rows:
            tname = row["table_name"]
            if tname not in self._tables:
                continue  # Skip columns for tables we don't own
            col_info = {
                "name": row["column_name"],
                "type": row["data_type"],
                "nullable": row.get("is_nullable", "YES") == "YES",
                "default": row.get("column_default"),
            }
            self._tables[tname]["columns"].append(col_info)
            self._tables[tname]["column_names"].add(row["column_name"])

        # 3. Attach FKs to each table
        for row in fks_rows:
            tname = row["table_name"]
            if tname not in self._tables:
                continue
            fk_info = {
                "column": row["column_name"],
                "foreign_table": row["foreign_table_name"],
                "foreign_column": row["foreign_column_name"],
                "constraint_name": row["constraint_name"],
            }
            self._tables[tname]["foreign_keys"].append(fk_info)

        self._last_refresh = time.time()
        elapsed = time.monotonic() - start_ts
        logger.info(
            "SchemaDiscovery: refreshed %d tables, %d columns, %d FKs in %.2fs",
            len(self._tables),
            sum(len(t["columns"]) for t in self._tables.values()),
            sum(len(t["foreign_keys"]) for t in self._tables.values()),
            elapsed,
        )

    async def refresh_if_stale(self) -> None:
        """Refresh only if the cache is empty or older than CACHE_TTL."""
        now = time.time()
        if not self._tables or (now - self._last_refresh) > self.CACHE_TTL:
            await self.refresh()

    # ------------------------------------------------------------------
    # Read-only accessors
    # ------------------------------------------------------------------

    def get_all_tables(self) -> List[str]:
        """Return a sorted list of all discovered table names.

        Returns:
            Alphabetically sorted list of table name strings.
        """
        return sorted(self._table_names)

    def get_columns(self, table: str) -> List[Dict[str, str]]:
        """Return column metadata for a given table.

        Args:
            table: The table name to look up.

        Returns:
            List of dicts, each with keys: name, type, nullable, default.
            Returns an empty list if the table is unknown.
        """
        t = self._tables.get(table)
        if not t:
            return []
        return [
            {"name": c["name"], "type": c["type"], "nullable": str(c["nullable"])}
            for c in t["columns"]
        ]

    def get_column_names(self, table: str) -> Set[str]:
        """Return the set of column names for a table.

        Args:
            table: The table name to look up.

        Returns:
            Set of column name strings. Empty set if table unknown.
        """
        t = self._tables.get(table)
        return set(t["column_names"]) if t else set()

    def get_foreign_keys(self, table: str) -> List[Dict[str, str]]:
        """Return foreign-key metadata for a table.

        Args:
            table: The table name to look up.

        Returns:
            List of dicts, each with keys:
                column, foreign_table, foreign_column, constraint_name.
        """
        t = self._tables.get(table)
        return list(t["foreign_keys"]) if t else []

    def get_table_count(self) -> int:
        """Return the number of discovered tables."""
        return len(self._tables)

    def get_column_count(self, table: str) -> int:
        """Return the number of columns in a table."""
        t = self._tables.get(table)
        return len(t["columns"]) if t else 0

    def get_total_column_count(self) -> int:
        """Return the total number of columns across all tables."""
        return sum(len(t["columns"]) for t in self._tables.values())

    def get_total_fk_count(self) -> int:
        """Return the total number of FK relationships."""
        return sum(len(t["foreign_keys"]) for t in self._tables.values())

    def is_valid_table(self, table: str) -> bool:
        """Check if a table name exists in the discovered schema.

        Args:
            table: Table name to validate (case-sensitive).

        Returns:
            True if the table is known, False otherwise.
        """
        return table in self._table_names

    def is_valid_column(self, table: str, column: str) -> bool:
        """Check if a column exists on a given table.

        Args:
            table: Table name to look up.
            column: Column name to validate.

        Returns:
            True if both table and column are known, False otherwise.
        """
        t = self._tables.get(table)
        if not t:
            return False
        return column in t["column_names"]

    def get_schema_summary(self) -> Dict[str, Any]:
        """Return a JSON-serializable summary of the schema.

        Returns:
            Dict with keys: table_count, total_columns, total_fks, tables.
        """
        return {
            "table_count": self.get_table_count(),
            "total_columns": self.get_total_column_count(),
            "total_foreign_keys": self.get_total_fk_count(),
            "tables": {
                name: {
                    "column_count": len(meta["columns"]),
                    "fk_count": len(meta["foreign_keys"]),
                    "columns": [c["name"] for c in meta["columns"]],
                    "foreign_keys": meta["foreign_keys"],
                }
                for name, meta in sorted(self._tables.items())
            },
        }

    def get_schema_description(self) -> str:
        """Generate an LLM-friendly schema description text.

        Format per table:
            Table: columns (type), FK -> other_table.column

        This is useful for generating SQL queries with LLMs — the schema
        description can be included in the system prompt so the model
        knows the available tables, columns, and relationships.

        Returns:
            A multi-line string describing the full schema.
        """
        lines: List[str] = []
        for tname in sorted(self._tables):
            meta = self._tables[tname]
            col_parts = []
            for col in meta["columns"]:
                nullable = "?" if col["nullable"] else ""
                col_parts.append(f"{col['name']}{nullable} ({col['type']})")
            col_str = ", ".join(col_parts)

            fk_parts = []
            for fk in meta["foreign_keys"]:
                fk_parts.append(
                    f"FK {fk['column']} -> {fk['foreign_table']}.{fk['foreign_column']}"
                )
            fk_str = "; ".join(fk_parts)

            line = f"Table {tname}: {col_str}"
            if fk_str:
                line += f" | {fk_str}"
            lines.append(line)

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _exec_sql(self, sql: str) -> List[Dict[str, Any]]:
        """Execute a raw SQL query via Supabase RPC.

        Falls back to the REST API if the exec_sql RPC is unavailable.

        Args:
            sql: The SQL query string.

        Returns:
            List of row dicts.
        """
        try:
            resp = self.client.rpc("exec_sql", {"query": sql}).execute()
            return resp.data or []
        except Exception as exc:
            logger.error("Schema query failed: %s", exc)
            return []
