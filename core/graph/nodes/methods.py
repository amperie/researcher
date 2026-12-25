"""Generate one class from independently checked method bodies."""
import ast
import builtins
import inspect
import json
import logging
import symtable
from textwrap import indent

from langchain_core.messages import HumanMessage, SystemMessage

from .code_safety import extract_python_source, validate_python_source

log = logging.getLogger(__name__)
COMPACT = ("Make code as compact as possible without sacrificing correctness. "
           "No prose, markdown, docstrings, repeated setup, stubs or unnecessary abstractions.")


def _signature(text):
    tree = ast.parse(f"def {text}: pass")
    fn, = tree.body
    args = fn.args
    if (not isinstance(fn, ast.FunctionDef) or fn.name.startswith("__") or fn.decorator_list
            or fn.returns or args.defaults or args.vararg or args.kwarg or args.kwonlyargs
            or args.posonlyargs or any(a.annotation for a in args.args)
            or not args.args or args.args[0].arg != "self" or len(fn.body) != 1
            or not isinstance(fn.body[0], ast.Pass)):
        raise ValueError("Use simple instance method signatures with self first")
    return fn.name, inspect.Signature([inspect.Parameter(a.arg, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                                       for a in args.args[1:]])


def _interfaces(specs, entry):
    if not isinstance(specs, list) or not 2 <= len(specs) <= 16:
        raise ValueError("Expected 2 to 16 methods")
    signatures = {}
    for spec in specs:
        name, signature = _signature(spec["signature"])
        if name in signatures or not spec["contract"].strip():
            raise ValueError("Missing contract or duplicate method")
        signatures[name] = signature
    name, signature = _signature(entry)
    if signatures.get(name) != signature or list(signatures)[-1] != name:
        raise ValueError(f"Required entry point: {entry}")
    return signatures


def _check(code, name, signatures, header):
    node, = ast.parse(code).body
    if not isinstance(node, ast.FunctionDef) or node.decorator_list or node.returns:
        raise ValueError("Return exactly one undecorated method")
    if _signature(f"{node.name}({ast.unparse(node.args)})") != (name, signatures[name]):
        raise ValueError(f"Wrong signature for {name}")
    compile(code, "<method>", "exec")
    if not any(isinstance(item, (ast.Return, ast.Assign, ast.Expr, ast.AugAssign, ast.With, ast.For, ast.If, ast.Try))
               and not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))
               for item in node.body):
        raise ValueError("Empty method or stub")
    for call in ast.walk(node):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and (
                isinstance(call.func.value, ast.Name) and call.func.value.id == "self"):
            target = call.func.attr
            if target not in signatures:
                raise ValueError(f"Unknown helper {target}")
            if not any(isinstance(a, ast.Starred) for a in call.args) and all(k.arg for k in call.keywords):
                try:
                    signatures[target].bind(*call.args, **{k.arg: k.value for k in call.keywords})
                except TypeError as exc:
                    raise ValueError(
                        f"{name} line {call.lineno}: expected self.{target}{signatures[target]}, "
                        f"got {ast.unparse(call)}: {exc}"
                    ) from exc
    table = symtable.symtable(header + "\n" + code, "<method>", "exec")
    allowed = set(dir(builtins)) | set(table.get_identifiers())
    pending = table.get_children()
    while pending:
        child = pending.pop()
        pending.extend(child.get_children())
        for symbol in child.get_symbols():
            if symbol.is_global() and symbol.is_referenced() and symbol.get_name() not in allowed:
                raise ValueError(f"Undefined name {symbol.get_name()}")


def generate(llm, context, name, config, progress):
    header = config["imports"]
    entry = config["entry"]
    system = config["instructions"] + " " + COMPACT
    def ask(task):
        return llm.invoke([SystemMessage(content=system), HumanMessage(
            content=f"{context}\nProvided imports:\n{header}\n{task}")]).content

    def retry(key, fn):
        failure = progress.get("failure", "")
        for attempt in range(config.get("method_retries", 2) + 1):
            try:
                value = fn(failure)
                progress.pop("failure", None)
                return value
            except Exception as exc:
                failure = f"{key}: {type(exc).__name__}: {exc}"[:600]
                progress["failure"] = failure
                log.warning("Method generation attempt %d failed: %s", attempt + 1, failure)
        raise ValueError(failure)

    def outline(error):
        raw = ask(
            f"Translate the existing plan into Python interfaces only. Preserve the algorithm. "
            f"Return a JSON array of 3-12 objects with signature (e.g. helper(self, x)) and contract "
            f"(concise exact input/output types, tensor shapes, shared keys and callers). "
            f"Include {entry} last. No def prefix, annotations, defaults or variadic arguments. "
            f"Split expensive operations into small methods. No code. {error}")
        specs = json.loads(raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```"))
        _interfaces(specs, entry)
        return specs

    if "interfaces" not in progress:
        progress["interfaces"] = retry("interfaces", outline)
    specs = progress["interfaces"]
    signatures = _interfaces(specs, entry)
    parts = progress.setdefault("methods", {})
    for index, key in enumerate(signatures, 1):
        if key in parts:
            _check(parts[key], key, signatures, header)
            continue
        log.info("Generating method %d/%d: %s", index, len(specs), key)
        def method(error, index=index, key=key):
            helpers = ""
            if index == len(specs):
                helpers = "Validated helper return expressions: " + str({
                    k: [ast.unparse(n)[:250] for n in ast.walk(ast.parse(v)) if isinstance(n, ast.Return)][:4]
                    for k, v in parts.items()})
            code = extract_python_source(ask(
                f"Fixed interfaces: {json.dumps(specs)}\nWrite ONLY def {specs[index-1]['signature']}: "
                f"and its body, starting at column zero. No class or top-level imports. "
                f"Call helpers via self. Use only declared helpers and contracts. {helpers} {error}"))
            _check(code, key, signatures, header)
            if index == len(specs):
                sources = {**parts, key: code}
                reached, pending = set(), [key]
                while pending:
                    current = pending.pop()
                    if current in reached:
                        continue
                    reached.add(current)
                    pending.extend(n.attr for n in ast.walk(ast.parse(sources[current]))
                                   if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                                   and n.value.id == "self" and n.attr in signatures)
                if missing := signatures.keys() - reached:
                    raise ValueError(f"Connect unused methods to the entry point: {sorted(missing)}")
            return code
        parts[key] = retry(key, method)
    body = "\n\n".join(indent(parts[key], "    ") for key in signatures)
    code = f"{header}\n\nclass {name}({config['base']}):\n{body}\n"
    validate_python_source(code, name)
    compile(code, "<assembled>", "exec")
    return code


def repair_method(llm, source, error, specs, config):
    """Replace only the deepest candidate frame named by a contract failure."""
    import re
    signatures = _interfaces(specs, config["entry"])
    cls, = [n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)]
    frames = re.findall(r'File "[^"]*candidate\.py", line (\d+)', error)
    line = int(frames[-1]) if frames else -1
    node = next((n for n in cls.body if n.lineno <= line <= n.end_lineno), None)
    name = node.name if node else _signature(config["entry"])[0]
    lines = source.splitlines(keepends=True)
    node = next(n for n in cls.body if n.name == name)
    log.info("Repairing only %s after contract failure", name)
    reply = llm.invoke([SystemMessage(content=config["instructions"] + " " + COMPACT),
        HumanMessage(content=f"Repair only {name}. Return its def at column zero, same signature. "
                     f"Contracts: {json.dumps(specs)}\nFailure: {error}\nSource:\n{source}")])
    code = extract_python_source(reply.content)
    _check(code, name, signatures, config["imports"])
    lines[node.lineno-1:node.end_lineno] = [indent(code, "    ") + "\n"]
    updated = "".join(lines)
    validate_python_source(updated, cls.name)
    compile(updated, "<repair>", "exec")
    return updated
