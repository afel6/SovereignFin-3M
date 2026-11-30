"""Extra read-only checks for PostgreSQL queries."""

import string

import sqlglot
from sqlglot import exp
from sqlglot.dialects.postgres import Postgres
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

# Words written like a call that call no function: `x = ALL(...)` and `x = SOME(...)` compare
# with each element, and `ROW(...)` builds a row. PostgreSQL reads them as words only unquoted.
_SYNTAX_WORDS = frozenset({TokenType.ALL, TokenType.ANY, TokenType.SOME, TokenType.ROW})

# Words the parser reads like a call's name that PostgreSQL reads as syntax when unquoted:
# the ones above, `EXISTS (SELECT ...)`, `ARRAY(SELECT ...)` and `CASE (x) WHEN ...`.
_SYNTAX_CALL_WORDS = _SYNTAX_WORDS | {TokenType.EXISTS, TokenType.ARRAY, TokenType.CASE}

# The tokens a JSON path operand is written as after its operator: an array index or a key.
_PATH_STEP_TOKENS = frozenset({TokenType.NUMBER, TokenType.STRING})

# Reserved words that PostgreSQL reads as a call of a session-information function.
_VALUE_FUNCTIONS = frozenset(
    {
        "current_catalog",
        "current_date",
        "current_role",
        "current_schema",
        "current_time",
        "current_timestamp",
        "current_user",
        "localtime",
        "localtimestamp",
        "session_user",
        "system_user",
        "user",
    }
)

# The characters a PostgreSQL operator name is made of.
_OPERATOR_CHARACTERS = frozenset("+-*/<>=~!@#%^&|`?")

_FUNCTION_SCHEMA = "pg_catalog"

_ASCII_FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)

_PAREN_DEPTH = {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}

# Where a call's opening parenthesis sits among its tokens: `name (` and `prefix . name (`.
_CALL_PAREN = 1
_PREFIXED_CALL_PAREN = 3


class UnsafeSQLError(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class _CallReader(Postgres.Parser):
    """The PostgreSQL parser, keeping the name token of each call the query writes.

    A name counts when the parser reads a function from it and its opening parenthesis comes
    next, whatever node the function becomes: `mod(a, b)` becomes `a % b` and `lower(hex(x))`
    one LOWER node, yet `mod` and `hex` are kept. A type modifier such as `numeric(10, 2)`,
    a column list such as `AS t(a, b)` and keywords such as `IN (` are no function to the parser.
    """

    def reset(self) -> None:
        super().reset()
        # Each call as (name token, written after a dot).
        self.calls: tuple[tuple[Token, bool], ...] = ()

    def _parse_function_call(self, *args: object, **kwargs: object) -> exp.Expression | None:
        name, prefixed = self._curr, self._prev.token_type == TokenType.DOT
        opens = self._next.token_type == TokenType.L_PAREN
        node = super()._parse_function_call(*args, **kwargs)
        # A call read on a path the parser later leaves still counts, so this can only refuse
        # more; drop such calls on _retreat if that ever refuses a query worth passing.
        if node is not None and opens:
            self.calls = (*self.calls, (name, prefixed))
        return node


def _fold(name: str) -> str:
    """An unquoted name as PostgreSQL reads it: ASCII letters fold to lower case, nothing else."""
    return name.translate(_ASCII_FOLD)


def _prefixed(node: exp.Func) -> bool:
    parent = node.parent
    return isinstance(parent, exp.Dot) and parent.expression is node


def _schema_allowed(node: exp.Func) -> bool:
    if not _prefixed(node):
        return True
    prefix = node.parent.this
    if not isinstance(prefix, exp.Identifier):
        return False
    name = prefix.name if prefix.quoted else _fold(prefix.name)
    return name == _FUNCTION_SCHEMA


def _closes_at_end(tokens: list[Token], start: int) -> bool:
    depth = 0
    for index in range(start, len(tokens)):
        depth += _PAREN_DEPTH.get(tokens[index].token_type, 0)
        if depth == 0:
            return index == len(tokens) - 1
    return False


def _sql(node: exp.Expression) -> str:
    return node.sql(dialect="postgres", comments=False)


def _call_name(node: exp.Func) -> Token | None:
    """The name token of the call that the SQL the guard returns writes for the node.

    None unless the node is written as one call, `name(...)` or `prefix.name(...)`,
    so an operator such as `lower(x) ~ 'a'` is never read as its left operand.
    """
    prefixed = _prefixed(node)
    written = node.parent if prefixed else node
    tokens = sqlglot.tokenize(_sql(written), read="postgres")
    call = _PREFIXED_CALL_PAREN if prefixed else _CALL_PAREN
    if len(tokens) <= call or tokens[call].token_type != TokenType.L_PAREN:
        return None
    if not _closes_at_end(tokens, call):
        return None
    return tokens[call - 1]


def _read_name(token: Token) -> str:
    """The name as PostgreSQL reads it: quoted keeps its case, unquoted folds ASCII letters only."""
    return token.text if token.token_type == TokenType.IDENTIFIER else _fold(token.text)


def _operands(node: exp.Func) -> tuple[object, object]:
    if isinstance(node, exp.MatchAgainst) and len(node.expressions) == 1:
        return node.expressions[0], node.this
    return node.this, node.args.get("expression")


def _is_operator(text: str) -> bool:
    return (
        bool(text) and set(text) <= _OPERATOR_CHARACTERS and "--" not in text and "/*" not in text
    )


def _path_steps(text: str) -> bool:
    """True when the text is `<operator> <step>` pairs only, such as ` -> 0` or ` -> 'a'`.

    A JSON path operand is written as its steps, an array index bare and a key quoted, so its
    own SQL (`'0'`) is not what the operator's text ends with.
    """
    tokens = sqlglot.tokenize(text, read="postgres")
    return (
        bool(tokens)
        and len(tokens) % 2 == 0
        and all(
            _is_operator(operator.text) and step.token_type in _PATH_STEP_TOKENS
            for operator, step in zip(tokens[::2], tokens[1::2], strict=True)
        )
    )


def _written_as_operator(node: exp.Func) -> bool:
    """True when the returned SQL writes the node as `left <operator> right`: no function call."""
    left, right = _operands(node)
    if not (isinstance(left, exp.Expression) and isinstance(right, exp.Expression)):
        return False
    text, head = _sql(node), _sql(left)
    if isinstance(right, exp.JSONPath):
        return text.startswith(head) and _path_steps(text[len(head) :])
    tail = _sql(right)
    if len(text) <= len(head) + len(tail) or not (text.startswith(head) and text.endswith(tail)):
        return False
    return _is_operator(text[len(head) : len(text) - len(tail)].strip())


def _typed_as_call(node: exp.Func) -> bool:
    """True when the query wrote the node as `name(...)`: the parser keeps the name's position."""
    return "start" in node.meta


def _function_allowed(node: exp.Func) -> bool:
    if isinstance(node, _SYNTAX) or (
        isinstance(node, exp.If) and isinstance(node.parent, exp.Case)
    ):
        return True
    name = _call_name(node)
    if name is None:
        return not _typed_as_call(node) and _written_as_operator(node)
    if name.token_type in _SYNTAX_WORDS and not _prefixed(node):
        return True
    return _read_name(name) in ALLOWED_FUNCTIONS and _schema_allowed(node)


def _as_postgres_reads(tree: exp.Expression) -> exp.Expression:
    """A copy whose unquoted names are folded the way PostgreSQL folds them (ASCII letters only)."""
    folded = tree.copy()
    for ident in folded.find_all(exp.Identifier):
        if not ident.quoted:
            ident.set("this", _fold(ident.name))
    return folded


def _field_allowed(dot: exp.Dot) -> bool:
    """`(expr).name` runs name(expr) when expr has no field of that name, so name must be listed.

    A dot in a type's own name, such as `pg_catalog.text` in a cast, names a schema and calls
    nothing; a dot in a type modifier is checked like any other.
    """
    if isinstance(dot.find_ancestor(exp.DataType, exp.DataTypeParam), exp.DataType):
        return True
    field = dot.expression
    if isinstance(field, (exp.Func, exp.Star)):
        return True
    return isinstance(field, exp.Identifier) and field.name in ALLOWED_FUNCTIONS


def _is_value_function(column: exp.Column) -> bool:
    """A bare unquoted `user` or `current_role` calls a function, whatever the tables hold."""
    ident = column.this
    return (
        not column.table
        and isinstance(ident, exp.Identifier)
        and not ident.quoted
        and ident.name in _VALUE_FUNCTIONS
    )


def _check_tables(folded: exp.Expression, allowed_tables: frozenset[str]) -> None:
    for scope in traverse_scope(folded):
        for source in scope.sources.values():
            if isinstance(source, exp.Table) and (
                source.catalog
                or (source.db and source.db != "public")
                or source.name not in allowed_tables
            ):
                raise UnsafeSQLError("This table is not allowed.")
    # A function in FROM is no table, and `alias.name` over it runs name(alias).
    if any(not isinstance(item.this, exp.Subquery) for item in folded.find_all(exp.Lateral)):
        raise UnsafeSQLError("This table is not allowed.")


def _call_allowed(name: Token, prefixed: bool) -> bool:
    """A call the query writes: a listed name, or a syntax word written unquoted and bare."""
    if name.token_type in _SYNTAX_CALL_WORDS and not prefixed:
        return True
    return _read_name(name) in ALLOWED_FUNCTIONS


def _check_functions(
    tree: exp.Expression, folded: exp.Expression, calls: tuple[tuple[Token, bool], ...]
) -> None:
    if (
        any(not _call_allowed(name, prefixed) for name, prefixed in calls)
        or any(not _field_allowed(dot) for dot in folded.find_all(exp.Dot))
        or any(_is_value_function(column) for column in folded.find_all(exp.Column))
        or any(not _function_allowed(node) for node in tree.find_all(exp.Func))
    ):
        raise UnsafeSQLError("This function is not allowed.")


def _check_tree(
    tree: exp.Expression, allowed_tables: frozenset[str], calls: tuple[tuple[Token, bool], ...]
) -> None:
    # UNION, INTERSECT and EXCEPT combine SELECT queries into one.
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise UnsafeSQLError("Only one SELECT query is allowed.")
    forbidden = (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock)
    if any(isinstance(node, forbidden) for node in tree.walk()):
        raise UnsafeSQLError("Only read-only queries are allowed.")
    folded = _as_postgres_reads(tree)
    _check_tables(folded, allowed_tables)
    _check_functions(tree, folded, calls)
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
    dialect = Postgres()
    reader = _CallReader(dialect=dialect)
    statements = reader.parse(dialect.tokenize(sql), sql)
    if len(statements) != 1 or statements[0] is None:
        raise UnsafeSQLError("Only one SELECT query is allowed.")
    _check_tree(statements[0], allowed_tables, reader.calls)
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
    except Exception:
        # The parser's message quotes the query, so it is not chained.
        raise UnsafeSQLError("The query could not be safely parsed.") from None
