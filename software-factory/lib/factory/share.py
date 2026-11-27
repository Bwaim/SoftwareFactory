import json
import re

from . import step_delete
from .errors import FactoryError
from .registry import Registry, normalize_entry

FORMAT = "software-factory-bundle"
VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
BUILTIN_REFUSAL = "Built-in items cannot be exported. Everyone already has them."
SCRIPT_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")


def script_name_ok(name):
    return (
        isinstance(name, str)
        and bool(SCRIPT_NAME_RE.fullmatch(name))
        and not name.startswith(".")
        and ".." not in name
        and not name.endswith(".md")
    )


def bundle_text(bundle):
    return json.dumps(bundle, indent=2, ensure_ascii=False) + "\n"


def read_text(path):
    return path.read_text(encoding="utf-8", newline="")


def collect_steps(reg, ids, found, warnings):
    for sid in ids:
        if sid in found:
            continue
        step = reg.steps.get(sid)
        if step is None:
            warning = f"The step `{sid}` does not exist and is not in the bundle."
            if warning not in warnings:
                warnings.append(warning)
            continue
        if step.level == "builtin":
            continue
        found[sid] = step
        if step.type == "group":
            collect_steps(reg, [normalize_entry(c).get("id") for c in step.children], found, warnings)


def collect_scripts(reg, steps, warnings):
    step_files = {s.path.resolve() for variants in reg.variants.values() for s in variants}
    by_name = {}
    for step in steps:
        for name in step_delete.referenced_names(step.manifest, step.body):
            if name.endswith(".md"):
                warnings.append(f"The file `{name}` used by step `{step.id}` is not exported: `.md` files cannot travel as scripts.")
                continue
            if not script_name_ok(name):
                warnings.append(f"The file `{name}` used by step `{step.id}` is not exported: its name is not allowed in a bundle.")
                continue
            path = (step.path.parent / name).resolve()
            if not path.is_file() or path.parent != step.path.parent.resolve():
                continue
            if path in step_files:
                warnings.append(f"The file `{name}` used by step `{step.id}` is not exported: it is a step file.")
                continue
            copies = by_name.setdefault(name, [])
            for copy in copies:
                if copy["path"] == path:
                    copy["steps"].append(step.id)
                    break
            else:
                copies.append({"path": path, "steps": [step.id]})
    files = []
    for name, copies in by_name.items():
        first = copies[0]
        data = first["path"].read_bytes()
        for other in copies[1:]:
            if other["path"].read_bytes() != data:
                raise FactoryError(
                    f"The script `{name}` exists twice with different content: used by step "
                    + ", ".join(f"`{s}`" for s in first["steps"])
                    + " and by step "
                    + ", ".join(f"`{s}`" for c in copies[1:] for s in c["steps"])
                    + ". Make them the same or rename one."
                )
        file = {"path": f"steps/{name}", "role": "script", "text": read_text(first["path"])}
        file["executable"] = bool(first["path"].stat().st_mode & 0o100)
        files.append(file)
    return files


def export(ctx, kind, item_id):
    if kind not in ("pipeline", "step"):
        raise FactoryError("The kind must be `pipeline` or `step`.")
    reg = Registry.load(ctx)
    item = reg.pipeline(item_id) if kind == "pipeline" else reg.step(item_id)
    if item.level == "builtin":
        raise FactoryError(BUILTIN_REFUSAL)
    warnings = []
    found = {}
    if kind == "pipeline":
        collect_steps(reg, [e.get("id") for e in item.entries], found, warnings)
        main = {"path": f"pipelines/{item_id}.yaml", "role": "pipeline", "text": read_text(item.path)}
    else:
        collect_steps(reg, [item_id], found, warnings)
        main = {"path": f"steps/{item_id}.md", "role": "step", "text": read_text(item.path)}
    steps = list(found.values())
    files = [main]
    files += [
        {"path": f"steps/{s.id}.md", "role": "step", "text": read_text(s.path)}
        for s in steps
        if kind == "pipeline" or s.id != item_id
    ]
    files += collect_scripts(reg, steps, warnings)
    bundle = {"format": FORMAT, "version": VERSION, "kind": kind, "id": item_id, "files": files}
    size = len(bundle_text(bundle).encode("utf-8"))
    if size > MAX_BYTES:
        raise FactoryError(f"The bundle is {size} bytes, over the {MAX_BYTES} byte limit.")
    return {"bundle": bundle, "filename": f"{item_id}.factory.json", "warnings": warnings}
