"""Local dashboard for EMSA U15 Boys standings and scores."""

import threading
import time

from flask import Flask, jsonify, render_template, request

from emsa import load_u15_board

app = Flask(__name__)

_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}
TTL_SECONDS = 300


def get_board(force: bool = False) -> dict:
    now = time.time()
    with _lock:
        cached = _cache["data"]
        fresh = cached is not None and now - _cache["at"] < TTL_SECONDS
        if fresh and not force:
            payload = dict(cached)
            payload["cached"] = True
            return payload

    data = load_u15_board()
    data["cached"] = False
    with _lock:
        _cache["data"] = data
        _cache["at"] = time.time()
    return data


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/board")
def board():
    force = request.args.get("refresh") == "1"
    try:
        return jsonify(get_board(force=force))
    except Exception as exc:
        return jsonify({"error": f"Could not load EMSA schedules: {exc}"}), 502


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5055, debug=False)
