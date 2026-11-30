"""Read-only class browser for the local Label Studio database."""

import argparse
import json
import sqlite3
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
DB = ROOT / "runtime" / "label-studio-fresh" / "label_studio.sqlite3"
PROJECTS = ROOT / "projects.json"
PAGE = ROOT / "class_review.html"
LABEL_KEYS = ("labels", "rectanglelabels", "brushlabels", "polygonlabels", "keypointlabels", "choices", "text", "number", "taxonomy")


def classes(result):
    found = Counter()
    for item in result or []:
        value = item.get("value") or {}
        for key in LABEL_KEYS:
            selected = value.get(key)
            if isinstance(selected, str):
                selected = [selected]
            if isinstance(selected, list):
                for label in selected:
                    if isinstance(label, str) and label:
                        found[label] += 1
    return found


def read_data():
    if not DB.exists():
        raise FileNotFoundError(f"ไม่พบฐานข้อมูล: {DB}")
    configured = json.loads(PROJECTS.read_text(encoding="utf-8"))
    names = {int(info["id"]): name for name, info in configured.items()}
    uri = DB.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        tasks = db.execute("SELECT id, project_id, data FROM task WHERE project_id IN (%s)" % ",".join("?" * len(names)), tuple(names)).fetchall()
        task_map = {row["id"]: row for row in tasks}
        annotations = db.execute("SELECT task_id, result, id FROM task_completion WHERE was_cancelled = 0 AND task_id IN (SELECT id FROM task WHERE project_id IN (%s)) ORDER BY id" % ",".join("?" * len(names)), tuple(names))
        latest = {}
        for row in annotations:
            latest[row["task_id"]] = row["result"]

    projects = {pid: {"id": pid, "name": name, "total": 0, "labeled": 0, "classes": Counter(), "tasks": []} for pid, name in names.items()}
    for task_id, row in task_map.items():
        project = projects[row["project_id"]]
        project["total"] += 1
        result = latest.get(task_id)
        counts = classes(json.loads(result)) if result else Counter()
        if result is not None:
            project["labeled"] += 1
        project["classes"].update(counts)
        data = json.loads(row["data"] or "{}")
        image = data.get("image", "")
        project["tasks"].append({"id": task_id, "image": image if isinstance(image, str) else "", "classes": dict(counts), "labeled": result is not None})
    return list(projects.values())


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/":
            body = PAGE.read_bytes()
            content_type = "text/html; charset=utf-8"
        elif url.path == "/api/projects":
            try:
                body = json.dumps(read_data(), ensure_ascii=False).encode("utf-8")
                status = 200
            except (OSError, sqlite3.Error, ValueError) as exc:
                body = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                status = 500
            content_type = "application/json; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Browse Label Studio classes and task IDs")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    print(f"Class review: http://127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
