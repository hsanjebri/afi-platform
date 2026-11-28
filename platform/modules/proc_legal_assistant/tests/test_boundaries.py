import ast
from pathlib import Path

from modules import proc_legal_assistant as pkg

PACKAGE = Path(pkg.__file__).parent
ALLOWED_CALLS = {
    "select_procedure", "route_committee", "CommitteeCase", "citation_state", "get_catalogue", "get_deadline",
    "get_article", "list_texts", "search", "normalize_article_key", "get_tender", "tender_risk", "j120_milestones",
    "legal_offer_validity", "run", "current_user",
}
FORBIDDEN = {"confirm_rule", "repair_confirmation_audit", "import_source"}
CONTRACT_MODULES = ("proc_rules", "proc_legal", "proc_contracts", "proc_or", "agent", "identity")


def _sources():
    return [(p, ast.parse(p.read_text(encoding="utf-8"))) for p in PACKAGE.glob("*.py")]


def test_module_calls_only_read_functions():
    imported: set[str] = set()
    for path, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("modules."):
                parts = node.module.split(".")
                if parts[1] in CONTRACT_MODULES:
                    names = {alias.name for alias in node.names}
                    assert parts[-1] == "contract" or names == {"contract"}, (path.name, node.module)
                    imported |= names
            if isinstance(node, ast.Attribute):
                assert node.attr not in FORBIDDEN, (path.name, node.attr)
            if isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN, (path.name, node.id)
    assert not imported & FORBIDDEN
    # what a module imports from another module's contract is data or a read function
    assert not [name for name in imported if name.islower() and name not in ALLOWED_CALLS and name != "contract"]


def test_no_model_text_field():
    """`.text` of an agent reply is never read: the only reply attributes used are outcome and route."""
    for path, tree in _sources():
        if path.name in ("texts.py",):
            continue
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                    and node.id in {"reply", "agent_reply", "answer_reply"}):
                parent = parents[node]
                assert isinstance(parent, ast.Attribute) and parent.attr in {"outcome", "route"}, path.name
    service = ast.parse((PACKAGE / "service.py").read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(service) if isinstance(n, ast.Name) and n.id == "AgentReply"]
    # the only `.text` reads in the service are the catalogue's note texts, indexed by language
    parents = {child: node for node in ast.walk(service) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(service):
        if isinstance(node, ast.Attribute) and node.attr == "text":
            assert isinstance(parents[node], ast.Subscript) and ast.unparse(node).startswith("notes_module.BY_ID")
