"""Tiny OpenAI-compatible chat client and result-file helpers shared by every runner (stdlib only)."""
import json
import os
import re
import time
import urllib.error
import urllib.request

DEFAULT_BASE = os.environ.get("LOCAL_MODEL_URL", "http://127.0.0.1:1111/v1")


def safe_name(model):
    return re.sub(r"[^A-Za-z0-9._-]", "_", model)


def chat(base, model, messages, max_tokens=500, temperature=0.2, timeout=300, response_format=None):
    """One chat completion. Never raises: returns {text, seconds, completion_tokens, finish_reason, error}."""
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
            "reasoning_effort": "none", "stream": False}
    if response_format:
        body["response_format"] = response_format
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer local"})
    out = {"text": "", "seconds": None, "completion_tokens": None, "finish_reason": None, "error": None}
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        out["text"] = msg.get("content") or ""
        out["finish_reason"] = choice.get("finish_reason")
        out["completion_tokens"] = (data.get("usage") or {}).get("completion_tokens")
        if not out["text"] and msg.get("reasoning_content"):
            out["error"] = "empty content (the model spent its tokens on reasoning)"
    except urllib.error.HTTPError as e:
        out["error"] = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
    except Exception as e:  # timeout, refused connection, bad JSON ...
        out["error"] = f"{type(e).__name__}: {e}"
    out["seconds"] = round(time.time() - t0, 2)
    return out


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj):
    """Atomic write, so a crash mid-write never corrupts earlier results."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
