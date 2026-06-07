"""Safe SQL execution via Supabase.

Executes validated SQL queries against the Supabase database.
All queries MUST pass through SQLGuard validation before execution.
Only read-only queries (SELECT, WITH) are permitted.
"""

import logging
from typing import Any, Dict, List, Optional

from supabase import Client

from .sql_guard import SQLGuard, SQLGuardError

logger = logging.getLogger(__name__)


class SQLExecutorError(RuntimeError):
    """Raised when SQL execution fails for a non-validation reason."""
    pass


class SQLExecutor:
    """Executes validated SQL queries against Supabase.

    Every query passes through SQLGuard before execution.  If validation
    fails, the query is rejected with a clear error — it is never sent
    to the database.

    Usage:
        executor = SQLExecutor(client, guard)
        results = await executor.query("SELECT * FROM work_orders LIMIT 10")
    """

    def __init__(self, client: Client, guard: SQLGuard) -> None:
        """Initialize the executor.

        Args:
            client: An initialized Supabase Client instance.
            guard:  An SQLGuard instance for query validation.
        """
        self.client = client
        self.guard = guard

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a read-only SQL query.

        Steps:
            1. Validate the query via SQLGuard.
            2. Substitute any named parameters safely.
            3. Execute via Supabase RPC (exec_sql).
            4. Return the result rows.

        Args:
            sql: The SQL query string. Must be SELECT or WITH.
            params: Optional dict of named parameters to substitute.
                    e.g., {"org_id": "uuid-here"} -> :org_id in SQL.

        Returns:
            List of row dicts. Empty list if no rows match.

        Raises:
            SQLGuardError: If the query fails validation.
            SQLExecutorError: If the query execution fails.
        """
        # 1. Validate
        self.guard.validate_or_raise(sql)

        # 2. Parameter substitution (simple named-param style)
        final_sql = self._bind_params(sql, params or {})

        # 3. Execute
        logger.debug("Executing SQL: %s", final_sql[:200])
        results = await self._execute_raw(final_sql)

        logger.debug("Query returned %d rows", len(results))
        return results

    async def execute_raw(self, sql: str) -> List[Dict[str, Any]]:
        """Execute SQL directly via Supabase RPC.

        WARNING: This bypasses SQLGuard validation. Use with caution.
        Prefer `query()` for all user-provided SQL.

        Args:
            sql: The raw SQL string.

        Returns:
            List of row dicts.

        Raises:
            SQLExecutorError: If execution fails.
        """
        return await self._execute_raw(sql)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _execute_raw(self, sql: str) -> List[Dict[str, Any]]:
        """Execute SQL via supabase.rpc('exec_sql', ...).

        Falls back to a direct REST query if the RPC is not available.

        Args:
            sql: The SQL query string.

        Returns:
            List of row dicts from the response data.

        Raises:
            SQLExecutorError: On any execution error.
        """
        try:
            resp = self.client.rpc("exec_sql", {"query": sql}).execute()
            data = resp.data
            if data is None:
                return []
            # Supabase may return a single dict or a list of dicts
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return [data]
            return []
        except Exception as exc:
            logger.error("SQL execution failed: %s", exc)
            raise SQLExecutorError(
                f"Database query failed: {exc}"
            ) from exc

    @staticmethod
    def _bind_params(sql: str, params: Dict[str, Any]) -> str:
        """Safely substitute named parameters into a SQL string.

        Uses simple string replacement of :param_name placeholders.
        Values are escaped to prevent SQL injection.

        Args:
            sql: SQL string with :name placeholders.
            params: Dict of parameter names to values.

        Returns:
            SQL string with parameters substituted.
        """
        if not params:
            return sql

        result = sql
        for key, value in params.items():
            placeholder = f":{key}"
            if placeholder not in result:
                continue
            escaped = SQLExecutor._escape_value(value)
            result = result.replace(placeholder, escaped)
        return result

    @staticmethod
    def _escape_value(value: Any) -> str:
        """Escape a single value for safe SQL interpolation.

        Args:
            value: The value to escape.

        Returns:
            SQL-safe string representation of the value.
        """
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, str):
            # Escape single quotes by doubling them
            escaped = value.replace("'", "''")
            return f"'{escaped}'"
        if isinstance(value, (list, tuple)):
            # Array literal: '{a,b,c}'
            escaped_items = [str(SQLExecutor._escape_value(v)) for v in value]
            return "ARRAY[" + ",".join(escaped_items) + "]"
        # Fallback: convert to string and quote
        return f"'{str(value).replace(''', ''''')}'"
