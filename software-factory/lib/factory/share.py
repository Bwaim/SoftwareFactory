import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import catalog, hidden, install_files, pipeline_check, requires, step_delete
from .errors import FactoryError
from .registry import Registry, all_pipeline_files, is_choice, is_parallel, is_valid_id, level_roots, normalize_entry, parse_step_text, step_entries
from .step_format import validate

FORMAT = "software-factory-bundle"
VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
BUILTIN_REFUSAL = "Built-in items cannot be exported. Everyone already has them."
TARGET_REFUSAL = "The target must be `local` or `generic`."
CONFLICT_REFUSAL = "Some files already exist and differ. Show the difference to the user, then run again with --replace after approval."
LEVEL_ORDER = ("builtin", "generic", "local")
LEVEL_NAMES = {"builtin": "built-in", "generic": "library", "local": "local"}
MISSING_STEP_RE = re.compile(r"The step `([^`]*)` does not exist\.")
SCRIPT_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
STEP_PATH_RE = re.compile(r"steps/([a-z][a-z0-9_-]*)\.md")
PIPELINE_PATH_RE = re.compile(r"pipelines/([a-z][a-z0-9_-]*)\.yaml")
SCRIPT_PATH_RE = re.compile(r"steps/([A-Za-z0-9._-]+)")
FENCE_OPEN_RE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n?")
ROLES = ("pipeline", "step", "script")


@dataclass
class Parsed:
    kind: str
    id: str
    files: list
    steps: dict
    pipeline: dict | None


def script_name_ok(name):
    return (
        isinstance(name, str)
        and bool(SCRIPT_NAME_RE.fullmatch(name))
        and not name.startswith(".")
        and ".." not in name
        and not name.lower().endswith(".md")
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
            if name.lower().endswith(".md"):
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
    files, folded = [], set()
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
        users = list(dict.fromkeys(s for c in copies for s in c["steps"]))
        if name.casefold() in folded:
            warnings += [f"The file `{name}` used by step `{s}` is not exported: another script has the same name "
                         "with a different case." for s in users]
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            warnings += [f"The file `{name}` used by step `{s}` is not exported: only text files can travel in a bundle."
                         for s in users]
            continue
        folded.add(name.casefold())
        file = {"path": f"steps/{name}", "role": "script", "text": text}
        file["executable"] = any(c["path"].stat().st_mode & 0o100 for c in copies)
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
        collect_steps(reg, [e.get("id") for e in step_entries(item.data)], found, warnings)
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


def too_big(size):
    return FactoryError(f"The bundle is {size} bytes, over the {MAX_BYTES} byte limit.")


def check_entries(path, field, entries):
    """Refuse a `steps` list whose entries are not step ids or mappings with a step id."""
    if entries is None:
        return
    if not isinstance(entries, list) or not all(
        isinstance(e, str) or (isinstance(e, dict) and isinstance(e.get("id"), str)) for e in entries
    ):
        raise FactoryError(f"{path}: `{field}` must be a list of step ids or of mappings with an `id`.")


def check_steps(path, field, entries):
    if not isinstance(entries, list):
        return check_entries(path, field, entries)
    parallels = [e for e in entries if isinstance(e, dict) and is_parallel(e)]
    check_entries(path, field, [e for e in entries if e not in parallels])
    for entry in parallels:
        check_entries(path, "parallel", entry["parallel"])


def check_pipeline_entries(path, entries):
    if not isinstance(entries, list):
        return check_entries(path, "steps", entries)
    choices = [e for e in entries if isinstance(e, dict) and is_choice(e)]
    check_steps(path, "steps", [e for e in entries if e not in choices])
    for choice in choices:
        paths = choice.get("paths")
        if not isinstance(paths, dict):
            raise FactoryError(f"{path}: `paths` must be a map of path names to lists of steps.")
        for name, inner in paths.items():
            check_steps(path, f"paths.{name}", inner)


def check_step(path, sid, text):
    normalized = text.replace("\r\n", "\n")
    try:
        manifest, body = parse_step_text(normalized, path)
        errors, _ = validate(manifest, body)
    except FactoryError:
        raise
    except Exception as e:
        raise FactoryError(f"{path}: the step file is not valid: {e}")
    if errors:
        raise FactoryError(f"{path}: {errors[0]}")
    if manifest.get("id") != sid:
        raise FactoryError(f"{path}: the step id `{manifest.get('id')}` must equal the file name `{sid}`.")
    needs = manifest.get("requires")
    if needs is not None and not (isinstance(needs, list) and all(isinstance(n, str) for n in needs)):
        raise FactoryError(f"{path}: `requires` must be a list of names.")
    if manifest.get("type") == "group":
        check_entries(path, "steps", manifest.get("steps"))
    return manifest, body


def check_pipeline(path, pid, text):
    try:
        data = yaml.safe_load(text.replace("\r\n", "\n"))
    except Exception as e:
        raise FactoryError(f"{path}: invalid YAML: {e}")
    if not isinstance(data, dict):
        raise FactoryError(f"{path}: the pipeline must be a YAML mapping.")
    found = data.get("id") or pid
    if found != pid:
        raise FactoryError(f"{path}: the pipeline id `{found}` must equal the file name `{pid}`.")
    check_pipeline_entries(path, data.get("steps"))
    if data.get("inputs") is not None and not isinstance(data["inputs"], dict):
        raise FactoryError(f"{path}: `inputs` must be a mapping of input names.")
    return {**data, "id": pid}


def classify(path, role):
    """Return (item id or script name) when the path fits the role."""
    if role == "script":
        m = SCRIPT_PATH_RE.fullmatch(path)
        if not m or not script_name_ok(m.group(1)):
            raise FactoryError(f"{path}: this is not an allowed script path. Use `steps/<name>` without `..`, a leading `.` or an `.md` ending.")
        return m.group(1)
    regex = STEP_PATH_RE if role == "step" else PIPELINE_PATH_RE
    m = regex.fullmatch(path)
    if not m or not is_valid_id(m.group(1)):
        want = "steps/<id>.md" if role == "step" else "pipelines/<id>.yaml"
        raise FactoryError(f"{path}: a {role} file must be at `{want}`.")
    return m.group(1)


def unfence(text):
    if len(text) < 6 or not (text.startswith("```") and text.endswith("```")):
        return text
    start = FENCE_OPEN_RE.match(text).end()
    return text[start:-3].strip()


def parse(text):
    if not isinstance(text, str):
        raise FactoryError("The bundle is not valid JSON.")
    if text.startswith("\ufeff"):
        text = text[1:]
    text = unfence(text.strip())
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError:
        raise FactoryError("The bundle is not valid UTF-8 text.")
    if size > MAX_BYTES:
        raise too_big(size)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise FactoryError("The bundle is not valid JSON.")
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise FactoryError("This is not a Software Factory bundle.")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise FactoryError("The bundle version is not supported.")
    if version > VERSION:
        raise FactoryError("The bundle was made by a newer Software Factory; update first.")
    if version != VERSION:
        raise FactoryError("The bundle version is not supported.")
    kind = data.get("kind")
    if kind not in ("pipeline", "step"):
        raise FactoryError("The bundle kind must be `pipeline` or `step`.")
    main_id = data.get("id")
    if not isinstance(main_id, str):
        raise FactoryError("The bundle has no id.")
    raw = data.get("files")
    if not isinstance(raw, list) or not raw:
        raise FactoryError("The bundle has no files.")
    files, steps, pipelines, scripts, seen = [], {}, {}, [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise FactoryError("Every bundle file must be an object with `path`, `role` and `text`.")
        path, role, body = entry.get("path"), entry.get("role"), entry.get("text")
        if not isinstance(path, str) or not path:
            raise FactoryError("A bundle file has no path.")
        if role not in ROLES:
            raise FactoryError(f"{path}: the role must be `pipeline`, `step` or `script`.")
        if not isinstance(body, str):
            raise FactoryError(f"{path}: the file has no text.")
        try:
            body.encode("utf-8")
        except UnicodeEncodeError:
            raise FactoryError(f"{path}: the file text is not valid UTF-8.")
        executable = entry.get("executable", False)
        if not isinstance(executable, bool):
            raise FactoryError(f"{path}: `executable` must be true or false.")
        if path.casefold() in seen:
            raise FactoryError(f"{path}: the path appears twice in the bundle.")
        seen.add(path.casefold())
        item = classify(path, role)
        if role == "step":
            steps[item] = check_step(path, item, body)
        elif role == "pipeline":
            pipelines[item] = check_pipeline(path, item, body)
        else:
            scripts.append((path, item))
        files.append({"path": path, "role": role, "text": body, "executable": executable})
    first = files[0]
    if first["role"] != kind:
        raise FactoryError(f"{first['path']}: the first file must be the {kind}.")
    first_id = classify(first["path"], first["role"])
    if first_id != main_id:
        raise FactoryError(f"{first['path']}: the first file must have the id `{main_id}`.")
    if kind == "pipeline" and len(pipelines) != 1:
        raise FactoryError("A pipeline bundle must contain exactly one pipeline file.")
    if kind == "step" and pipelines:
        raise FactoryError("A step bundle cannot contain a pipeline file.")
    referenced = set()
    for manifest, body in steps.values():
        referenced.update(step_delete.referenced_names(manifest, body))
    for path, name in scripts:
        if name not in referenced:
            raise FactoryError(f"{path}: no step in the bundle references this script.")
    pipeline = pipelines[main_id] if kind == "pipeline" else None
    return Parsed(kind, main_id, files, steps, pipeline)


def runs_shell(manifest):
    return manifest.get("type") == "command" or bool(manifest.get("done_check"))


def staged_registry(ctx, parsed, target, root):
    """Load the registry as it would be after the import, without touching the workspace."""
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for folder, pattern in (("steps", "*.md"), ("pipelines", "*.yaml")):
            (stage / folder).mkdir()
            for src in (root / folder).glob(pattern):
                if src.is_file():
                    shutil.copyfile(src, stage / folder / src.name)
        for f in parsed.files:
            dest = stage / f["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(f["text"].encode("utf-8"))
        roots = [(level, stage if level == target else r) for level, r in level_roots(ctx)]
        try:
            return Registry.load(ctx, roots)
        except FactoryError as e:
            raise FactoryError(str(e).replace(str(stage), str(root)))


def shadow_warnings(kind, item_id, target, levels):
    """`levels` holds the levels other than the target where an item with this id exists."""
    out = []
    here = LEVEL_ORDER.index(target)
    for level in levels:
        if level == target:
            continue
        if LEVEL_ORDER.index(level) < here:
            out.append(f"This {LEVEL_NAMES[target]} {kind} `{item_id}` will override the "
                       f"{LEVEL_NAMES[level]} {kind} `{item_id}` in this workspace.")
        else:
            out.append(f"The {LEVEL_NAMES[level]} {kind} `{item_id}` hides the imported "
                       f"{LEVEL_NAMES[target]} {kind} `{item_id}` in this workspace.")
    return out


def missing_steps(reg, ids):
    missing, seen = [], set()

    def visit(sid):
        if sid in seen:
            return
        seen.add(sid)
        step = reg.steps.get(sid)
        if step is None:
            missing.append(sid)
        elif step.type == "group":
            for child in step.children:
                visit(normalize_entry(child).get("id"))

    for sid in ids:
        visit(sid)
    return missing


def add(warnings, message):
    if message not in warnings:
        warnings.append(message)


def import_warnings(ctx, parsed, target, reg):
    warnings = []
    if parsed.pipeline is not None:
        levels = [level for level, pid, _ in all_pipeline_files(ctx) if pid == parsed.id]
        warnings += shadow_warnings("pipeline", parsed.id, target, levels)
    for sid in parsed.steps:
        warnings += shadow_warnings("step", sid, target, [s.level for s in reg.variants.get(sid, [])])
    if parsed.pipeline is not None:
        roots = [e.get("id") for e in step_entries(parsed.pipeline)]
    else:
        roots = [parsed.id]
    roots += [normalize_entry(c).get("id") for m, _ in parsed.steps.values() if m.get("type") == "group"
              for c in m.get("steps") or []]
    for sid in missing_steps(reg, roots):
        add(warnings, f"The step `{sid}` is not in the bundle or in this workspace.")
    needed = []
    for manifest, _ in parsed.steps.values():
        for item in manifest.get("requires") or []:
            if item not in needed:
                needed.append(item)
    missing = requires.missing(needed, ctx.main)
    if missing:
        warnings.append("Missing requirements: " + ", ".join(missing) + ".")
    if parsed.pipeline is not None:
        problems = pipeline_check.check(reg, parsed.pipeline, ctx.columns(), target, hidden.ids(ctx))
        blocking = []
        for p in problems:
            m = MISSING_STEP_RE.fullmatch(p.message)
            if p.level == "error" and m:
                add(warnings, f"The step `{m.group(1)}` is not in the bundle or in this workspace.")
            elif p.level == "error":
                blocking.append(p.message)
            else:
                add(warnings, p.message)
        if blocking:
            raise FactoryError(" ".join(blocking))
    return warnings


MAIN_PATHS = {"pipeline": "pipelines/{}.yaml", "step": "steps/{}.md"}


def renamed(text, new_id):
    """The bundle text with its pipeline or step under `new_id`: the bundle id, the main file's name and its `id:` line."""
    if not is_valid_id(new_id):
        raise FactoryError(f"`{new_id}` is not a valid id: lower case letters, digits, `-` and `_`, starting with a letter.")
    data = json.loads(unfence(text.lstrip("\ufeff").strip())) if isinstance(text, str) else None
    if not isinstance(data, dict) or data.get("kind") not in MAIN_PATHS or not isinstance(data.get("files"), list) or not data["files"]:
        raise FactoryError("Only a pipeline or step bundle can be imported under a new name.")
    kind, old_id, first = data["kind"], data.get("id"), data["files"][0]
    if not isinstance(first, dict) or first.get("path") != MAIN_PATHS[kind].format(old_id) or not isinstance(first.get("text"), str):
        raise FactoryError(f"The bundle's first file must be its {kind}.")
    data["id"] = new_id
    first["path"] = MAIN_PATHS[kind].format(new_id)
    first["text"] = re.sub(rf"^id:[ \t]*['\"]?{re.escape(old_id)}['\"]?[ \t]*$", f"id: {new_id}", first["text"], count=1, flags=re.M)
    return json.dumps(data)


def name_taken(ctx, parsed):
    """Where a pipeline or step with the bundle's id already exists for this workspace, or None."""
    try:
        reg = Registry.load(ctx)
    except FactoryError:
        return None
    existing = (reg.pipelines if parsed.kind == "pipeline" else reg.steps).get(parsed.id)
    return LEVEL_NAMES.get(existing.level, existing.level) if existing else None


def import_bundle(ctx, text, target="local", replace=False, dry_run=False, new_id=None):
    if target not in ("local", "generic"):
        raise FactoryError(TARGET_REFUSAL)
    if new_id:
        try:
            text = renamed(text, new_id)
        except (ValueError, RecursionError):
            raise FactoryError("The bundle is not valid JSON.")
    parsed = parse(text)
    root = catalog.dest_root(ctx, target)
    try:
        plan, items = plan_import(ctx, parsed, target, root)
    except (TypeError, AttributeError, ValueError) as e:
        raise FactoryError(f"The bundle is not valid: {e}")
    plan["name_taken"] = name_taken(ctx, parsed)
    if dry_run:
        return plan
    if plan["conflicts"] and not replace:
        raise FactoryError(CONFLICT_REFUSAL)
    plan["written"] = install_files.write(items, skip_same=True)
    plan["library_commit"] = install_files.commit_offer(ctx, target, root, "import", parsed.kind, parsed.id, plan["written"])
    return plan


def plan_import(ctx, parsed, target, root):
    """Check the bundle against the workspace and list each file with its status. Writes nothing."""
    reg = staged_registry(ctx, parsed, target, root)
    warnings = import_warnings(ctx, parsed, target, reg)
    items, files = [], []
    for f in parsed.files:
        item = install_files.Item(root / f["path"], f["text"], f"bundle/{f['path']}",
                                  f["role"] == "script" and f["executable"])
        shell = f["role"] == "step" and runs_shell(parsed.steps[Path(f["path"]).stem][0])
        status = install_files.status(item)
        entry = {"path": f["path"], "role": f["role"], "status": status, "executable": item.executable, "runs_shell": shell}
        if status == "new" or (status == "different" and (f["role"] == "script" or shell)):
            entry["text"] = f["text"]
        if status == "different":
            entry["diff"] = install_files.diff(item)
        items.append(item)
        files.append(entry)
    plan = {"kind": parsed.kind, "id": parsed.id, "target": target, "files": files, "warnings": warnings,
            "conflicts": any(f["status"] == "different" for f in files)}
    return plan, items
