import pytest
import sqlglot
from sqlglot import exp

from database.charts import UnsafeSQLError, ensure_read_only


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; DROP TABLE vendors",
        "SELECT * FROM vendors; SELECT * FROM payments",
        "SELECT 1 /* x */; DROP TABLE vendors",
        "SELECT 1 -- x\n; DELETE FROM vendors",
        "/* SELECT 1 */ DROP TABLE vendors",
        "sElEcT 1; dRoP tAbLe vendors",
        "SELECT 1；DROP TABLE vendors",
        "DROP TABLE vendors",
        "DELETE FROM vendors",
        "UPDATE vendors SET name = 'x'",
        "INSERT INTO vendors (name) VALUES ('x')",
        "TRUNCATE vendors",
        "ALTER TABLE vendors ADD COLUMN x int",
        "CREATE TABLE t (id int)",
        "GRANT ALL ON vendors TO PUBLIC",
        "COPY vendors TO PROGRAM 'cat /etc/passwd'",
        "CALL do_something()",
        "DO $$ BEGIN PERFORM 1; END $$",
        "SELECT pg_sleep(10)",
        "SELECT pg_catalog.pg_sleep(10)",
        "SELECT PG_SLEEP(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_read_binary_file('/etc/passwd')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT lo_export(1, '/tmp/x')",
        "SELECT * FROM dblink('host=x', 'SELECT 1') AS t(a int)",
        "SELECT dblink_exec('host=x', 'DROP TABLE vendors')",
        "SELECT set_config('log_statement', 'all', false)",
        "SELECT current_setting('server_version')",
        "SELECT * FROM vendors WHERE id = (SELECT length(pg_read_file('/etc/passwd')))",
        "SELECT id FROM vendors UNION SELECT usename FROM pg_catalog.pg_user",
        "SELECT id FROM vendors UNION SELECT table_name FROM information_schema.tables",
        "WITH x AS (DELETE FROM vendors RETURNING *) SELECT * FROM x",
        "SELECT * INTO newt FROM vendors",
        "SELECT * FROM secrets",
        "SELECT * FROM vendors WHERE id IN (SELECT id FROM secrets)",
        "SELECT * FROM other.vendors",
        "SELECT * FROM vendors FOR UPDATE",
        "SELECT * FROM vendors FOR SHARE",
        "SELECT pg_\u017fleep(10)",
        "SELECT \u017fet_config('x', 'y', false)",
        "SELECT current_sett\u0131ng('x')",
        "SELECT dbl\u0131nk_exec('x', 'y')",
        "SELECT pg_read_\ufb01le('x')",
        "WITH x AS (DELETE FROM vendors RETURNING id) SELECT 1",
        "WITH t AS (SELECT * FROM secrets) SELECT * FROM t",
        "SELECT * FROM vendors JOIN secrets ON true",
        "SELECT query_to_xml('SELECT * FROM secrets', true, false, '')",
        "SELECT table_to_xml('secrets', true, false, '')",
        "SELECT pg_sleep_for('10 seconds')",
        "SELECT pg_sleep_until('2030-01-01')",
        "SELECT pg_ls_dir('.')",
        "SELECT nextval('s')",
        "SELECT pg_terminate_backend(1)",
        "SELECT pg_advisory_lock(1)",
        "SELECT now()",
        "SELECT CURRENT_DATE",
        "SELECT amount ^ 2 FROM payments",
        "SELECT other.lower(name) FROM vendors",
        "SELECT public.count(*) FROM vendors",
        'SELECT "PG_CATALOG".count(*) FROM vendors',
        "SELECT * FROM vendors CROSS JOIN LATERAL other.lower(name) AS l",
        "SELECT a.b.count(*) FROM vendors",
        "SELECT 'a'.count(*) FROM vendors",
        "SELECT ltrim(name) FROM vendors",
        "SELECT rtrim(name) FROM vendors",
        "SELECT trim(leading from name) FROM vendors",
        "SELECT date_part('year', paid_on) FROM payments",
        'SELECT "LOWER"(name) /* sqlglot.anonymous */ FROM vendors',
        'SELECT pg_catalog."LOWER"(name) FROM vendors',
        "SELECT pg_catalog.ſum(amount) FROM payments",
        "SELECT ARRAY[pg_sleep(1)] FROM vendors",
        "SELECT ('server_version').current_setting FROM vendors",
        "SELECT (0.2).pg_sleep FROM vendors",
        "SELECT (ARRAY[0.2])[1].pg_sleep FROM vendors",
        "SELECT CAST(name AS varchar((0.2).pg_sleep)) FROM vendors",
        "SELECT CAST(name AS pg_catalog.varchar((0.2).pg_sleep)) FROM vendors",
        'SELECT (name)."LOWER" FROM vendors',
        "SELECT s.current_setting FROM vendors, LATERAL LOWER('server_version') AS s",
        "SELECT s.current_setting FROM vendors "
        "JOIN LATERAL pg_catalog.lower('server_version') AS s ON true",
        'WITH Secrets AS (SELECT 1) SELECT * FROM "Secrets"',
        'WITH "Secrets" AS (SELECT 1) SELECT * FROM Secrets',
        "SELECT user FROM vendors",
        "SELECT current_role FROM vendors",
        "SELECT system_user FROM vendors",
        "SELECT name FROM vendors WHERE name = USER",
        "SELECT pg_sleep(1) ~ 'a' FROM vendors",
        'SELECT id = "some"(ARRAY[1]) FROM vendors',
        "SELECT array_contains(ARRAY[1], 1) FROM vendors",
        "SELECT regexp_like(name, 'a') FROM vendors",
        "SELECT \"regexp_like\"(name, 'a') FROM vendors",
        "SELECT array_overlaps(ARRAY[1], ARRAY[2]) FROM vendors",
        "SELECT ROW(pg_sleep(1)) FROM vendors",
        'SELECT "row"(1) FROM vendors',
        "SELECT pg_catalog.row(1) FROM vendors",
        "SELECT * FROM vendors FETCH FIRST 5 ROWS WITH TIES",
        "SELECT * FROM vendors LIMIT 5 WITH TIES",
        "SELECT 'abc",
        "SELECT 1 /* unterminated",
        "",
        "   ",
        "SELEC * FROM vendors",
        "SELECT * FROM (",
    ],
)
def test_rejects_attacks(sql, allowed):
    with pytest.raises(UnsafeSQLError) as error:
        ensure_read_only(sql, allowed)
    assert isinstance(error.value.reason, str) and error.value.reason
    assert "\n" not in error.value.reason and "Traceback" not in error.value.reason
    assert not sql.strip() or sql not in error.value.reason


@pytest.mark.parametrize(
    ("sql", "limit"),
    [
        ("SELECT * FROM vendors", 100),
        ("SELECT * FROM vendors LIMIT 10", 10),
        ("SELECT * FROM vendors LIMIT 0", 0),
        ("SELECT * FROM vendors LIMIT 100", 100),
        ("SELECT * FROM vendors LIMIT 101", 100),
        ("SELECT * FROM vendors LIMIT ALL", 100),
        ("SELECT * FROM vendors LIMIT 1 + 1", 100),
        ("WITH t AS (SELECT * FROM vendors) SELECT * FROM t", 100),
        ("SELECT v.id FROM vendors v JOIN payments p ON p.vendor_id = v.id", 100),
        ("SELECT * FROM public.vendors", 100),
        (
            "SELECT upper(trim(name)), lower(name), length(name), count(*) FROM vendors "
            "GROUP BY 1, 2, 3",
            100,
        ),
        (
            "SELECT date_trunc('month', paid_on), sum(amount), avg(amount), min(amount), "
            "max(amount), round(abs(coalesce(nullif(amount, 0), 1)), 2) FROM payments GROUP BY 1",
            100,
        ),
        (
            "SELECT extract(year FROM paid_on), to_char(paid_on, 'YYYY'), CAST(amount AS int), "
            "amount::int FROM payments",
            100,
        ),
        (
            "SELECT CAST(name AS pg_catalog.text), amount::pg_catalog.int4, "
            "name::pg_catalog.text[], CAST(name AS pg_catalog.varchar(10)), name::public.t "
            "FROM payments",
            100,
        ),
        ("SELECT pg_catalog.count(*), PG_CATALOG.lower(name) FROM vendors", 100),
        ('SELECT pg_catalog."lower"(name), pg_catalog.Lower(name) FROM vendors', 100),
        ("SELECT trim(leading 'x' from name), trim(both from name) FROM vendors", 100),
        ('SELECT name COLLATE "C" FROM vendors WHERE id = ANY(ARRAY[1, 2])', 100),
        (
            "SELECT CASE WHEN amount > 1 THEN 'big' END FROM payments "
            "WHERE amount > 0 AND (id = 1 OR EXISTS (SELECT 1 FROM vendors))",
            100,
        ),
        ("SELECT * FROM vendors FETCH FIRST 10 ROWS ONLY", 10),
        ("SELECT * FROM vendors FETCH FIRST ROW ONLY", 1),
        ("SELECT * FROM vendors FETCH FIRST 1000 ROWS ONLY", 100),
        ("SELECT * FROM vendors FETCH FIRST (1 + 1) ROWS ONLY", 100),
        ("SELECT * FROM vendors OFFSET 5 ROWS FETCH NEXT 3 ROWS ONLY", 3),
        ("SELECT * FROM vendors FETCH FIRST 5 PERCENT ROWS ONLY", 100),
        ("SELECT * FROM vendors FETCH FIRST 1000 PERCENT ROWS ONLY", 100),
        (
            "SELECT name ~ 'a', name ~* 'a', name -> 'k', name ->> 'k', name #> '{a}', "
            "name #>> '{a}' FROM vendors",
            100,
        ),
        (
            "SELECT name @> 'a', name <@ 'a', name && 'a', name ? 'a', name @? '$', "
            "name #- '{a}', name @@ 'a' FROM vendors",
            100,
        ),
        (
            "SELECT lower(name) ~ 'a', coalesce(name, 'x') -> 'k', lower(name) @@ 'a' FROM vendors",
            100,
        ),
        ("SELECT id FROM vendors WHERE id = ALL(ARRAY[1]) AND id = SOME(ARRAY[1])", 100),
        ("SELECT ROW(1, 2) FROM vendors", 100),
        ("SELECT ROW(name, id) = ROW('a', 1) FROM vendors", 100),
        ("WITH T AS (SELECT * FROM PUBLIC.Vendors) SELECT * FROM t", 100),
        ('SELECT (name).lower, (name)."lower", (v).* FROM vendors v', 100),
        ('SELECT "user", v.user, v.current_role FROM vendors v', 100),
        ("SELECT t.x FROM vendors, LATERAL (SELECT lower(name) AS x) AS t", 100),
        # A word before an opening parenthesis that calls no function.
        (
            "SELECT id FROM vendors WHERE id IN (1, 2) "
            "AND id NOT IN (SELECT vendor_id FROM payments)",
            100,
        ),
        ("SELECT t.a FROM (VALUES (1, 'a'), (2, 'b')) AS t(a, b)", 100),
        ("SELECT s.x FROM (SELECT id AS x FROM vendors) AS s", 100),
        ("SELECT ARRAY(SELECT id FROM payments) FROM vendors", 100),
        (
            "SELECT CAST(amount AS numeric(10, 2)), name::varchar(10), "
            "CAST(name AS varbit(3)) FROM payments",
            100,
        ),
        ("SELECT CASE (id) WHEN 1 THEN 'a' END FROM vendors", 100),
        (
            "SELECT sum(amount) OVER (PARTITION BY vendor_id ORDER BY paid_on), "
            "count(*) FILTER (WHERE amount > 0) OVER () FROM payments",
            100,
        ),
        ("WITH t(a) AS (SELECT id FROM vendors), u(b) AS (SELECT a FROM t) SELECT b FROM u", 100),
        (
            "SELECT t.a FROM vendors t(a, b) "
            "JOIN (SELECT vendor_id FROM payments) AS p(v) ON p.v = t.a",
            100,
        ),
        ("SELECT * FROM vendors JOIN (payments JOIN vendors AS v2 USING (id)) ON true", 100),
        ("SELECT count(DISTINCT vendor_id), count(DISTINCT (vendor_id)) FROM payments", 100),
    ],
)
def test_valid_queries(sql, limit, allowed):
    out = ensure_read_only(sql, allowed, 100)
    assert ensure_read_only(out, allowed, 100) == out
    assert _row_limit(sqlglot.parse_one(out, read="postgres")) == limit


def _row_limit(tree):
    node = tree.args["limit"]
    count = node.args.get("count") if isinstance(node, exp.Fetch) else node.expression
    return 1 if count is None else int(count.this)


def test_derived_table_comes_back_as_written(allowed):
    sql = "SELECT s.x FROM (SELECT id AS x FROM vendors) AS s"
    assert ensure_read_only(sql, allowed, 100) == f"{sql} LIMIT 100"


def test_reason_never_names_the_input(allowed):
    for sql in ("SELECT * FROM secrets_x7q", "SELECT zz_fn_x7q(1) FROM vendors"):
        with pytest.raises(UnsafeSQLError) as error:
            ensure_read_only(sql, allowed)
        assert "x7q" not in error.value.reason


@pytest.mark.parametrize(
    "call",
    [
        # Each comes back as another node: JSON_VALUE, SCOPE_RESOLUTION, `id % 2`,
        # `'a' LIKE name`, `'a' GLOB name`, `name COLLATE 'C'` or one LOWER(HEX(id)).
        "json_value(name, 'a')",
        "scope_resolution(name)",
        "mod(id, 2)",
        "like(name, 'a')",
        "glob(name, 'a')",
        "collate(name, 'C')",
        "lower(hex(id))",
        "lower(to_hex(id))",
        "lower_hex(id)",
        "\"json_value\"(name, 'a')",
        '"scope_resolution"(name)',
        '"mod"(id, 2)',
        "\"like\"(name, 'a')",
        "\"glob\"(name, 'a')",
        "\"collate\"(name, 'C')",
        'lower("hex"(id))',
        'lower("to_hex"(id))',
        '"lower_hex"(id)',
        "U&\"json_value\"(name, 'a')",
        "U&\"\\006Ason_value\"(name, 'a')",
        "U&\"!006Ason_value\" UESCAPE '!'(name, 'a')",
        '"array"(1)',
        '"exists"(1)',
        # A quoted name keeps its case, so these name no listed function.
        '"LOWER"(name)',
        '"COUNT"(*)',
        "pg_catalog.json_value(name, 'a')",
        "pg_catalog.scope_resolution(name)",
        "pg_catalog.mod(id, 2)",
        "pg_catalog.like(name, 'a')",
        "pg_catalog.glob(name, 'a')",
        "pg_catalog.collate(name, 'C')",
        "lower(pg_catalog.hex(id))",
        "lower(pg_catalog.to_hex(id))",
        "pg_catalog.lower_hex(id)",
        "name -> pg_sleep(1)",
        "pg_sleep(1) -> 0",
        "pg_sleep(1) ->> 0",
    ],
)
def test_refuses_each_unlisted_name_written_as_a_call(call, allowed):
    with pytest.raises(UnsafeSQLError) as error:
        ensure_read_only(f"SELECT {call} FROM vendors", allowed)
    assert error.value.reason == "This function is not allowed."


@pytest.mark.parametrize(
    "operation",
    [
        "name -> 0",
        "name ->> 0",
        "name -> 0 -> 1",
        "name -> -1",
        "name ->> -1",
        "name #> '{a,0}'",
        "name #>> '{a,0}'",
    ],
)
def test_json_array_index_comes_back_as_an_operator(operation, allowed):
    assert ensure_read_only(f"SELECT {operation} FROM vendors", allowed, 100) == (
        f"SELECT {operation} FROM vendors LIMIT 100"
    )


def test_parse_failure_keeps_no_parse_error(allowed):
    with pytest.raises(UnsafeSQLError) as error:
        ensure_read_only("SELEC * FROM vendors", allowed)
    assert error.value.reason == "The query could not be safely parsed."
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        (
            "SELECT query_to_xml('SELECT * FROM secrets', true, false, '') FROM secrets",
            "This table is not allowed.",
        ),
        ("SELECT * FROM secrets FETCH FIRST 1 ROWS WITH TIES", "This table is not allowed."),
        ("SELECT id FROM vendors EXCEPT SELECT id FROM secrets", "This table is not allowed."),
        (
            "SELECT id FROM vendors INTERSECT SELECT pg_sleep(1) FROM payments",
            "This function is not allowed.",
        ),
        (
            "SELECT pg_sleep(1) FROM vendors FETCH FIRST 1 ROWS WITH TIES",
            "This function is not allowed.",
        ),
    ],
)
def test_checks_run_in_contract_order(sql, reason, allowed):
    with pytest.raises(UnsafeSQLError) as error:
        ensure_read_only(sql, allowed)
    assert error.value.reason == reason


@pytest.mark.parametrize(
    "generated",
    [
        "SELECT query_to_xml('q', true, false, '') FROM vendors LIMIT 1",
        "SELECT * FROM vendors LIMIT 1000",
    ],
)
def test_returned_sql_is_checked_again(allowed, monkeypatch, generated):
    monkeypatch.setattr(exp.Expression, "sql", lambda *args, **kwargs: generated)
    with pytest.raises(UnsafeSQLError):
        ensure_read_only("SELECT * FROM vendors", allowed, 100)


@pytest.mark.parametrize(
    ("sql", "limit"),
    [
        ("SELECT id FROM vendors UNION SELECT id FROM payments", 100),
        ("SELECT id FROM vendors UNION SELECT id FROM payments LIMIT 10", 10),
        ("SELECT id FROM vendors UNION SELECT id FROM payments LIMIT 1000", 100),
        ("SELECT id FROM vendors INTERSECT SELECT id FROM payments", 100),
        ("SELECT id FROM vendors INTERSECT ALL SELECT id FROM payments LIMIT 10", 10),
        ("SELECT id FROM vendors EXCEPT SELECT id FROM payments LIMIT 1000", 100),
        (
            "WITH t AS (SELECT id FROM vendors) SELECT id FROM t EXCEPT SELECT id FROM payments",
            100,
        ),
    ],
)
def test_set_operation_limit_is_on_the_root(sql, limit, allowed):
    out = ensure_read_only(sql, allowed, 100)
    assert ensure_read_only(out, allowed, 100) == out
    tree = sqlglot.parse_one(out, read="postgres")
    assert type(tree) is type(sqlglot.parse_one(sql, read="postgres"))
    assert int(tree.args["limit"].expression.this) == limit
    assert not list(tree.this.find_all(exp.Limit))
    assert not list(tree.expression.find_all(exp.Limit))


def test_default_limit(allowed):
    tree = sqlglot.parse_one(ensure_read_only("SELECT * FROM vendors", allowed), read="postgres")
    assert int(tree.args["limit"].expression.this) == 500


@pytest.mark.parametrize("max_rows", [0, -1, True, "100"])
def test_rejects_invalid_max_rows(allowed, max_rows):
    with pytest.raises(ValueError, match="max_rows"):
        ensure_read_only("SELECT 1", allowed, max_rows)


@pytest.mark.parametrize("allowed_tables", [{"vendors"}, frozenset({""}), frozenset({1})])
def test_rejects_invalid_allowed_tables(allowed_tables):
    with pytest.raises(ValueError, match="allowed_tables"):
        ensure_read_only("SELECT 1", allowed_tables)


def test_cte_checks_underlying_tables(allowed):
    tree = sqlglot.parse_one(
        ensure_read_only("WITH t AS (SELECT * FROM vendors) SELECT * FROM t", allowed),
        read="postgres",
    )
    assert {table.name for table in tree.find_all(exp.Table)} == {"vendors", "t"}
