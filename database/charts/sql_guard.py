"""Extra read-only checks for PostgreSQL queries."""

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.tokens import Token, TokenType

# The functions a chart query may call, by the name the returned SQL gives them.
ALLOWED_FUNCTIONS = frozenset(
    {
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "round",
        "abs",
        "coalesce",
        "nullif",
        "lower",
        "upper",
        "trim",
        "length",
        "date_trunc",
        "extract",
        "to_char",
        "cast",
    }
)

# SQL syntax that sqlglot models as functions; none of it calls a function.
_SYNTAX = (exp.And, exp.Or, exp.Case, exp.Exists, exp.Collate, exp.Array)

_FUNCTION_SCHEMA = "pg_catalog"

_PAREN_DEPTH = {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}


class UnsafeSQLError(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _prefixed(node: exp.Func) -> bool:
    parent = node.parent
    return isinstance(parent, exp.Dot) and parent.expression is node


def _schema_allowed(node: exp.Func) -> bool:
    if not _prefixed(node):
        return True
    prefix = node.parent.this
    if not isinstance(prefix, exp.Identifier):
        return False
    name = prefix.name if prefix.quoted else prefix.name.lower()
    return name == _FUNCTION_SCHEMA


def _closes_at_end(tokens: list[Token], start: int) -> bool:
    depth = 0
    for index in range(start, len(tokens)):
        depth += _PAREN_DEPTH.get(tokens[index].token_type, 0)
        if depth == 0:
            return index == len(tokens) - 1
    return False


def _written_name(node: exp.Func) -> str | None:
    """The name the call has in the SQL the guard returns, as PostgreSQL reads it.

    None unless the node is written as one call, `name(...)` or `prefix.name(...)`,
    so an operator such as `lower(x) ~ 'a'` is never read as its left operand. A quoted
    name keeps its case; an unquoted one folds ASCII letters only.
    """
    written = node.parent if _prefixed(node) else node
    tokens = sqlglot.tokenize(written.sql(dialect="postgres", comments=False), read="postgres")
    call = 3 if _prefixed(node) else 1
    if len(tokens) <= call or tokens[call].token_type != TokenType.L_PAREN:
        return None
    if not _closes_at_end(tokens, call):
        return None
    name = tokens[call - 1]
    if name.token_type == TokenType.IDENTIFIER:
        return name.text
    return name.text.lower() if name.text.isascii() else None


def _function_allowed(node: exp.Func) -> bool:
    if isinstance(node, _SYNTAX) or (
        isinstance(node, exp.If) and isinstance(node.parent, exp.Case)
    ):
        return True
    return _written_name(node) in ALLOWED_FUNCTIONS and _schema_allowed(node)


def _check_tree(tree: exp.Expression, allowed_tables: frozenset[str]) -> None:
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise UnsafeSQLError("Only one SELECT query is allowed.")
    forbidden = (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock)
    if any(isinstance(node, forbidden) for node in tree.walk()):
        raise UnsafeSQLError("Only read-only queries are allowed.")
    for scope in traverse_scope(tree):
        for source in scope.sources.values():
            if isinstance(source, exp.Table) and (
                source.catalog
                or (source.db and source.db != "public")
                or source.name not in allowed_tables
            ):
                raise UnsafeSQLError("This table is not allowed.")
    if any(not _function_allowed(node) for node in tree.find_all(exp.Func)):
        raise UnsafeSQLError("This function is not allowed.")
    if any(options.args.get("with_ties") for options in tree.find_all(exp.LimitOptions)):
        raise UnsafeSQLError("Row limits with ties are not allowed.")


def _row_count(tree: exp.Expression) -> int | None:
    """The literal row count of the query's own LIMIT or FETCH FIRST, else None."""
    node = tree.args.get("limit")
    if node is None:
        return None
    options = node.args.get("limit_options")
    if options is not None and options.args.get("percent"):
        return None
    if isinstance(node, exp.Fetch):
        count = node.args.get("count")
        if count is None:
            return 1
    else:
        count = node.expression
    if isinstance(count, exp.Literal) and count.is_int:
        return int(count.this)
    return None


def _checked(sql: str, allowed_tables: frozenset[str]) -> exp.Expression:
    statements = sqlglot.parse(sql, read="postgres")
    if len(statements) != 1 or statements[0] is None:
        raise UnsafeSQLError("Only one SELECT query is allowed.")
    _check_tree(statements[0], allowed_tables)
    return statements[0]


def ensure_read_only(sql: str, allowed_tables: frozenset[str], max_rows: int = 500) -> str:
    """Allow listed tables unqualified or in the public schema only."""
    if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows < 1:
        raise ValueError("max_rows must be a positive integer.")
    if not isinstance(allowed_tables, frozenset) or not all(
        isinstance(table, str) and table for table in allowed_tables
    ):
        raise ValueError("allowed_tables must be a frozenset of non-empty table names.")
    try:
        tree = _checked(sql, allowed_tables)
        rows = _row_count(tree)
        if rows is None or rows > max_rows:
            tree = tree.limit(max_rows, copy=False)
        out = tree.sql(dialect="postgres")
        rows = _row_count(_checked(out, allowed_tables))
        if rows is None or rows > max_rows:
            raise UnsafeSQLError("The row limit could not be applied.")
        return out
    except UnsafeSQLError:
        raise
    except Exception as exc:
        raise UnsafeSQLError("The query could not be safely parsed.") from exc
