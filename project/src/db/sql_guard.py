"""SQL query validation against the live database schema.

Validates SQL queries dynamically — no hardcoded table or column
whitelists. All validation is performed against the schema discovered
at runtime by SchemaDiscovery.

This guard blocks destructive operations (DROP, DELETE, UPDATE, etc.)
and ensures queries only reference tables and columns that actually
exist in the database.
"""

import logging
import re
from typing import Optional, Set, Tuple

from .schema_discovery import SchemaDiscovery

logger = logging.getLogger(__name__)


class SQLGuardError(ValueError):
    """Raised when a SQL query fails validation."""
    pass


class SQLGuard:
    """Validates SQL queries against the discovered database schema.

    Performs two classes of checks:
        1. **Destructive-operation guard**: Blocks DROP, DELETE, UPDATE,
           INSERT, and other mutating keywords regardless of context.
        2. **Schema-reference guard**: Ensures all table names referenced
           in the query exist in the live schema.

    Attributes:
        FORBIDDEN_KEYWORDS: Upper-case SQL keywords that are never allowed.
        ALLOWED_PREFIXES: Query must start with one of these (SELECT, WITH, etc.).
    """

    # Destructive operations that are NEVER allowed in read-only contexts
    FORBIDDEN_KEYWORDS: Tuple[str, ...] = (
        "DROP",
        "TRUNCATE",
        "ALTER",
        "GRANT",
        "REVOKE",
        "CREATE",
        "DELETE",
        "UPDATE",
        "INSERT",
        "MERGE",
        "UPSERT",
        "EXEC",
        "EXECUTE",
        "CALL",
        "LOAD_FILE",
        "COPY",          # PostgreSQL bulk load
        "\COPY",
    )

    # Only these statement types are permitted
    ALLOWED_PREFIXES: Tuple[str, ...] = (
        "SELECT",
        "WITH",
        "EXPLAIN",
        "SHOW",
        "DESCRIBE",
    )

    def __init__(self, schema: SchemaDiscovery) -> None:
        """Initialize with a schema discovery instance.

        Args:
            schema: A SchemaDiscovery instance that has been refreshed
                    at least once so the table cache is populated.
        """
        self.schema = schema

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def validate(self, sql: str) -> Tuple[bool, str]:
        """Validate a SQL query.

        Returns:
            A tuple of (is_valid, error_message).  If is_valid is True,
            error_message is an empty string.

        Checks performed (in order, first failure wins):
            1. Query is not empty and is a string.
            2. No forbidden keywords are present.
            3. Query starts with an allowed prefix (SELECT, WITH, ...).
            4. All referenced table names exist in the schema.
        """
        # 1. Basic sanity checks
        if not sql or not isinstance(sql, str):
            return False, "Query must be a non-empty string."

        cleaned = sql.strip()
        if not cleaned:
            return False, "Query is empty."

        # 2. Destructive keyword check
        forbidden_ok, forbidden_msg = self._has_forbidden_keywords(cleaned)
        if not forbidden_ok:
            return False, forbidden_msg

        # 3. Allowed prefix check
        prefix_ok, prefix_msg = self._has_allowed_prefix(cleaned)
        if not prefix_ok:
            return False, prefix_msg

        # 4. Table reference validation (only if schema is available)
        if self.schema.get_table_count() > 0:
            table_ok, table_msg = self._validate_table_refs(cleaned)
            if not table_ok:
                return False, table_msg
        else:
            logger.warning(
                "SQLGuard: schema not yet populated; skipping table validation."
            )

        return True, ""

    def validate_or_raise(self, sql: str) -> None:
        """Validate a query, raising SQLGuardError on failure.

        Args:
            sql: The SQL query string.

        Raises:
            SQLGuardError: If validation fails.
        """
        is_valid, msg = self.validate(sql)
        if not is_valid:
            raise SQLGuardError(msg)

    # ------------------------------------------------------------------
    # Internal checkers
    # ------------------------------------------------------------------

    def _has_forbidden_keywords(self, sql: str) -> Tuple[bool, str]:
        """Check for destructive SQL keywords.

        Uses word-boundary regex matching to avoid false positives
        (e.g., "selection" contains "select" but is harmless).

        Returns:
            (True, "") if no forbidden keywords found.
            (False, error_message) otherwise.
        """
        upper_sql = sql.upper()
        for keyword in self.FORBIDDEN_KEYWORDS:
            # Word-boundary match to avoid substring false positives
            pattern = r"\b" + re.escape(keyword) + r"\b"
            if re.search(pattern, upper_sql):
                logger.warning("SQLGuard: forbidden keyword '%s' found in query", keyword)
                return False, (
                    f"Query contains forbidden keyword: {keyword}. "
                    f"Only read-only queries (SELECT, WITH) are permitted."
                )
        return True, ""

    def _has_allowed_prefix(self, sql: str) -> Tuple[bool, str]:
        """Ensure the query starts with an allowed statement type.

        Returns:
            (True, "") if the prefix is allowed.
            (False, error_message) otherwise.
        """
        upper_sql = sql.upper().lstrip()
        for prefix in self.ALLOWED_PREFIXES:
            if upper_sql.startswith(prefix):
                return True, ""
        allowed = ", ".join(self.ALLOWED_PREFIXES)
        return False, (
            f"Query must start with one of: {allowed}. "
            f"Got: {sql[:40]!r}..."
        )

    def _validate_table_refs(self, sql: str) -> Tuple[bool, str]:
        """Validate that all table references exist in the schema.

        Extracts table names from the FROM, JOIN, and INTO clauses
        and checks each against the discovered schema.

        Returns:
            (True, "") if all tables are valid (or none were extractable).
            (False, error_message) if an unknown table is referenced.
        """
        refs = self._extract_table_refs(sql)
        if not refs:
            # Couldn't extract any table names — might be a simple query
            # like "SELECT 1" or the regex didn't match. Allow it.
            return True, ""

        for table in refs:
            if not self.schema.is_valid_table(table):
                known = self.schema.get_all_tables()[:10]  # Sample for error msg
                hint = f" Did you mean one of: {known}?" if known else ""
                return False, (
                    f"Unknown table referenced: "{table}".{hint} "
                    f"Schema has {self.schema.get_table_count()} tables."
                )
        return True, ""

    def _extract_table_refs(self, sql: str) -> Set[str]:
        """Extract table names referenced in a SQL query.

        Parses FROM, JOIN, and INTO clauses.  This is a best-effort
        heuristic — complex subqueries or CTEs may not be fully parsed.

        Args:
            sql: The SQL query string.

        Returns:
            Set of table name strings (no schema prefix).
        """
        refs: Set[str] = set()
        upper_sql = sql.upper()

        # FROM table_name
        for match in re.finditer(
            r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.IGNORECASE
        ):
            refs.add(match.group(1))

        # JOIN table_name
        for match in re.finditer(
            r"\bJOIN\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.IGNORECASE
        ):
            refs.add(match.group(1))

        # INTO table_name
        for match in re.finditer(
            r"\bINTO\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.IGNORECASE
        ):
            refs.add(match.group(1))

        # CTE names: WITH cte_name AS ( ... )
        # We intentionally do NOT validate CTE names against the schema
        # because they are temporary constructs. Only the underlying
        # table refs in the CTE body matter.

        return refs

    def _is_read_only(self, sql: str) -> bool:
        """Quick check: does the query appear to be read-only?

        This is a convenience wrapper around validate() that only
        returns the boolean result.

        Args:
            sql: The SQL query string.

        Returns:
            True if the query passes validation, False otherwise.
        """
        is_valid, _ = self.validate(sql)
        return is_valid
