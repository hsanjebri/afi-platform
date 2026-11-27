"""No module names another module's PostgreSQL schema (static check, no database).

This is a guard with stated limits, not a proof. It reads the source of every module with `ast` and
flags, for a module, any of: a `schema=` keyword whose value is another module's name; a module-level
`SCHEMA = "<literal>"` that is not its own name; a `ForeignKey("<other>.<table>.<col>")` string; an
import of `SCHEMA` from another module's contract; and, inside string literals that read as SQL (they
start with SELECT, INSERT, UPDATE, DELETE, WITH, CREATE, ALTER or DROP), a qualified name of another
schema. Docstrings are skipped and prose is never matched.

What it cannot catch:
- a schema named through a variable or a computed value (`s = "identity"; Table(..., schema=s)`);
- SQL assembled from pieces (f-strings, concatenation, `text()` built at runtime);
- SQL in a literal that does not start with one of the listed keywords;
- SQL in files outside `platform/modules/`;
- any query issued at runtime that reads another schema: a hand-written cross-schema SELECT creates no
  catalogue object for the runtime check to find.
Enforcing this in the database would take one PostgreSQL role per module with grants on its own schema
only, which is out of scope. Residual false positive: a non-docstring literal that starts with an SQL
verb in prose and contains `<other module>.<word>`; reword the literal instead of widening the checker.
"""
import ast
import re
from pathlib import Path

MODULES_DIR = Path(__file__).resolve().parents[2] / "modules"

SQL_START = re.compile(r"(?is)^\s*(select|insert|update|delete|with|create|alter|drop)\b")


def module_names() -> set[str]:
    return {p.name for p in MODULES_DIR.iterdir() if p.is_dir() and not p.name.startswith("_")}


def _call_name(call: ast.Call) -> str | None:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _str_value(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def schema_violations(owner: str, source: str, module_names: set[str]) -> list[str]:
    tree = ast.parse(source)
    others = sorted(module_names - {owner})
    found: list[str] = []

    skip: set[int] = set()  # docstrings and the pieces of f-strings
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and _str_value(node.body[0].value) is not None:
                skip.add(id(node.body[0].value))
        if isinstance(node, ast.JoinedStr):
            skip.update(id(v) for v in ast.walk(node))

    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SCHEMA" for t in stmt.targets):
            value = _str_value(stmt.value)
            if value is not None and value != owner:
                found.append(f"line {stmt.lineno}: SCHEMA = {value!r} is not the module's own schema {owner!r}")

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if (len(parts) == 3 and parts[0] == "modules" and parts[2] == "contract" and parts[1] in others
                    and any(a.name == "SCHEMA" for a in node.names)):
                found.append(f"line {node.lineno}: imports SCHEMA from modules.{parts[1]}.contract")
        elif isinstance(node, ast.Call):
            for kw in node.keywords:
                value = _str_value(kw.value)
                if kw.arg == "schema" and value in others:
                    found.append(f"line {node.lineno}: schema={value!r}")
            if _call_name(node) == "ForeignKey":
                for arg in node.args:
                    value = _str_value(arg)
                    if value is not None and any(value.startswith(f"{o}.") for o in others):
                        found.append(f"line {node.lineno}: ForeignKey({value!r})")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            if SQL_START.match(node.value):
                for other in others:
                    if re.search(rf'(?i)(?<![\w.])"?{re.escape(other)}"?\."?[a-z_][a-z0-9_]*', node.value):
                        found.append(f"line {node.lineno}: SQL names a table of schema {other!r}")
    return found


NAMES = {"audit", "identity", "proc_contracts", "proc_importers", "language"}


def test_checker_flags_cross_schema_access():
    sources = [
        "q = 'SELECT * FROM identity.users'",
        "q = 'select a.x from audit.entries a, identity.users u where a.user_id = u.id'",
        "q = 'INSERT INTO \"identity\".\"users\" VALUES (1)'",
        "Table('x', m, schema='identity')",
        "SCHEMA = 'identity'",
        "Column(ForeignKey('identity.users.id'))",
        "Column(sa.ForeignKey('identity.users.id'))",
        "from modules.identity.contract import SCHEMA",
    ]
    for src in sources:
        assert schema_violations("audit", src, NAMES), src


def test_checker_accepts_own_schema_and_prose():
    sources = [
        "q = 'SELECT * FROM audit.entries'",
        "q = 'INSERT INTO \"audit\".\"entries\" VALUES (1)'",
        "Table('x', m, schema='audit')",
        "SCHEMA = 'audit'",
        "SCHEMA = None",
        "Column(ForeignKey('audit.entries.id'))",
        "Column(sa.ForeignKey('audit.entries.id'))",
        "from modules.audit.contract import SCHEMA",
        "from modules.identity.contract import UserOut",
        "q = 'load AFI files into identity.'",
        "msg = 'Mise à jour de identity. Voir la note.'",
        "task = 'language.detect'",
    ]
    for src in sources:
        assert schema_violations("audit", src, NAMES) == [], src
    docstring = '"""proc_importers public contract: load AFI files into proc_contracts."""'
    assert schema_violations("proc_importers", docstring, NAMES) == []
    prose = 'x = "proc_importers public contract: load AFI files into proc_contracts."'
    assert schema_violations("proc_importers", prose, NAMES) == []
    in_function = 'def f():\n    """Reads identity.users in prose."""\n    return 1\n'
    assert schema_violations("audit", in_function, NAMES) == []


def test_checker_known_limits():
    variable = "s = 'identity'\nTable('x', m, schema=s)\n"
    assert schema_violations("audit", variable, NAMES) == []
    fstring = "t = 'users'\nq = f'SELECT * FROM identity.{t}'\n"
    assert schema_violations("audit", fstring, NAMES) == []


def test_no_module_reads_another_schema():
    names = module_names()
    problems = []
    for owner in sorted(names):
        for path in sorted((MODULES_DIR / owner).rglob("*.py")):
            for v in schema_violations(owner, path.read_text(encoding="utf-8"), names):
                problems.append(f"{path.relative_to(MODULES_DIR)}: {v}")
    assert not problems, "\n".join(problems)


def _assigned_literal(tree: ast.Module, name: str):
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in stmt.targets):
            return stmt.value.value if isinstance(stmt.value, ast.Constant) else "<not a literal>"
    return "<absent>"


def test_every_module_has_one_root_revision():
    for m in sorted(module_names()):
        folder = MODULES_DIR / m / "migrations"
        assert folder.is_dir(), f"{m} has no migrations/ folder"
        roots = []
        for path in sorted(folder.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            schema = _assigned_literal(tree, "SCHEMA")
            assert schema in ("<absent>", m), f"{path.name}: SCHEMA is {schema!r}, expected {m!r}"
            if _assigned_literal(tree, "down_revision") is None:
                roots.append((path, _assigned_literal(tree, "revision")))
        assert len(roots) == 1, f"{m} needs exactly one root revision, found {[p.name for p, _ in roots]}"
        assert roots[0][1] == f"{m}_0001", f"{m}: root revision is {roots[0][1]!r}"
