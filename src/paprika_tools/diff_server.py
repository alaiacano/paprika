"""
paprika-diff: Side-by-side web diff viewer for two slim recipe directories.

Usage:
    paprika-diff <before_dir> <after_dir> [--port 8765]

Accepts either a decoded dir (containing slim/) or a slim/ dir directly.
Opens a browser at http://localhost:<port>.
"""

import argparse
import difflib
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Timer
from urllib.parse import unquote

import yaml


EDITABLE_FIELDS = [
    "name", "description", "ingredients", "directions",
    "notes", "categories", "servings", "prep_time", "cook_time", "total_time",
]
TEXT_FIELDS = {"description", "ingredients", "directions", "notes"}


# ---------------------------------------------------------------------------
# Data loading and diff computation
# ---------------------------------------------------------------------------

def _find_slim_dir(path: Path) -> Path:
    if (path / "_metadata.json").exists():
        return path
    slim = path / "slim"
    if slim.is_dir():
        return slim
    raise FileNotFoundError(f"No slim/ directory found at {path} or {path / 'slim'}")


def _load_recipes(slim_dir: Path) -> dict[str, dict]:
    recipes = {}
    errors = []
    for p in sorted(slim_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            errors.append((p.name, str(exc).split("\n")[0]))
            continue
        uid = data.get("uid")
        if uid:
            recipes[uid] = data
    if errors:
        print(f"Warning: {len(errors)} file(s) in {slim_dir} failed to parse and were skipped:")
        for name, msg in errors:
            print(f"  {name}: {msg}")
        print("Tip: these files likely have broken YAML quoting from manual edits.")
        print("     Re-run paprika-slim to regenerate them with literal block scalars (|).")
    return recipes


def _text_diff(before: str, after: str) -> list[dict]:
    a = (before or "").splitlines()
    b = (after or "").splitlines()
    return [
        {"tag": tag, "before": a[i1:i2], "after": b[j1:j2]}
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes()
    ]


def _field_diff(b_val, a_val, field: str) -> dict:
    if field == "categories":
        bv = b_val if isinstance(b_val, list) else ([] if not b_val else [b_val])
        av = a_val if isinstance(a_val, list) else ([] if not a_val else [a_val])
        return {"type": "list", "changed": bv != av, "before": bv, "after": av}
    if field in TEXT_FIELDS:
        bv, av = (b_val or ""), (a_val or "")
        changed = bv != av
        return {
            "type": "text", "changed": changed, "before": bv, "after": av,
            "diff": _text_diff(bv, av) if changed else [],
        }
    bv, av = str(b_val or ""), str(a_val or "")
    return {"type": "simple", "changed": bv != av, "before": bv, "after": av}


def build_index(before: dict, after: dict) -> list[dict]:
    result = []
    for uid in set(before) | set(after):
        b, a = before.get(uid), after.get(uid)
        if b and a:
            changed = [f for f in EDITABLE_FIELDS if _field_diff(b.get(f), a.get(f), f)["changed"]]
            status, n_changed = ("changed" if changed else "same"), len(changed)
        else:
            status, n_changed = ("removed" if b else "added"), 0
        result.append({"uid": uid, "name": (a or b).get("name", uid), "status": status, "n_changed": n_changed})
    result.sort(key=lambda r: r["name"].lower())
    return result


def get_diff(uid: str, before: dict, after: dict) -> dict | None:
    b, a = before.get(uid), after.get(uid)
    if not b and not a:
        return None
    fields = {f: _field_diff((b or {}).get(f), (a or {}).get(f), f) for f in EDITABLE_FIELDS}
    n_changed = sum(1 for v in fields.values() if v["changed"])
    if not a:
        status = "removed"
    elif not b:
        status = "added"
    else:
        status = "changed" if n_changed else "same"
    return {"uid": uid, "name": (a or b).get("name", uid), "status": status, "n_changed": n_changed, "fields": fields}


# ---------------------------------------------------------------------------
# HTML (single-page app, no external deps)
# ---------------------------------------------------------------------------

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Paprika Diff</title>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: #f0f0f2; color: #222;
  height: 100vh; display: flex; flex-direction: column; overflow: hidden;
}
#header {
  background: #1e1e2e; color: #cdd6f4;
  padding: 10px 18px; display: flex; align-items: center; gap: 14px; flex-shrink: 0;
}
#header h1 { font-size: 15px; font-weight: 600; }
#dirs { font-size: 12px; color: #7f849c; font-family: monospace; }
#layout { display: flex; flex: 1; overflow: hidden; }

/* Sidebar */
#sidebar {
  width: 260px; flex-shrink: 0; background: #fff;
  border-right: 1px solid #ddd; display: flex; flex-direction: column;
}
#search-wrap { padding: 8px; border-bottom: 1px solid #eee; }
#search {
  width: 100%; padding: 6px 10px; border: 1px solid #ccc;
  border-radius: 5px; font-size: 13px; outline: none;
}
#search:focus { border-color: #888; }
#filter-bar {
  padding: 5px 10px; border-bottom: 1px solid #eee;
  display: flex; align-items: center; gap: 6px; font-size: 12px; color: #666;
}
#filter-bar label { cursor: pointer; display: flex; align-items: center; gap: 4px; }
#count { margin-left: auto; color: #bbb; font-size: 11px; }
#recipe-list { overflow-y: auto; flex: 1; }

.item {
  padding: 8px 12px; cursor: pointer; border-bottom: 1px solid #f5f5f5;
  display: flex; align-items: center; gap: 8px;
  font-size: 13px; line-height: 1.3; user-select: none;
}
.item:hover { background: #f9f9f9; }
.item.selected { background: #e8f0fe; }
.dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; margin-top: 1px; }
.item.changed .dot { background: #f59e0b; }
.item.same    .dot { background: #d1d5db; }
.item.added   .dot { background: #22c55e; }
.item.removed .dot { background: #ef4444; }
.badge { margin-left: auto; font-size: 11px; color: #f59e0b; font-weight: 600; flex-shrink: 0; }

/* Content */
#content { flex: 1; overflow-y: auto; background: #f0f0f2; }
#placeholder { text-align: center; color: #bbb; font-size: 14px; margin-top: 80px; }
#diff-view { padding: 24px; }

.diff-header { margin-bottom: 14px; }
.diff-header h2 { font-size: 18px; font-weight: 600; }
.diff-header .meta { font-size: 12px; color: #888; margin-top: 3px; }

.toggle-row {
  margin-bottom: 14px; font-size: 12px; color: #888;
  display: flex; align-items: center; gap: 5px; cursor: pointer; user-select: none;
}
.toggle-row input { cursor: pointer; }

.field-block { margin-bottom: 14px; }
.field-block.hidden { display: none; }
.field-name {
  font-size: 10px; font-weight: 700; letter-spacing: 0.1em;
  text-transform: uppercase; color: #999; margin-bottom: 5px;
  display: flex; align-items: center; gap: 6px;
}
.ctag {
  background: #fef3c7; color: #d97706;
  padding: 1px 6px; border-radius: 8px; font-size: 9px; letter-spacing: 0;
}

/* Side-by-side diff table */
table.sdiff {
  width: 100%; border-collapse: collapse;
  font-family: "SF Mono", "Fira Code", ui-monospace, monospace;
  font-size: 12px; border: 1px solid #ddd; border-radius: 6px;
  overflow: hidden; background: #fff;
}
table.sdiff th {
  background: #f7f7f7; color: #888; font-size: 10px; font-weight: 600;
  letter-spacing: 0.07em; padding: 5px 10px; text-align: left;
  border-bottom: 1px solid #eee; width: 50%;
}
table.sdiff th:first-child { border-right: 1px solid #eee; }
table.sdiff td {
  padding: 2px 8px; vertical-align: top;
  white-space: pre-wrap; word-break: break-word; line-height: 1.6; width: 50%;
}
table.sdiff td:first-child { border-right: 1px solid #e8e8e8; }
.del { background: #fff5f5; color: #b91c1c; }
.add { background: #f0fff4; color: #15803d; }
.gap { background: #fafafa; color: #ddd; }

/* Simple field */
.simple-wrap { display: flex; gap: 10px; font-size: 13px; }
.side { flex: 1; padding: 7px 10px; border-radius: 5px; }
.side.b { background: #fff5f5; color: #b91c1c; border: 1px solid #fecaca; }
.side.a { background: #f0fff4; color: #15803d; border: 1px solid #bbf7d0; }
.side.same { background: #f8f8f8; color: #666; border: 1px solid #eee; }

/* Categories */
.list-wrap { display: flex; gap: 10px; }
.list-side { flex: 1; }
.list-label { font-size: 10px; color: #bbb; margin-bottom: 4px; }
.tag {
  display: inline-block; padding: 2px 9px; border-radius: 12px;
  margin: 2px; font-size: 12px;
}
.tag.same { background: #e5e7eb; color: #374151; }
.tag.del  { background: #ffeef0; color: #b91c1c; }
.tag.add  { background: #e6ffed; color: #15803d; }

.no-changes { color: #aaa; font-size: 13px; font-style: italic; padding: 20px 0; }
</style>
</head>
<body>
<div id="header">
  <h1>Paprika Diff</h1>
  <span id="dirs">__BEFORE__ → __AFTER__</span>
</div>
<div id="layout">
  <div id="sidebar">
    <div id="search-wrap">
      <input id="search" type="text" placeholder="Filter recipes…" autocomplete="off">
    </div>
    <div id="filter-bar">
      <label><input type="checkbox" id="chk-changed" checked> Changed only</label>
      <span id="count"></span>
    </div>
    <div id="recipe-list"></div>
  </div>
  <div id="content">
    <div id="placeholder">Select a recipe to view differences</div>
    <div id="diff-view" style="display:none"></div>
  </div>
</div>
<script>
const FIELDS = ["name","description","ingredients","directions","notes","categories","servings","prep_time","cook_time","total_time"];
let allRecipes = [], selectedUid = null, showUnchanged = false;

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

fetch('/api/recipes').then(r => r.json()).then(data => {
  allRecipes = data;
  renderSidebar();
});

document.getElementById('search').addEventListener('input', renderSidebar);
document.getElementById('chk-changed').addEventListener('change', e => {
  changedOnly = e.target.checked; renderSidebar();
});

let changedOnly = true;

function renderSidebar() {
  const q = document.getElementById('search').value.toLowerCase();
  let shown = allRecipes;
  if (q) shown = shown.filter(r => r.name.toLowerCase().includes(q));
  if (changedOnly) shown = shown.filter(r => r.status !== 'same');
  document.getElementById('count').textContent = shown.length + ' / ' + allRecipes.length;
  document.getElementById('recipe-list').innerHTML = shown.map(r =>
    `<div class="item ${r.status}${r.uid === selectedUid ? ' selected' : ''}" data-uid="${esc(r.uid)}">
      <span class="dot"></span>
      <span>${esc(r.name)}</span>
      ${r.status === 'changed' ? `<span class="badge">${r.n_changed}</span>` : ''}
    </div>`
  ).join('');
  document.getElementById('recipe-list').querySelectorAll('.item').forEach(el =>
    el.addEventListener('click', () => selectRecipe(el.dataset.uid))
  );
}

function selectRecipe(uid) {
  selectedUid = uid;
  document.querySelectorAll('.item').forEach(el =>
    el.classList.toggle('selected', el.dataset.uid === uid)
  );
  fetch('/api/diff/' + encodeURIComponent(uid)).then(r => r.json()).then(renderDiff);
}

function renderDiff(d) {
  document.getElementById('placeholder').style.display = 'none';
  const view = document.getElementById('diff-view');
  view.style.display = '';

  const metaText = {
    same: 'No differences',
    added: 'Only in after',
    removed: 'Only in before',
    changed: `${d.n_changed} field${d.n_changed !== 1 ? 's' : ''} changed`,
  }[d.status];

  let html = `<div class="diff-header">
    <h2>${esc(d.name)}</h2>
    <div class="meta">${metaText}</div>
  </div>`;

  if (d.status === 'same') {
    html += `<div class="no-changes">No differences found between the two versions.</div>`;
    view.innerHTML = html; return;
  }

  html += `<label class="toggle-row">
    <input type="checkbox" id="chk-unchanged" ${showUnchanged ? 'checked' : ''}>
    Show unchanged fields
  </label>`;

  for (const field of FIELDS) {
    const f = d.fields[field];
    if (!f) continue;
    const hidden = (!f.changed && !showUnchanged) ? ' hidden' : '';
    const ctag = f.changed ? '<span class="ctag">changed</span>' : '';
    html += `<div class="field-block${hidden}">
      <div class="field-name">${esc(field.replace(/_/g,' '))} ${ctag}</div>
      ${renderField(f)}
    </div>`;
  }

  view.innerHTML = html;
  document.getElementById('chk-unchanged').addEventListener('change', e => {
    showUnchanged = e.target.checked;
    view.querySelectorAll('.field-block').forEach(el => {
      if (!el.querySelector('.ctag')) el.classList.toggle('hidden', !showUnchanged);
    });
  });
}

function renderField(f) {
  if (f.type === 'text')   return renderText(f);
  if (f.type === 'list')   return renderCategories(f);
  return renderSimple(f);
}

function renderText(f) {
  if (!f.changed) {
    const content = f.before ? esc(f.before) : '<em style="color:#ccc">empty</em>';
    return `<table class="sdiff"><tr><td colspan="2" style="color:#999">${content}</td></tr></table>`;
  }
  let rows = '<tr><th>Before</th><th>After</th></tr>';
  for (const {tag, before, after} of f.diff) {
    if (tag === 'equal') {
      for (let i = 0; i < before.length; i++)
        rows += `<tr><td>${esc(before[i])}</td><td>${esc(after[i])}</td></tr>`;
    } else if (tag === 'replace') {
      const n = Math.max(before.length, after.length);
      for (let i = 0; i < n; i++) {
        const bl = i < before.length ? `<td class="del">${esc(before[i])}</td>` : '<td class="gap"> </td>';
        const al = i < after.length  ? `<td class="add">${esc(after[i])}</td>`  : '<td class="gap"> </td>';
        rows += `<tr>${bl}${al}</tr>`;
      }
    } else if (tag === 'delete') {
      for (const line of before)
        rows += `<tr><td class="del">${esc(line)}</td><td class="gap"> </td></tr>`;
    } else if (tag === 'insert') {
      for (const line of after)
        rows += `<tr><td class="gap"> </td><td class="add">${esc(line)}</td></tr>`;
    }
  }
  return `<table class="sdiff">${rows}</table>`;
}

function renderSimple(f) {
  if (!f.changed)
    return `<div class="simple-wrap"><div class="side same">${esc(f.before) || '<em style="color:#ccc">empty</em>'}</div></div>`;
  const b = `<div class="side b">${esc(f.before) || '<em>empty</em>'}</div>`;
  const a = `<div class="side a">${esc(f.after)  || '<em>empty</em>'}</div>`;
  return `<div class="simple-wrap">${b}${a}</div>`;
}

function renderCategories(f) {
  if (!f.changed) {
    const tags = (f.before || []).map(c => `<span class="tag same">${esc(c)}</span>`).join('') || '<em style="color:#ccc">none</em>';
    return `<div>${tags}</div>`;
  }
  const bSet = new Set(f.before || []), aSet = new Set(f.after || []);
  const all = [...new Set([...(f.before || []), ...(f.after || [])])];
  const bTags = all.map(c => `<span class="tag ${aSet.has(c) ? 'same' : 'del'}">${esc(c)}</span>`).join('') || '<em style="color:#ccc">none</em>';
  const aTags = all.map(c => `<span class="tag ${bSet.has(c) ? 'same' : 'add'}">${esc(c)}</span>`).join('') || '<em style="color:#ccc">none</em>';
  return `<div class="list-wrap">
    <div class="list-side"><div class="list-label">Before</div>${bTags}</div>
    <div class="list-side"><div class="list-label">After</div>${aTags}</div>
  </div>`;
}
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Side-by-side web diff viewer for two slim recipe directories."
    )
    parser.add_argument("before", help="Before directory (decoded dir or slim/)")
    parser.add_argument("after",  help="After directory (decoded dir or slim/)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    before_dir = _find_slim_dir(Path(args.before))
    after_dir  = _find_slim_dir(Path(args.after))

    before_recipes = _load_recipes(before_dir)
    after_recipes  = _load_recipes(after_dir)
    index = build_index(before_recipes, after_recipes)

    n_changed = sum(1 for r in index if r["status"] == "changed")
    n_added   = sum(1 for r in index if r["status"] == "added")
    n_removed = sum(1 for r in index if r["status"] == "removed")
    print(f"Loaded {len(before_recipes)} before / {len(after_recipes)} after recipes")
    print(f"  changed={n_changed}  added={n_added}  removed={n_removed}")

    html = (HTML_TEMPLATE
            .replace("__BEFORE__", args.before)
            .replace("__AFTER__",  args.after))

    index_json  = json.dumps(index).encode()
    before_ref  = before_recipes
    after_ref   = after_recipes

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a): pass  # silence request log

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self._send(200, "text/html; charset=utf-8", html.encode())
            elif path == "/api/recipes":
                self._send(200, "application/json", index_json)
            elif path.startswith("/api/diff/"):
                uid  = unquote(path[len("/api/diff/"):])
                diff = get_diff(uid, before_ref, after_ref)
                if diff:
                    self._send(200, "application/json", json.dumps(diff).encode())
                else:
                    self._send(404, "text/plain", b"Not found")
            else:
                self._send(404, "text/plain", b"Not found")

        def _send(self, code, ct, body):
            self.send_response(code)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    url = f"http://localhost:{args.port}"
    print(f"Serving at {url}  (Ctrl-C to stop)")
    Timer(0.4, lambda: webbrowser.open(url)).start()

    server = HTTPServer(("localhost", args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
