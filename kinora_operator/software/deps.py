"""Dependency and compatibility diagnosis. Read-only: nothing is installed, and no manifest is edited."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

from ..mind.code import python_for, run_limited
from .adapters import tool
from .model import Repo, is_test
from .python_adapter import MOVED

#: Import name -> distribution name where they differ.
DIST = {"yaml": "pyyaml", "PIL": "pillow", "cv2": "opencv-python", "bs4": "beautifulsoup4", "sklearn": "scikit-learn",
        "dateutil": "python-dateutil", "dotenv": "python-dotenv", "jwt": "pyjwt", "attr": "attrs", "serial": "pyserial",
        "Crypto": "pycryptodome", "OpenSSL": "pyopenssl", "psycopg2": "psycopg2-binary", "git": "gitpython", "gi": "pygobject",
        "usb": "pyusb", "zmq": "pyzmq", "docx": "python-docx", "magic": "python-magic", "slugify": "python-slugify"}
#: Standard-library modules removed from Python, with the version that dropped them.
REMOVED = {"imp": ((3, 12), "importlib"), "distutils": ((3, 12), "setuptools"), "asyncore": ((3, 12), "asyncio"),
           "asynchat": ((3, 12), "asyncio"), "smtpd": ((3, 12), "aiosmtpd"), "cgi": ((3, 13), "email.message / urllib.parse"),
           "cgitb": ((3, 13), "traceback"), "telnetlib": ((3, 13), "a third-party client"), "crypt": ((3, 13), "hashlib / bcrypt"),
           "pipes": ((3, 13), "subprocess / shlex"), "imghdr": ((3, 13), "filetype"), "sndhdr": ((3, 13), "filetype"),
           "audioop": ((3, 13), "audioop-lts"), "aifc": ((3, 13), "a third-party package"), "nntplib": ((3, 13), "a third-party client"),
           "uu": ((3, 13), "base64"), "xdrlib": ((3, 13), "struct"), "chunk": ((3, 13), "a third-party package"),
           "sunau": ((3, 13), "a third-party package"), "msilib": ((3, 13), "a third-party package"), "lib2to3": ((3, 13), "libcst")}
MOVED_IN = {"collections": (3, 10), "fractions": (3, 9), "inspect": (3, 11), "time": (3, 8), "cgi": (3, 8)}


def version(text: str) -> Tuple[int, ...]:
    m = re.match(r"\s*[v=^~<>]*\s*(\d+(?:\.\d+)*)", text or "")
    v = [int(x) for x in m.group(1).split(".")] if m else [0]
    return tuple((v + [0, 0, 0])[:3])


def _pre(text: str) -> bool:
    return bool(re.search(r"\d(?:-|a|b|rc|\.dev)", text or ""))


def satisfies_py(have: str, spec: str) -> Optional[bool]:
    """PEP 440 subset. None when the specifier is not understood."""
    v = version(have)
    for part in [p.strip() for p in spec.split(",") if p.strip()]:
        m = re.match(r"(==|!=|<=|>=|~=|<|>|===)\s*([\w.*+!-]+)$", part)
        if not m:
            return None
        op, raw = m.groups()
        w, n = version(raw), len(re.findall(r"\d+", raw.split("*")[0]))
        if "*" in raw or op == "~=":
            k = n if "*" in raw else n - 1
            same = v[:k] == w[:k]
            ok = {"==": same, "!=": not same, "~=": same and v >= w}.get(op)
            if ok is None:
                return None
        else:
            ok = {"==": v == w, "===": v == w, "!=": v != w, "<=": v <= w, ">=": v >= w, "<": v < w, ">": v > w}[op]
        if not ok:
            return False
    return True


def satisfies_node(have: str, spec: str) -> Optional[bool]:
    """npm range subset: ``||``, comparators, ^, ~, x-ranges and hyphen ranges. None when not understood."""
    v = version(have)
    spec = spec.strip()
    if spec in ("", "*", "latest", "x"):
        return True
    if re.match(r"(workspace:|file:|link:|git|https?:|npm:|github:|[\w-]+/)", spec):
        return None
    for alt in spec.split("||"):
        alt = re.sub(r"^\s*(\S+)\s+-\s+(\S+)\s*$", r">=\1 <=\2", alt)
        alt = re.sub(r"([<>=~^]+)\s+", r"\1", alt.strip())
        good = True
        for c in alt.split():
            m = re.match(r"(\^|~|>=|<=|>|<|=)?v?(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?", c)
            if not m:
                return None
            op, parts = m.group(1) or "=", [p for p in m.groups()[1:] if p is not None and p not in "xX*"]
            w = tuple(([int(p) for p in parts] + [0, 0, 0])[:3])
            if op == "^":
                k = next((i for i, x in enumerate(w) if x), max(0, len(parts) - 1))
                ok = v >= w and v[:k + 1] == w[:k + 1]
            elif op == "~":
                k = min(2, max(1, len(parts)))
                ok = v >= w and v[:k] == w[:k]
            elif op == "=":
                ok = v[:len(parts)] == w[:len(parts)]
            elif op == "<=" and len(parts) < 3:
                ok = v[:len(parts)] <= w[:len(parts)]
            elif op == ">" and len(parts) < 3:
                ok = v[:len(parts)] > w[:len(parts)]
            else:
                ok = {">=": v >= w, "<=": v <= w, ">": v > w, "<": v < w}[op]
            good = good and ok
        if good:
            return True
    return False


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement(line: str) -> Optional[Tuple[str, str, str]]:
    m = re.match(r"\s*([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*\(?([^;#)]*)\)?\s*(;[^#]*)?", line)
    return (norm(m.group(1)), m.group(2).strip(), (m.group(3) or "").strip("; ")) if m and not line.strip().startswith(("-", "#")) else None


def python_requirements(repo: Repo) -> Tuple[Dict[str, Tuple[str, str]], Optional[str], bool]:
    """({distribution: (specifier, file)}, requires-python, whether any manifest exists)."""
    out: Dict[str, Tuple[str, str]] = {}
    needs, found = None, False
    for f in repo.files:
        if re.match(r"requirements[^/]*\.txt$", f):
            found = True
            for line in repo.text_or_empty(f).splitlines():
                q = _requirement(line)
                if q and "://" not in line:
                    out[q[0]] = (q[1], f)
    text = repo.text_or_empty("pyproject.toml") if "pyproject.toml" in repo.files else ""
    if text:
        found = True
        data: Dict[str, Any] = {}
        try:
            import tomllib
            data = tomllib.loads(text)
        except ImportError:                                   # Python < 3.11: the two common shapes only
            m = re.search(r"(?ms)^\[project\].*?^dependencies\s*=\s*\[(.*?)^?\s*\]", text)
            data = {"project": {"dependencies": re.findall(r"[\"']([^\"']+)[\"']", m.group(1)) if m else []}}
            m = re.search(r"(?m)^requires-python\s*=\s*[\"']([^\"']+)", text)
            if m:
                data["project"]["requires-python"] = m.group(1)
        except ValueError:
            data = {}
        pr = data.get("project") or {}
        needs = pr.get("requires-python")
        groups = [pr.get("dependencies") or []] + list((pr.get("optional-dependencies") or {}).values()) + \
            [[x for x in g if isinstance(x, str)] for g in (data.get("dependency-groups") or {}).values()]
        for g in groups:
            for line in g:
                q = _requirement(line)
                if q:
                    out[q[0]] = (q[1], "pyproject.toml")
        poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
        for k, v in poetry.items():
            if k.lower() != "python":
                out[norm(k)] = ("", "pyproject.toml")
    for f in ("setup.py", "setup.cfg", "Pipfile"):
        if f in repo.files:
            found = True
            for q in re.findall(r"[\"'\n]\s*([A-Za-z][\w.-]+)\s*(?:[<>=!~][^\"'\n;]*)?(?=[\"';\n])", repo.text_or_empty(f)):
                out.setdefault(norm(q), ("", f))
    return out, needs, found


PROBE = r"""
import importlib.metadata as m, importlib.util, json, sys
dists, mods = json.loads(sys.argv[1])
out = {"python": "%d.%d.%d" % sys.version_info[:3], "dist": {}, "mod": {}, "provides": {}}
for d in dists:
    try: out["dist"][d] = m.version(d)
    except m.PackageNotFoundError: out["dist"][d] = None
for x in mods:
    try: out["mod"][x] = importlib.util.find_spec(x) is not None
    except (ImportError, ValueError): out["mod"][x] = False
if hasattr(m, "packages_distributions"):
    p = m.packages_distributions()
    out["provides"] = {x: p.get(x, []) for x in mods}
print(json.dumps(out))
"""


def _probe(repo: Repo, dists: List[str], mods: List[str]) -> Dict[str, Any]:
    """Ask the project's interpreter what is installed. ``-I`` keeps repository files off its import path."""
    try:
        return json.loads(run_limited([python_for(repo.root), "-I", "-c", PROBE, json.dumps([dists, mods])], repo.root, 60)["out"])
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _add(out: List[Dict[str, Any]], kind: str, severity: str, package: str, detail: str, remedy: str, files=()) -> None:
    out.append({"kind": kind, "severity": severity, "package": package, "detail": detail, "remedy": remedy, "files": list(files)[:6]})


def python_findings(repo: Repo, out: List[Dict[str, Any]]) -> None:
    ext = {k: [f for f in v if f.endswith(".py")] for k, v in repo.external().items()}
    ext = {k: v for k, v in ext.items() if v}
    declared, needs, manifest = python_requirements(repo)
    info = _probe(repo, sorted(declared), sorted(ext))
    have = info.get("python") or "%d.%d.%d" % sys.version_info[:3]
    now = version(have)[:2]
    if needs and satisfies_py(have, needs) is False:
        _add(out, "runtime", "error", "python", "the project needs Python %s but %s is used" % (needs, have), "use a Python version in that range")
    for mod, files in sorted(ext.items()):
        names = {norm(mod), norm(DIST.get(mod, mod))} | {norm(x) for x in (info.get("provides") or {}).get(mod, [])}
        installed = (info.get("mod") or {}).get(mod)
        only_tests = all(is_test(f) for f in files)
        if not names & set(declared) and manifest:
            _add(out, "undeclared", "warning" if installed or only_tests else "error", mod, "imported but not declared%s" % (
                "" if installed else " and not installed"), "declare %s in the manifest" % DIST.get(mod, mod), files)
        elif installed is False:
            _add(out, "not installed", "error", mod, "declared or imported, but not installed", "install the declared dependencies", files)
    for d, (spec, f) in sorted(declared.items()):
        got = (info.get("dist") or {}).get(d)
        if got and spec and satisfies_py(got, spec) is False:
            _add(out, "version", "error", d, "%s requires %s%s but %s is installed" % (f, d, spec, got), "install a version matching %s%s" % (d, spec), [f])
    for p, u in sorted(repo.units.items()):
        if u.language != "python":
            continue
        for im in u.imports:
            top = im.module.split(".")[0]
            if im.level == 0 and top in REMOVED and now >= REMOVED[top][0] and not repo.adapter(p).resolve(repo, p, im):
                _add(out, "removed module", "error", top, "%s:%d imports %s, removed in Python %d.%d" % ((p, im.line, top) + REMOVED[top][0]),
                     "use %s" % REMOVED[top][1], [p])
            for n, _ in im.names:
                if (im.module, n) in MOVED and now >= MOVED_IN.get(im.module, (9, 9)):
                    _add(out, "moved name", "error", "%s.%s" % (im.module, n), "%s:%d uses a name that Python %d.%d no longer has there" % (
                        (p, im.line) + now), "import %s from %s" % (MOVED[(im.module, n)][1], MOVED[(im.module, n)][0]), [p])


def node_findings(repo: Repo, out: List[Dict[str, Any]]) -> None:
    try:
        pkg = json.loads(repo.text("package.json"))
    except ValueError as e:
        _add(out, "manifest", "error", "package.json", "does not parse: %s" % e, "repair the JSON")
        return
    except OSError:
        return
    if not isinstance(pkg, dict):
        return
    node = tool("node")
    have = ""
    if node:
        try:
            have = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    want = (pkg.get("engines") or {}).get("node")
    if want and have and satisfies_node(have, want) is False:
        _add(out, "runtime", "error", "node", "the project needs Node %s but %s is used" % (want, have), "use a Node version in that range")
    deps = {**(pkg.get("peerDependencies") or {}), **(pkg.get("devDependencies") or {}), **(pkg.get("dependencies") or {})}
    opt = set((pkg.get("optionalDependencies") or {})) | {k for k, v in (pkg.get("peerDependenciesMeta") or {}).items() if v.get("optional")}

    def installed(name: str) -> Optional[Dict[str, Any]]:
        try:
            with open(os.path.join(repo.root, "node_modules", name, "package.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None
    ext = {k: [f for f in v if not f.endswith((".py", ".go", ".rs"))] for k, v in repo.external().items()}
    for name, files in sorted(ext.items()):
        if files and name not in deps and name not in opt:
            _add(out, "undeclared", "warning" if installed(name) else "error", name, "imported but not declared in package.json%s" % (
                "" if installed(name) else " and not installed"), "declare it, or remove the import", files)
    if deps and not os.path.isdir(os.path.join(repo.root, "node_modules")):
        _add(out, "not installed", "error", "node_modules", "%d declared package(s) are not installed" % len(deps), "npm ci")
    else:
        for name, spec in sorted(deps.items()):
            d = installed(name)
            if d is None:
                if name not in opt and name not in (pkg.get("peerDependencies") or {}):
                    _add(out, "not installed", "error", name, "declared as %s but not installed" % spec, "npm ci")
                continue
            if satisfies_node(str(d.get("version")), str(spec)) is False:
                _add(out, "version", "error", name, "package.json asks for %s but %s is installed" % (spec, d.get("version")), "npm install")
            w = (d.get("engines") or {}).get("node") if isinstance(d.get("engines"), dict) else None
            if w and have and satisfies_node(have, w) is False:
                _add(out, "runtime", "warning", name, "%s %s needs Node %s; %s is used" % (name, d.get("version"), w, have), "upgrade Node or pin an older %s" % name)
            for peer, ps in (d.get("peerDependencies") or {}).items():
                q = installed(peer)
                if q is None:
                    if not ((d.get("peerDependenciesMeta") or {}).get(peer) or {}).get("optional"):
                        _add(out, "peer", "warning", peer, "%s needs the peer %s@%s, which is not installed" % (name, peer, ps), "install %s@%s" % (peer, ps))
                elif satisfies_node(str(q.get("version")), str(ps)) is False:
                    _add(out, "peer", "error", peer, "%s %s needs %s@%s but %s is installed" % (name, d.get("version"), peer, ps, q.get("version")),
                         "align the versions of %s and %s" % (name, peer))
    try:
        lock = json.loads(repo.text("package-lock.json"))["packages"][""]
        want_l = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        got_l = {**(lock.get("dependencies") or {}), **(lock.get("devDependencies") or {})}
        drift = sorted(k for k in set(want_l) | set(got_l) if want_l.get(k) != got_l.get(k))
        if drift:
            _add(out, "lock file", "error", ", ".join(drift[:5]), "package-lock.json is out of step with package.json (npm ci will refuse)", "npm install")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    esm = pkg.get("type") == "module"
    for p, u in sorted(repo.units.items()):
        if u.language != "javascript":
            continue
        is_esm = p.endswith(".mjs") or (esm and not p.endswith(".cjs"))
        text = repo.text(p)
        if is_esm and re.search(r"(?m)^\s*(?:(?:const|let|var)\s[^=\n]+=\s*require\(|module\.exports\s*=)", text) and "createRequire" not in text:
            _add(out, "module system", "error", p, "uses require/module.exports but is loaded as an ES module", "rename it to .cjs or use import/export", [p])
        elif not is_esm and re.search(r"(?m)^(?:import\s+[\w{*]|export\s+(?:default|const|function|class|\{))", text) and not re.search(
                r"babel|typescript|esbuild|vite|webpack|jest|next|react-scripts", json.dumps(deps)) and version(have) < (22, 7):
            _add(out, "module system", "error", p, "uses import/export but package.json does not set \"type\": \"module\"", 'set "type": "module" or rename it to .mjs', [p])


def native_findings(repo: Repo, out: List[Dict[str, Any]]) -> None:
    if "go.mod" in repo.files:
        text = repo.text_or_empty("go.mod")
        req = set(re.findall(r"(?m)^\s*(?:require\s+)?([\w.-]+\.[\w./-]+)\s+v", text))
        for name, files in repo.external().items():
            fs = [f for f in files if f.endswith(".go")]
            if fs and not any(name == r or name.startswith(r + "/") for r in req):
                _add(out, "undeclared", "error", name, "imported but not required in go.mod", "go get %s" % name, fs)
        m = re.search(r"(?m)^go\s+([\d.]+)", text)
        if m and tool("go"):
            try:
                have = subprocess.run([tool("go"), "env", "GOVERSION"], capture_output=True, text=True, timeout=20,
                                      env={**os.environ, "GOTOOLCHAIN": "local"}, cwd="/" if os.name != "nt" else None).stdout.strip()[2:]
                if have and version(have) < version(m.group(1)):
                    _add(out, "runtime", "error", "go", "go.mod needs Go %s but %s is installed" % (m.group(1), have), "upgrade Go")
            except (OSError, subprocess.SubprocessError):
                pass


def diagnose(repo: Repo) -> List[Dict[str, Any]]:
    """Findings, errors first. Each has a kind, the evidence and a remedy for the owner to decide on."""
    out: List[Dict[str, Any]] = []
    if any(u.language == "python" for u in repo.units.values()):
        python_findings(repo, out)
    if "package.json" in repo.files:
        node_findings(repo, out)
    native_findings(repo, out)
    return sorted(out, key=lambda f: (f["severity"] != "error", f["kind"], f["package"]))
