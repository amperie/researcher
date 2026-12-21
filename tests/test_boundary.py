import ast
from pathlib import Path


def test_domain_packages_absent():
    root = Path(__file__).resolve().parents[1]
    assert not [d for d in (root/"core/plugins").iterdir() if d.is_dir() and d.name!="__pycache__"]
    for folder in ("core","web","navigator","researcher"):
        for path in (root/folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if isinstance(node,ast.ImportFrom) and node.module:
                    assert not (node.module.startswith("core.plugins.") and node.module.count(".")>2), path


def test_example_paths():
    root = Path(__file__).resolve().parents[1]
    for path in (root/"examples").glob("*.json"):
        import json
        spec=json.loads(path.read_bytes())
        for name in spec.get("providers",{}).values():
            assert (path.parent/name).resolve().is_relative_to(root)
