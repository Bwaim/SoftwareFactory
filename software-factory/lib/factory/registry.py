import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import fsio
from .errors import FactoryError
from .repo import PLUGIN_ROOT
from .step_format import STEP_ID_RE, is_valid_id, validate

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.S)
CREATE_WORKTREE = "create-worktree"
NEEDS_GIT = "This workspace is not in a git repository. The pipeline `{id}` needs a worktree. Set `worktree: false`, or use a git workspace."


def parse_step_text(text, path):
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise FactoryError(f"{path}: the step file has no YAML frontmatter.")
    try:
        manifest = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise FactoryError(f"{path}: invalid YAML frontmatter: {e}")
    return manifest, m.group(2).lstrip("\n")


def normalize_entry(e):
    return {"id": e} if isinstance(e, str) else dict(e or {})


def is_choice(entry):
    return "choice" in entry or "paths" in entry


def is_parallel(entry):
    return "parallel" in entry and not is_choice(entry)


def parallel_steps(entry):
    inner = entry.get("parallel")
    steps = [normalize_entry(e) for e in inner if isinstance(e, (str, dict))] if isinstance(inner, list) else []
    return [e for e in steps if not is_choice(e) and not is_parallel(e)]


def entry_steps(entry):
    return parallel_steps(entry) if is_parallel(entry) else [entry]


def paths_of(entry):
    paths = entry.get("paths")
    found = {}
    for name, inner in paths.items() if isinstance(paths, dict) else []:
        steps = [normalize_entry(e) for e in inner if isinstance(e, (str, dict))] if isinstance(inner, list) else []
        found[name] = [e for e in steps if not is_choice(e)]
    return found


def apart(a, b):
    return a[0] is not None and a[0] == b[0] and a[1] != b[1]


@dataclass(frozen=True)
class Place:
    entry: dict
    choice: int | None = None
    path: str | None = None
    parallel: int | None = None
    parallel_entry: dict | None = None
    is_first: bool = True

    @property
    def where(self):
        return self.choice, self.path

    @property
    def parallel_name(self):
        return self.parallel_entry.get("name") if self.parallel_entry else None

    @property
    def column(self):
        if self.parallel_entry is None:
            return self.entry.get("column")
        return self.parallel_entry.get("column") if self.is_first else None


def places(entries):
    found, choices, parallels = [], 0, 0

    def add(entry, choice=None, path=None):
        nonlocal parallels
        if not is_parallel(entry):
            found.append(Place(entry, choice, path))
            return
        found.extend(Place(e, choice, path, parallels, entry, i == 0) for i, e in enumerate(parallel_steps(entry)))
        parallels += 1

    for entry in entries:
        if not is_choice(entry):
            add(entry)
            continue
        for name, inner in paths_of(entry).items():
            for e in inner:
                add(e, choices, name)
        choices += 1
    return found


def first_of(found, i):
    while not found[i].is_first:
        i -= 1
    return i


def step_where(step):
    return step.get("choice"), step.get("choice_path")


def is_last(found, i):
    return all(apart(found[i].where, place.where) for place in found[i + 1:])


def find_entries(found, target):
    if not isinstance(target, str):
        return []
    return list(dict.fromkeys(first_of(found, i) for i, place in enumerate(found)
                              if target in (place.entry.get("id"), place.entry.get("name"), place.parallel_name)))


def step_places(data):
    steps = data.get("steps") if isinstance(data, dict) else None
    if not isinstance(steps, list):
        return []
    return places([normalize_entry(e) for e in steps if isinstance(e, (str, dict))])


def step_entries(data):
    return [place.entry for place in step_places(data)]


def spans(reg, found):
    ranges, position = [], 0
    for place in found:
        end = position + len(reg.leaves(place.entry["id"]))
        ranges.append((position, end - 1))
        position = end
    return ranges


@dataclass
class Step:
    id: str
    level: str
    path: Path
    manifest: dict
    body: str

    def get(self, key, default=None):
        return self.manifest.get(key, default)

    @property
    def type(self):
        return self.get("type")

    @property
    def run_in(self):
        return self.get("run_in", "session")

    @property
    def required(self):
        return bool(self.get("required", False))

    @property
    def children(self):
        return list(self.get("steps") or [])

    @property
    def column(self):
        return self.get("column")

    @property
    def model(self):
        return self.get("model")

    @property
    def effort(self):
        return self.get("effort")

    @property
    def done_check(self):
        return self.get("done_check")

    @property
    def done_when(self):
        return self.get("done_when", "")

    @property
    def wait_external(self):
        return bool(self.get("wait_external", False))

    @property
    def exclusive(self):
        return self.get("exclusive") or None

    @property
    def requires(self):
        return list(self.get("requires") or [])

    @property
    def category(self):
        return self.get("category", "")

    @property
    def description(self):
        return self.get("description", "")

    @property
    def config_spec(self):
        return {k: (v or {}) for k, v in (self.get("config") or {}).items()}


@dataclass
class Pipeline:
    id: str
    level: str
    path: Path
    data: dict

    @property
    def entries(self):
        return [normalize_entry(e) for e in self.data.get("steps") or []]

    @property
    def run_entries(self):
        entries = self.entries
        if self.worktree is True and (not entries or entries[0].get("id") != CREATE_WORKTREE):
            entries = [{"id": CREATE_WORKTREE}] + entries
        return entries

    @property
    def inputs(self):
        return dict(self.data.get("inputs") or {})

    @property
    def claude(self):
        return dict(self.data.get("claude") or {})

    @property
    def start_column(self):
        return self.data.get("start_column")

    @property
    def worktree(self):
        return self.data.get("worktree")


def level_roots(ctx):
    roots = [("builtin", PLUGIN_ROOT / "builtin")]
    lib = ctx.library()
    if lib:
        roots.append(("generic", lib))
    roots.append(("local", ctx.fdir))
    return roots


def all_pipeline_files(ctx):
    out = []
    for level, root in level_roots(ctx):
        for p in sorted((root / "pipelines").glob("*.yaml")):
            data = fsio.read_yaml(p, {}) or {}
            out.append((level, data.get("id") or p.stem, data))
    return out


class Registry:
    def __init__(self, steps, pipelines, variants=None):
        self.steps = steps
        self.pipelines = pipelines
        self.variants = variants if variants is not None else {sid: [s] for sid, s in steps.items()}

    @classmethod
    def load(cls, ctx, roots=None):
        steps, pipelines, variants = {}, {}, {}
        for level, root in (roots if roots is not None else level_roots(ctx)):
            for p in sorted((root / "steps").glob("*.md")):
                manifest, body = parse_step_text(p.read_text(), p)
                errors, _ = validate(manifest, body)
                if errors:
                    raise FactoryError(f"{p}: " + " ".join(errors))
                sid = manifest.get("id") or p.stem
                steps[sid] = Step(sid, level, p, manifest, body)
                variants.setdefault(sid, []).append(steps[sid])
            for p in sorted((root / "pipelines").glob("*.yaml")):
                data = fsio.read_yaml(p, {}) or {}
                pid = data.get("id") or p.stem
                pipelines[pid] = Pipeline(pid, level, p, data)
        reg = cls(steps, pipelines, variants)
        reg.check_loops()
        return reg

    def step(self, sid):
        if not isinstance(sid, str) or sid not in self.steps:
            raise FactoryError(f"The step `{sid}` does not exist.")
        return self.steps[sid]

    def pipeline(self, pid):
        if not isinstance(pid, str) or pid not in self.pipelines:
            raise FactoryError(f"The pipeline `{pid}` does not exist.")
        return self.pipelines[pid]

    def check_loops(self):
        def visit(sid, chain):
            if sid in chain:
                raise FactoryError("Group step loop: " + " > ".join(chain + [sid]))
            step = self.steps.get(sid)
            if step and step.type == "group":
                for child in step.children:
                    visit(child, chain + [sid])

        for sid in self.steps:
            visit(sid, [])

    def leaves(self, sid, prefix=None):
        prefix = prefix or []
        step = self.step(sid)
        if step.type != "group":
            return [prefix + [sid]]
        out = []
        for child in step.children:
            out += self.leaves(child, prefix + [sid])
        return out

    def expand(self, pipeline):
        snapshot = []
        for place in places(pipeline.run_entries):
            entry = place.entry
            for i, path in enumerate(self.leaves(entry["id"])):
                step = {
                    "id": path[-1],
                    "path": path,
                    "with": dict(entry.get("with") or {}),
                    "column": place.column if i == 0 else None,
                    "model": entry.get("model"),
                    "effort": entry.get("effort"),
                }
                if place.choice is not None:
                    step.update(choice=place.choice, choice_path=place.path)
                if place.parallel is not None:
                    step.update(parallel=place.parallel, parallel_name=place.parallel_name)
                if i == 0 and entry.get("name"):
                    step["name"] = entry["name"]
                snapshot.append(step)
        return snapshot

    def categories(self):
        return sorted({s.category for s in self.steps.values() if s.category})
