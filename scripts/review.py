#!/usr/bin/env python3
"""Measure a repo or folder against the ICM invariants. Read-only: it changes nothing.

    python -I scripts/review.py ROOT [--unit GLOB ...] [--skip FOLDER ...] [--json] [--out FILE]

ROOT is the tree to review. --unit names the repeating units of work (an app, a package, a skill),
as globs relative to ROOT, e.g. --unit 'apps/*/*' --unit 'packages/*'. With no --unit, each
top-level folder is a unit. Standard library only; uses git for dates when ROOT is a git checkout.

What it measures (the number in brackets is the invariant in SKILL.md):
  entry      the root entry file: size, @-imports that load with it, whether it carries content [2]
  units      each unit's contract file, its size, and how many commits the unit took since the
             contract last changed (a contract that lags its code is drifting) [1, 4]
  size       agent-read files over about 8,000 tokens: too big to load whole for one step [7]
  links      markdown links that do not resolve; backticked paths in agent text that do not [8]
  duplicates the same paragraph in two or more agent-read files: one home per fact [8]
  headings   agent-read files whose first line is not a heading naming the file [8]
  weight     markdown by top-level area: where the text lives, to weigh against what is read

Token counts are characters / 4: an estimate, good for ranking, not for billing.
The numbers are evidence for a person's review (references/review.md), not a verdict.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENTRY_NAMES = ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]
CONTRACT_NAMES = ["AGENTS.md", "CONTEXT.md", "CLAUDE.md", "SKILL.md", "README.md"]
AGENT_NAMES = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "CONTEXT.md", "SKILL.md"}
SKIP = {"node_modules", ".git", "dist", "build", ".next", ".turbo", "coverage", "vendor", "_archive"}
STEP_TOKENS = 8000
ENTRY_LINES, ENTRY_TOKENS = 60, 800
CONTRACT_TOKENS = 1500
LAG_COMMITS = 25
LINK = re.compile(r"(?<!!)\[[^\]]*\]\((<[^>]+>|[^)\s]+)\)")
TICK = re.compile(r"`([A-Za-z0-9_.\-/]+/[A-Za-z0-9_.\-/]*[A-Za-z0-9_])`")
IMPORT = re.compile(r"^@(\S+)\s*$", re.M)
TEMPLATE = re.compile(r"(^|/)_?templates?/")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)


def tokens(text):
    return len(text) // 4


def read(p):
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def body(text):
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:].lstrip("\n")
    return text


def git(root, *args):
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def walk(root, skip):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip and not (d.startswith(".") and d != ".claude"))
        for f in sorted(files):
            yield Path(dirpath) / f


def is_agent_text(rel):
    return rel.name in AGENT_NAMES or (rel.parts and rel.parts[0] == ".claude" and rel.suffix == ".md")


def resolve(base, target, root):
    target = target.strip("<>").split("#", 1)[0].split("?", 1)[0]
    if not target:
        return True
    if target.startswith("/"):
        # a site route (/quote) is not a file; a root path with an extension is checked from ROOT
        return "." not in target.rsplit("/", 1)[-1] or (root / target.lstrip("/")).exists()
    return (base / target).exists()


def resolve_anywhere(base, target, root):
    """A backticked path may be relative to the file, any folder above it, or ROOT."""
    d = base
    while True:
        if resolve(d, target, root):
            return True
        if d == root or root not in d.parents:
            return False
        d = d.parent


def ignored(root, paths):
    """The subset of paths git ignores (runtime output such as .tmp/ is not meant to exist)."""
    if not paths:
        return set()
    try:
        r = subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", "--stdin"],
                           input="\n".join(paths), capture_output=True, text=True, timeout=60)
        return set(r.stdout.split())
    except (OSError, subprocess.SubprocessError):
        return set()


def skip_link(target):
    return (re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#")
            or any(c in target for c in "{}<>*$") or target.startswith("@"))


def entry_report(root):
    for name in ENTRY_NAMES:
        p = root / name
        if p.is_file() and not p.is_symlink():
            text = read(p)
            imports = [i for i in IMPORT.findall(text)]
            loaded = 0
            for i in imports:
                q = (p.parent / i.lstrip("./")) if not i.startswith("/") else Path(i)
                loaded += tokens(read(q)) if q.is_file() else 0
            lines = text.count("\n") + 1
            pointer = lines <= 3 and bool(imports)
            return {
                "path": name, "lines": lines, "tokens": tokens(text), "imports": imports,
                "import_tokens": loaded, "pointer_only": pointer,
                "links": len(LINK.findall(text)),
                "over": (not pointer) and (lines > ENTRY_LINES or tokens(text) > ENTRY_TOKENS),
            }
    return {"path": None}


def unit_dirs(root, globs):
    if not globs:
        return sorted(d for d in root.iterdir() if d.is_dir() and d.name not in SKIP and not d.name.startswith("."))
    out = []
    for g in globs:
        out += [d for d in root.glob(g) if d.is_dir() and not any(s in d.parts for s in SKIP)]
    return sorted(set(out))


def units_report(root, globs, has_git):
    rows = []
    for d in unit_dirs(root, globs):
        rel = d.relative_to(root).as_posix()
        contract = next((d / n for n in CONTRACT_NAMES if (d / n).is_file()), None)
        row = {"unit": rel, "contract": None, "tokens": 0, "heading": False, "lag_commits": None,
               "contract_date": None, "unit_date": None}
        if contract:
            text = read(contract)
            row.update(contract=contract.name, tokens=tokens(text),
                       heading=body(text).startswith("# "))
            if has_git:
                c_rel = contract.relative_to(root).as_posix()
                last = git(root, "log", "-1", "--format=%H %cs", "--", c_rel).split()
                if last:
                    row["contract_date"] = last[1]
                    n = git(root, "rev-list", "--count", f"{last[0]}..HEAD", "--", rel)
                    row["lag_commits"] = int(n) if n.isdigit() else None
        if has_git:
            row["unit_date"] = git(root, "log", "-1", "--format=%cs", "--", rel) or None
        rows.append(row)
    return rows


def scan(root, skip):
    md, agent = [], []
    for p in walk(root, skip):
        if p.suffix.lower() != ".md":
            continue
        rel = p.relative_to(root)
        md.append(p)
        if is_agent_text(rel):
            agent.append(p)
    return md, agent


def links_report(root, md, agent):
    broken, ticks = [], []
    agent_set = set(agent)
    for p in md:
        text = FENCE.sub("", read(p))
        rel = p.relative_to(root).as_posix()
        for t in LINK.findall(text):
            if not skip_link(t) and not resolve(p.parent, t, root):
                broken.append({"file": rel, "target": t})
        if p in agent_set:
            for t in set(TICK.findall(text)):
                if skip_link(t) or "." not in t.rsplit("/", 1)[-1] and not t.endswith("/"):
                    continue  # only file-shaped paths: dir/name.ext or dir/
                if not resolve_anywhere(p.parent, t, root):
                    ticks.append({"file": rel, "target": t})
    skip = ignored(root, sorted({t["target"].strip("/") for t in ticks}))
    ticks = [t for t in ticks if t["target"].strip("/") not in skip]
    return broken, ticks


def paragraphs(text):
    for para in re.split(r"\n\s*\n", FENCE.sub("", body(text))):
        norm = " ".join(para.split()).lower()
        if len(norm) >= 160 and not norm.startswith(("|", "#", "---")):
            yield norm


def dup_report(root, agent):
    seen = defaultdict(set)
    for p in agent:
        for para in paragraphs(read(p)):
            seen[para].add(p.relative_to(root).as_posix())
    groups = [{"files": sorted(f), "chars": len(t), "text": t[:140],
               "template": any(TEMPLATE.search(x) for x in f)} for t, f in seen.items() if len(f) > 1]
    groups.sort(key=lambda g: (-len(g["files"]), -g["chars"]))
    return groups


def review(root, globs, skip):
    has_git = bool(git(root, "rev-parse", "--git-dir"))
    md, agent = scan(root, skip)
    big = sorted(({"file": p.relative_to(root).as_posix(), "tokens": tokens(read(p)),
                   "agent": p in agent} for p in md if tokens(read(p)) > STEP_TOKENS),
                 key=lambda r: -r["tokens"])
    no_heading = [p.relative_to(root).as_posix() for p in agent if not body(read(p)).startswith("# ")]
    broken, ticks = links_report(root, md, agent)
    weight = defaultdict(lambda: [0, 0])
    for p in md:
        area = p.relative_to(root).parts[0] if len(p.relative_to(root).parts) > 1 else "(root)"
        weight[area][0] += 1
        weight[area][1] += tokens(read(p))
    return {
        "root": str(root), "commit": git(root, "rev-parse", "--short", "HEAD") or None,
        "counts": {"md": len(md), "agent": len(agent),
                   "md_tokens": sum(tokens(read(p)) for p in md),
                   "agent_tokens": sum(tokens(read(p)) for p in agent)},
        "entry": entry_report(root),
        "units": units_report(root, globs, has_git),
        "big": big, "no_heading": no_heading, "broken_links": broken, "broken_ticks": ticks,
        "duplicates": dup_report(root, agent),
        "weight": sorted(([a, n, t] for a, (n, t) in weight.items()), key=lambda r: -r[2]),
    }


def k(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def markdown(r, top=15):
    o = []
    c, e = r["counts"], r["entry"]
    o.append(f"# ICM review measurements: {Path(r['root']).name}\n")
    o.append(f"Commit `{r['commit']}`. {c['md']} markdown files (~{k(c['md_tokens'])} tokens); "
             f"{c['agent']} of them agent-read (~{k(c['agent_tokens'])} tokens). Token counts are estimates.\n")
    o.append("## Entry file [invariant 2]\n")
    if not e["path"]:
        o.append("- **No entry file** (AGENTS.md / CLAUDE.md / GEMINI.md) at the root.\n")
    else:
        flag = " **over budget**" if e["over"] else ""
        o.append(f"- `{e['path']}`: {e['lines']} lines, ~{k(e['tokens'])} tokens, {e['links']} links{flag}.")
        if e["imports"]:
            o.append(f"- @-imports that load with it: {', '.join(e['imports'])} (~{k(e['import_tokens'])} tokens).")
        if e["pointer_only"]:
            o.append("- It is a pointer file; the content lives in what it imports.")
        o.append("")
    o.append("## Units and their contracts [invariants 1, 4]\n")
    o.append("| Unit | Contract | ~Tokens | Heading | Commits to unit since contract changed | Contract / unit last changed |")
    o.append("|---|---|---|---|---|---|")
    for u in r["units"]:
        if not u["contract"]:
            o.append(f"| `{u['unit']}` | **none** | | | | – / {u['unit_date'] or '?'} |")
            continue
        tok = f"**{k(u['tokens'])}**" if u["tokens"] > CONTRACT_TOKENS else k(u["tokens"])
        lag = u["lag_commits"]
        lag_s = "?" if lag is None else (f"**{lag}**" if lag >= LAG_COMMITS else str(lag))
        o.append(f"| `{u['unit']}` | {u['contract']} | {tok} | {'yes' if u['heading'] else '**no**'} | {lag_s} "
                 f"| {u['contract_date'] or '?'} / {u['unit_date'] or '?'} |")
    o.append(f"\nBold: contract over ~{CONTRACT_TOKENS} tokens (a contract routes; detail belongs a level down), "
             f"or {LAG_COMMITS}+ commits since it changed (check it still tells the truth).\n")
    o.append(f"## Too big to load whole for one step [invariant 7]\n")
    if not r["big"]:
        o.append("None over ~8k tokens.\n")
    for b in r["big"][:top]:
        o.append(f"- `{b['file']}` ~{k(b['tokens'])}" + (" (agent-read)" if b["agent"] else ""))
    if len(r["big"]) > top:
        o.append(f"- …and {len(r['big']) - top} more")
    o.append("")
    o.append("## Links that do not resolve [invariant 8]\n")
    o.append(f"{len(r['broken_links'])} markdown links; {len(r['broken_ticks'])} backticked paths in agent-read files.\n")
    for b in r["broken_links"][:top]:
        o.append(f"- `{b['file']}` → `{b['target']}`")
    for b in r["broken_ticks"][:top]:
        o.append(f"- `{b['file']}` → `{b['target']}` (backticked)")
    o.append("")
    o.append("## Same paragraph in two or more agent-read files [invariant 8]\n")
    t = sum(d["template"] for d in r["duplicates"])
    o.append(f"{len(r['duplicates'])} paragraphs repeated; {t} of them also sit in a template, so they were "
             "copied on purpose [invariant 10]. A template copy still drifts: when the template's paragraph "
             "changes, every copy is stale.\n")
    for d in r["duplicates"][:top]:
        o.append(f"- {len(d['files'])} files{' (template)' if d['template'] else ''}, \"{d['text']}…\": " + ", ".join(f"`{f}`" for f in d["files"][:6])
                 + (" …" if len(d["files"]) > 6 else ""))
    o.append("")
    o.append("## Agent-read files with no first heading [invariant 8]\n")
    o.append(", ".join(f"`{f}`" for f in r["no_heading"][:40]) or "None.")
    o.append("\n## Where the text lives\n")
    o.append("| Area | Files | ~Tokens |\n|---|---|---|")
    for a, n, t in r["weight"][:top]:
        o.append(f"| `{a}` | {n} | {k(t)} |")
    o.append("")
    return "\n".join(o)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--unit", action="append", default=[], help="glob for a unit of work, relative to ROOT")
    ap.add_argument("--skip", action="append", default=[], help="folder name to leave out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="write the report here instead of stdout")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    if not root.is_dir():
        sys.exit(f"not a folder: {root}")
    r = review(root, a.unit, SKIP | set(a.skip))
    text = json.dumps(r, indent=1) if a.json else markdown(r)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
