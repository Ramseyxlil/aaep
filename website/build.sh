#!/usr/bin/env bash
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
# AAEP website build script.

set -e

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/website/src"
DIST="$ROOT/website/dist"
export ROOT

log() { echo "[build] $1"; }
warn() { echo "[warn]  $1"; }
err() { echo "[err]   $1" >&2; }

CLEAN=0
NO_DEMO=0
for arg in "$@"; do
  case "$arg" in
    --clean) CLEAN=1 ;;
    --no-demo) NO_DEMO=1 ;;
  esac
done

if ! python3 -c "import markdown" 2>/dev/null; then
  warn "python markdown package not found; installing..."
  python3 -m pip install markdown 2>/dev/null \
    || python3 -m pip install --user markdown 2>/dev/null \
    || python3 -m pip install --break-system-packages markdown 2>/dev/null \
    || { err "Could not install markdown package"; exit 1; }
fi

if [[ "$CLEAN" -eq 1 ]]; then
  log "Cleaning $DIST"
  rm -rf "$DIST"
fi

mkdir -p "$DIST"

# The demo page is a React bundle, so it needs Node where the rest of this
# script needs Python. It is built here, after any --clean and before anything
# else writes into dist, because its bundler empties its own output directory.
#
# --no-demo is for a docs-only local build. It is not for CI: a site that
# ships without the demo ships a dead link from the front page, and
# scripts/check-site-links would catch that only if somebody ran it.
DEMO_SRC="$ROOT/examples/subscribers/web-subscriber-react"
if [[ "$NO_DEMO" -eq 1 ]]; then
  warn "Skipping the demo page (--no-demo). The site will have a dead link to /demo/."
elif ! command -v npm >/dev/null 2>&1; then
  err "npm is required to build the demo page at /demo/."
  err "Install Node, or pass --no-demo for a docs-only build."
  exit 1
else
  log "Building the subscriber demo page"
  if [[ ! -d "$DEMO_SRC/node_modules" ]]; then
    log "  installing the subscriber's dependencies"
    ( cd "$DEMO_SRC" && npm ci --silent )
  fi
  ( cd "$DEMO_SRC" && npm run build:demo --silent )
  if [[ ! -f "$DIST/demo/index.html" ]]; then
    err "The demo build reported success but wrote no $DIST/demo/index.html."
    exit 1
  fi
  log "  ✓ demo/index.html"
fi

log "Copying static assets"
mkdir -p "$DIST/styles"
cp "$SRC/styles/main.css" "$DIST/styles/main.css"
cp "$SRC/index.html" "$DIST/index.html"
cp "$SRC/404.html" "$DIST/404.html"

log "Writing CNAME for custom domain"
echo "aaep-protocol.org" > "$DIST/CNAME"

log "Building .well-known/"
mkdir -p "$DIST/.well-known"

# Copy any checked-in .well-known files (security.txt and friends) first, so
# the generated entries below can still override a same-named file.
if [[ -d "$SRC/.well-known" ]]; then
  for wk in "$SRC/.well-known/"*; do
    [[ -e "$wk" ]] || continue
    cp "$wk" "$DIST/.well-known/"
    log "  copied .well-known/$(basename "$wk")"
  done
fi

echo "https://raw.githubusercontent.com/Ramseyxlil/aaep/main/funding.json" > "$DIST/.well-known/funding-manifest-urls"

# .nojekyll stops GitHub Pages running the output through Jekyll, which would
# otherwise drop every path beginning with a dot, including .well-known/.
touch "$DIST/.nojekyll"
cp "$ROOT/funding.json" "$DIST/funding.json"

if [[ -d "$ROOT/schemas" ]]; then
  log "Copying JSON schemas to /schemas/v1/"
  mkdir -p "$DIST/schemas/v1"
  cp -r "$ROOT/schemas/"* "$DIST/schemas/v1/"
fi

log "Rendering markdown content..."

python3 << 'PYEOF'
import os
import re
from pathlib import Path
import markdown

ROOT = Path(os.environ["ROOT"])
DIST = ROOT / "website" / "dist"
TEMPLATE_PATH = ROOT / "website" / "src" / "_template.html"

SITE_BASE = "https://aaep-protocol.org"

GITHUB_REPO_BASE = "https://github.com/Ramseyxlil/aaep/tree/main/"
GITHUB_BLOB_BASE = "https://github.com/Ramseyxlil/aaep/blob/main/"

NON_RENDERED_REPO_DIRS = [
    "examples",
    "conformance",
    "tools",
    ".github",
]

NON_RENDERED_REPO_FILES = [
    "README.md", "README.html",
    "CHANGELOG.md", "CHANGELOG.html",
    "LICENSE", "LICENSE.md",
    "LICENSE-MIT", "LICENSE-MIT.md",
    "LICENSE-CC-BY-4.0", "LICENSE-CC-BY-4.0.md",
    "NOTICE", "NOTICE.md",
    "CITATION.cff",
    "DEPLOYMENT.md", "DEPLOYMENT.html",
]

RELOCATED_REPO_DIRS = {
    "schemas/core": "/schemas/v1/core",
    "schemas/handshake": "/schemas/v1/handshake",
    "schemas/context": "/schemas/v1/context",
    "schemas": "/schemas/v1",
}

RENDERED_SECTIONS = {"spec", "guides", "governance"}

template = TEMPLATE_PATH.read_text(encoding="utf-8")

md = markdown.Markdown(
    extensions=[
        "fenced_code", "tables", "toc", "attr_list",
        "def_list", "abbr", "footnotes", "codehilite",
    ],
    extension_configs={
        "codehilite": {"css_class": "code", "guess_lang": False},
        "toc": {"permalink": False},
    },
)

SOURCE_DIRS = {
    "spec": ROOT / "spec",
    "guides": ROOT / "guides",
    "governance": ROOT / "governance",
}

def file_title(path: Path) -> str:
    name = path.stem
    name = re.sub(r"^\d+[-_]", "", name)
    name = name.replace("-", " ").replace("_", " ")
    return name.title()

unresolved_links = []

def rewrite_links(html: str, source_section: str) -> str:
    def replace_non_rendered(match):
        href = match.group(1)
        stripped = re.sub(r"^(\.\./)+", "", href)
        for non_rendered in NON_RENDERED_REPO_DIRS:
            if stripped == non_rendered or stripped.startswith(non_rendered + "/"):
                if stripped.endswith("/") or "." not in stripped.split("/")[-1]:
                    return f'href="{GITHUB_REPO_BASE}{stripped}"'
                return f'href="{GITHUB_BLOB_BASE}{stripped}"'
        return match.group(0)

    html = re.sub(
        r'href="((?:\.\./)+(?:' + "|".join(NON_RENDERED_REPO_DIRS) + r')[^"]*)"',
        replace_non_rendered, html,
    )

    def replace_relocated(match):
        href = match.group(1)
        stripped = re.sub(r"^(\.\./)+", "", href)
        for src, dst in sorted(RELOCATED_REPO_DIRS.items(), key=lambda kv: -len(kv[0])):
            if stripped == src:
                return f'href="{dst}/"'
            if stripped.startswith(src + "/"):
                tail = stripped[len(src):]
                return f'href="{dst}{tail}"'
        return match.group(0)

    if RELOCATED_REPO_DIRS:
        relocated_pattern = (
            r'href="((?:\.\./)+(?:'
            + "|".join(re.escape(k) for k in RELOCATED_REPO_DIRS.keys())
            + r')[^"]*)"'
        )
        html = re.sub(relocated_pattern, replace_relocated, html)

    def replace_cross_section(match):
        href = match.group(1)
        stripped = re.sub(r"^(\.\./)+", "", href)
        for section in RENDERED_SECTIONS:
            if stripped == section or stripped.startswith(section + "/"):
                return f'href="/{stripped}"'
        return match.group(0)

    html = re.sub(
        r'href="((?:\.\./)+(?:' + "|".join(RENDERED_SECTIONS) + r')[^"]*)"',
        replace_cross_section, html,
    )

    def replace_root_file(match):
        href = match.group(1)
        stripped = re.sub(r"^(\.\./)+", "", href)
        base = re.split(r'[#?]', stripped)[0]
        github_path = base.replace(".html", ".md") if base.endswith(".html") else base
        if base in NON_RENDERED_REPO_FILES or github_path in NON_RENDERED_REPO_FILES:
            return f'href="{GITHUB_BLOB_BASE}{github_path}"'
        return match.group(0)

    html = re.sub(
        r'href="((?:\.\./)+(?:README|CHANGELOG|LICENSE|NOTICE|CITATION|DEPLOYMENT)[^"]*)"',
        replace_root_file, html,
    )

    html = re.sub(
        r'href="((?!https?://|mailto:|#)[^"]*?)\.md(#[^"]*)?"',
        lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"',
        html,
    )
    html = re.sub(
        r'href="(https?://aaep-protocol\.org/[^"]*?)\.md(#[^"]*)?"',
        lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"',
        html,
    )

    # Collect relative links that climb above the section root, which are the
    # ones that cannot resolve once the page is served. A link like
    # "../02-terminology.html" from spec/appendix/ resolves correctly and is
    # not a problem; flagging every "../" was reporting ~167 working links as
    # suspicious on every build. Full link and anchor checking is
    # scripts/check-site-links, which resolves against the built output.
    depth = source_section.count("/")
    for candidate in re.findall(r'href="((?:\.\./)+[^"]+)"', html):
        climbs = len(re.findall(r"\.\./", candidate))
        if climbs > depth:
            unresolved_links.append((source_section, candidate))

    return html

def canonical_for(out_path: Path) -> str:
    """The absolute URL this output file will be served at."""
    rel = out_path.relative_to(DIST).as_posix()
    # A directory index is served at the directory URL, not at index.html.
    if rel.endswith("/index.html"):
        rel = rel[: -len("index.html")]
    elif rel == "index.html":
        rel = ""
    return f"{SITE_BASE}/{rel}"


def render_md(md_path: Path, out_path: Path, section: str, breadcrumb: str):
    md.reset()
    content_md = md_path.read_text(encoding="utf-8")
    first_h1 = re.search(r"^#\s+(.+)$", content_md, re.MULTILINE)
    page_title = first_h1.group(1).strip() if first_h1 else file_title(md_path)
    content_html = md.convert(content_md)
    content_html = rewrite_links(content_html, f"{section}/{md_path.name}")
    output = (
        template
        .replace("{{PAGE_TITLE}}", page_title)
        .replace("{{SECTION}}", section)
        .replace("{{BREADCRUMB}}", breadcrumb)
        .replace("{{CANONICAL}}", canonical_for(out_path))
        .replace("{{CONTENT}}", content_html)
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(output, encoding="utf-8")

rendered_count = 0
section_pages = {}

for section_name, source_dir in SOURCE_DIRS.items():
    if not source_dir.exists():
        continue
    section_pages[section_name] = []
    out_section = DIST / section_name
    out_section.mkdir(parents=True, exist_ok=True)
    for md_path in sorted(source_dir.rglob("*.md")):
        rel = md_path.relative_to(source_dir)
        out_rel = rel.with_suffix(".html")
        out_path = out_section / out_rel
        content_md = md_path.read_text(encoding="utf-8")
        first_h1 = re.search(r"^#\s+(.+)$", content_md, re.MULTILINE)
        page_title = first_h1.group(1).strip() if first_h1 else file_title(md_path)
        breadcrumb = f'<a href="/">Home</a> / <a href="/{section_name}/">{section_name.title()}</a> / {page_title}'
        render_md(md_path, out_path, section_name, breadcrumb)
        rendered_count += 1
        rel_url = f"/{section_name}/{out_rel.as_posix()}"
        section_pages[section_name].append((page_title, rel_url, str(rel)))

for section_name, pages in section_pages.items():
    if not pages:
        continue
    out_index = DIST / section_name / "index.html"
    section_title = section_name.title()
    items_html = "\n".join(
        f'<li><a href="{url}">{title}</a> <span class="path">{path}</span></li>'
        for title, url, path in pages
    )
    content_html = f"""
<h1>{section_title}</h1>
<p>The following {section_title.lower()} pages are available:</p>
<ul class="page-index">
{items_html}
</ul>
"""
    breadcrumb = f'<a href="/">Home</a> / {section_title}'
    output = (
        template
        .replace("{{PAGE_TITLE}}", section_title)
        .replace("{{SECTION}}", section_name)
        .replace("{{BREADCRUMB}}", breadcrumb)
        .replace("{{CANONICAL}}", canonical_for(out_index))
        .replace("{{CONTENT}}", content_html)
    )
    out_index.write_text(output, encoding="utf-8")
    rendered_count += 1

# Index pages for subdirectories inside a rendered section, so that
# /guides/patterns/ and /governance/proposals/ resolve instead of 404ing.
# Pages link to those directories by name, and a static host serves a
# directory only when it contains an index.html.
for section_name, pages in section_pages.items():
    subdirs: dict[str, list[tuple[str, str, str]]] = {}
    for title, url, rel_path in pages:
        parts = rel_path.replace("\\", "/").split("/")
        if len(parts) < 2:
            continue
        subdirs.setdefault(parts[0], []).append((title, url, "/".join(parts[1:])))

    for subdir_name, subdir_pages in sorted(subdirs.items()):
        out_index = DIST / section_name / subdir_name / "index.html"
        if out_index.exists():
            continue
        out_index.parent.mkdir(parents=True, exist_ok=True)
        pretty = subdir_name.replace("-", " ").replace("_", " ").title()
        items_html = "\n".join(
            f'<li><a href="{url}">{title}</a> <span class="path">{path}</span></li>'
            for title, url, path in sorted(subdir_pages)
        )
        content_html = f"""
<h1>{pretty}</h1>
<p>The following {pretty.lower()} pages are available:</p>
<ul class="page-index">
{items_html}
</ul>
<p><a href="/{section_name}/">Back to {section_name.title()}</a></p>
"""
        breadcrumb = (
            f'<a href="/">Home</a> / '
            f'<a href="/{section_name}/">{section_name.title()}</a> / {pretty}'
        )
        output = (
            template
            .replace("{{PAGE_TITLE}}", f"{section_name.title()}: {pretty}")
            .replace("{{SECTION}}", section_name)
            .replace("{{BREADCRUMB}}", breadcrumb)
            .replace("{{CANONICAL}}", canonical_for(out_index))
            .replace("{{CONTENT}}", content_html)
        )
        out_index.write_text(output, encoding="utf-8")
        rendered_count += 1

schemas_dir = DIST / "schemas" / "v1"
if schemas_dir.exists():
    # Main /schemas/v1/ index listing every schema
    schema_files = sorted(list(schemas_dir.rglob("*.json")) + list(schemas_dir.rglob("*.jsonld")))
    items = []
    for sf in schema_files:
        rel = sf.relative_to(schemas_dir)
        items.append(f'<li><a href="/schemas/v1/{rel.as_posix()}">{rel.as_posix()}</a></li>')
    items_html = "\n".join(items)
    content_html = f"""
<h1>JSON Schemas (v1)</h1>
<p>Canonical AAEP v1 JSON Schemas. Each schema's <code>$id</code> matches its URL on this site.</p>
<ul class="page-index">
{items_html}
</ul>
"""
    breadcrumb = '<a href="/">Home</a> / Schemas v1'
    output = (
        template
        .replace("{{PAGE_TITLE}}", "JSON Schemas v1")
        .replace("{{SECTION}}", "schemas")
        .replace("{{BREADCRUMB}}", breadcrumb)
        .replace("{{CANONICAL}}", canonical_for(schemas_dir / "index.html"))
        .replace("{{CONTENT}}", content_html)
    )
    (schemas_dir / "index.html").write_text(output, encoding="utf-8")
    rendered_count += 1

    # Per-subdirectory indexes for /schemas/v1/core/, /handshake/, /context/, etc.
    for subdir in sorted([d for d in schemas_dir.iterdir() if d.is_dir()]):
        sub_files = sorted(list(subdir.rglob("*.json")) + list(subdir.rglob("*.jsonld")))
        if not sub_files:
            continue
        sub_name = subdir.name
        sub_items = []
        for sf in sub_files:
            rel = sf.relative_to(subdir)
            sub_items.append(f'<li><a href="/schemas/v1/{sub_name}/{rel.as_posix()}">{rel.as_posix()}</a></li>')
        sub_items_html = "\n".join(sub_items)
        sub_content = f"""
<h1>JSON Schemas: {sub_name}</h1>
<p>AAEP v1 JSON Schemas in the <code>{sub_name}</code> category. Each schema's <code>$id</code> matches its URL on this site.</p>
<ul class="page-index">
{sub_items_html}
</ul>
<p><a href="/schemas/v1/">← Back to all schemas</a></p>
"""
        sub_breadcrumb = f'<a href="/">Home</a> / <a href="/schemas/v1/">Schemas v1</a> / {sub_name}'
        sub_output = (
            template
            .replace("{{PAGE_TITLE}}", f"Schemas v1: {sub_name}")
            .replace("{{SECTION}}", "schemas")
            .replace("{{BREADCRUMB}}", sub_breadcrumb)
            .replace("{{CANONICAL}}", canonical_for(subdir / "index.html"))
            .replace("{{CONTENT}}", sub_content)
        )
        (subdir / "index.html").write_text(sub_output, encoding="utf-8")
        rendered_count += 1

redirect_count = 0
for src, dst in RELOCATED_REPO_DIRS.items():
    src_dir = DIST / src
    if (src_dir / "index.html").exists():
        continue
    src_dir.mkdir(parents=True, exist_ok=True)
    stub = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Redirecting to {dst}/: AAEP</title>
<meta http-equiv="refresh" content="0; url={dst}/">
<link rel="canonical" href="{dst}/">
</head>
<body>
<main>
<p>This page has moved to <a href="{dst}/">{dst}/</a>.</p>
</main>
</body>
</html>"""
    (src_dir / "index.html").write_text(stub, encoding="utf-8")
    redirect_count += 1

print(f"  Rendered {rendered_count} HTML pages")
print(f"  Generated {redirect_count} redirect stubs")

if unresolved_links:
    print(f"\n  ⚠ {len(unresolved_links)} link(s) climb above the site root:")
    for section, link in unresolved_links[:20]:
        print(f"      {section}: {link}")
    if len(unresolved_links) > 20:
        print(f"      ... and {len(unresolved_links) - 20} more")
    print("\n  Run scripts/check-site-links for the full report.")
else:
    print("  ✓ No link climbs above the site root")
    print("    (run scripts/check-site-links to verify every link and anchor)")
PYEOF

log "Validating output structure"
for f in index.html 404.html styles/main.css CNAME .nojekyll .well-known/security.txt .well-known/funding-manifest-urls funding.json; do
  if [[ -f "$DIST/$f" ]]; then
    log "  ✓ $f"
  else
    err "  MISSING: $f"
    exit 1
  fi
done

log "Checking security.txt has not expired"
python3 - "$DIST/.well-known/security.txt" <<'PYEOF'
import datetime
import re
import sys

path = sys.argv[1]
text = open(path, encoding="utf-8").read()
match = re.search(r"^Expires:\s*(\S+)\s*$", text, re.MULTILINE)
if not match:
    print("[err]   security.txt has no Expires field (RFC 9116 requires one)")
    raise SystemExit(1)
expires = datetime.datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
now = datetime.datetime.now(datetime.timezone.utc)
if expires <= now:
    print(f"[err]   security.txt expired on {expires.date()}; update the Expires field")
    raise SystemExit(1)
days = (expires - now).days
print(f"[build]   ✓ security.txt valid for {days} more days (expires {expires.date()})")
if days < 30:
    print("[warn]  security.txt expires in under 30 days; refresh it soon")
PYEOF

log "Build complete."
log "Preview: open $DIST/index.html"
