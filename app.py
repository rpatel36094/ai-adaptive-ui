from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import Flask, jsonify, render_template, request, session

APP_SECRET = os.environ.get("APP_SECRET", "change-me-in-production")
DB_PATH = os.environ.get("DB_PATH", "adaptive_ui.db")

app = Flask(__name__)
app.secret_key = APP_SECRET

DEFAULT_CATEGORIES = ["Work", "Home", "Personal", "Errands", "Health"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            ts TEXT NOT NULL,
            action TEXT NOT NULL,
            element_id TEXT NOT NULL,
            meta_json TEXT
        );
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            created_ts TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0,
            done_ts TEXT
        );
        """
    )
    conn.commit()
    conn.close()


def ensure_user_id() -> str:
    # Simple local identity for a demo. For a real product, use authentication.
    if "user_id" not in session:
        session["user_id"] = f"demo-{os.urandom(6).hex()}"
    return session["user_id"]


def json_dumps(obj: Any) -> str:
    import json
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def json_loads(s: str) -> Dict[str, Any]:
    import json
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {"value": v}
    except Exception:
        return {}


def log_event(user_id: str, action: str, element_id: str, meta: Optional[Dict[str, Any]] = None) -> None:
    conn = get_db()
    conn.execute(
        "INSERT INTO events (user_id, ts, action, element_id, meta_json) VALUES (?, ?, ?, ?, ?)",
        (user_id, utc_now_iso(), action[:80], element_id[:120], json_dumps(meta) if meta else None),
    )
    conn.commit()
    conn.close()


@dataclass
class UIPreferences:
    dark_mode: bool
    category_order: list[str]
    button_scale: float
    suggested_category: Optional[str] = None
    model_explainer: str = ""


def compute_preferences(user_id: str) -> UIPreferences:
    """
    AI-based adaptive behavior (runtime adaptation):
    - Collect interaction signals (category clicks, misclicks, task outcomes, timestamps).
    - Build a small user model (interpretable heuristics).
    - Optionally refine with ML clustering (KMeans) if scikit-learn is installed.
    """
    conn = get_db()
    events = conn.execute(
        """
        SELECT ts, action, element_id, meta_json
        FROM events
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 1200;
        """,
        (user_id,),
    ).fetchall()

    total = 0
    night = 0
    misclicks = 0
    clicks_by_cat: Dict[str, int] = {c: 0 for c in DEFAULT_CATEGORIES}

    for e in events:
        total += 1
        ts = e["ts"]
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            dt = datetime.now(timezone.utc)

        # Prefer the user's local time when available (sent from the browser)
        local_hour = dt.hour
        if e["meta_json"]:
            meta = json_loads(e["meta_json"])
            tz_off = meta.get("tz_offset_minutes")
            if isinstance(tz_off, (int, float)):
                from datetime import timedelta
                # JS getTimezoneOffset(): minutes to add to LOCAL to get UTC
                # local = utc - offset
                local_dt = dt - timedelta(minutes=float(tz_off))
                local_hour = int(local_dt.hour)

        if local_hour >= 21 or local_hour <= 6:
            night += 1

        if e["action"] == "misclick":
            misclicks += 1

        if e["action"] == "category_click" and str(e["element_id"]).startswith("cat-"):
            cat = str(e["element_id"]).replace("cat-", "").strip()
            if cat in clicks_by_cat:
                clicks_by_cat[cat] += 2  # stronger preference signal

        if e["action"] == "task_created":
            meta = json_loads(e["meta_json"]) if e["meta_json"] else {}
            cat = meta.get("category")
            if isinstance(cat, str) and cat in clicks_by_cat:
                clicks_by_cat[cat] += 1  # weaker signal

    # Task history for suggestion (completion rate)
    tasks = conn.execute(
        """
        SELECT category, done
        FROM tasks
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 400;
        """,
        (user_id,),
    ).fetchall()
    conn.close()

    total_by_cat: Dict[str, int] = {c: 0 for c in DEFAULT_CATEGORIES}
    done_by_cat: Dict[str, int] = {c: 0 for c in DEFAULT_CATEGORIES}
    for t in tasks:
        c = t["category"]
        if c in total_by_cat:
            total_by_cat[c] += 1
            if t["done"] == 1:
                done_by_cat[c] += 1

    # ---- Interpretable baseline model (AI user model) ----
    night_ratio = night / max(total, 1)
    misclick_rate = misclicks / max(total, 1)

    dark_mode = (total >= 20) and (night_ratio >= 0.65)
    button_scale = 1.0
    if total >= 18:
        if misclick_rate >= 0.10:
            button_scale = 1.15
        elif misclick_rate >= 0.06:
            button_scale = 1.08

    category_order = sorted(
        DEFAULT_CATEGORIES,
        key=lambda c: (clicks_by_cat.get(c, 0), -DEFAULT_CATEGORIES.index(c)),
        reverse=True,
    )

    suggested_category = None
    best_rate = 0.0
    for c in DEFAULT_CATEGORIES:
        if total_by_cat[c] >= 5:
            rate = done_by_cat[c] / max(total_by_cat[c], 1)
            if rate > best_rate:
                best_rate = rate
                suggested_category = c

    explainer = (
        f"Signals: total_events={total}, night_ratio={night_ratio:.2f}, "
        f"misclick_rate={misclick_rate:.2f}, clicks={clicks_by_cat}"
    )

    base = UIPreferences(
        dark_mode=dark_mode,
        category_order=category_order,
        button_scale=button_scale,
        suggested_category=suggested_category,
        model_explainer=explainer,
    )

    # ---- Optional ML refinement (KMeans clustering) ----
    try:
        from model import refine_with_kmeans
        return refine_with_kmeans(base_prefs=base)
    except Exception:
        return base


@app.route("/")
def index():
    init_db()
    user_id = ensure_user_id()
    prefs = compute_preferences(user_id)
    return render_template(
        "index.html",
        categories=DEFAULT_CATEGORIES,
        prefs={
            "dark_mode": prefs.dark_mode,
            "category_order": prefs.category_order,
            "button_scale": prefs.button_scale,
            "suggested_category": prefs.suggested_category,
        },
    )


@app.route("/api/prefs", methods=["GET"])
def api_prefs():
    init_db()
    user_id = ensure_user_id()
    prefs = compute_preferences(user_id)
    return jsonify(
        {
            "dark_mode": prefs.dark_mode,
            "category_order": prefs.category_order,
            "button_scale": prefs.button_scale,
            "suggested_category": prefs.suggested_category,
            "model_explainer": prefs.model_explainer,
        }
    )


@app.route("/api/log", methods=["POST"])
def api_log():
    init_db()
    user_id = ensure_user_id()
    data = request.get_json(force=True, silent=True) or {}
    action = str(data.get("action", "unknown"))
    element_id = str(data.get("element_id", "unknown"))
    meta = data.get("meta")
    if meta is not None and not isinstance(meta, dict):
        meta = {"value": meta}
    log_event(user_id, action, element_id, meta=meta)
    return jsonify({"ok": True})


@app.route("/api/tasks", methods=["GET"])
def api_tasks_list():
    init_db()
    user_id = ensure_user_id()
    conn = get_db()
    rows = conn.execute(
        "SELECT id, title, category, done, created_ts, done_ts FROM tasks WHERE user_id=? ORDER BY id DESC",
        (user_id,),
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/tasks", methods=["POST"])
def api_tasks_create():
    init_db()
    user_id = ensure_user_id()
    data = request.get_json(force=True, silent=True) or {}
    title = str(data.get("title", "")).strip()
    category = str(data.get("category", "Personal")).strip()
    if not title:
        return jsonify({"ok": False, "error": "Title is required"}), 400
    if category not in DEFAULT_CATEGORIES:
        category = "Personal"

    conn = get_db()
    conn.execute(
        "INSERT INTO tasks (user_id, created_ts, title, category, done) VALUES (?, ?, ?, ?, 0)",
        (user_id, utc_now_iso(), title[:200], category),
    )
    conn.commit()
    conn.close()

    log_event(user_id, "task_created", "task-form", meta={"category": category})
    return jsonify({"ok": True})


@app.route("/api/tasks/<int:task_id>/toggle", methods=["POST"])
def api_tasks_toggle(task_id: int):
    init_db()
    user_id = ensure_user_id()
    conn = get_db()
    row = conn.execute(
        "SELECT id, done FROM tasks WHERE id=? AND user_id=?",
        (task_id, user_id),
    ).fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Task not found"}), 404
    new_done = 0 if row["done"] == 1 else 1
    done_ts = utc_now_iso() if new_done == 1 else None
    conn.execute(
        "UPDATE tasks SET done=?, done_ts=? WHERE id=? AND user_id=?",
        (new_done, done_ts, task_id, user_id),
    )
    conn.commit()
    conn.close()

    log_event(user_id, "task_toggled", f"task-{task_id}", meta={"done": bool(new_done)})
    return jsonify({"ok": True, "done": bool(new_done)})



@app.route("/api/tasks/<int:task_id>", methods=["DELETE"])
def api_tasks_delete(task_id: int):
    init_db()
    user_id = ensure_user_id()
    conn = get_db()
    row = conn.execute("SELECT id FROM tasks WHERE id=? AND user_id=?", (task_id, user_id)).fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Task not found"}), 404
    conn.execute("DELETE FROM tasks WHERE id=? AND user_id=?", (task_id, user_id))
    conn.commit()
    conn.close()
    log_event(user_id, "task_deleted", f"task-{task_id}")
    return jsonify({"ok": True})


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
