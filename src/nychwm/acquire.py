"""Acquisition: download every registered source once, cache the original bytes, and log
URL / timestamp / HTTP result / checksum / size. Re-running reuses the cache (resumable)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import requests
import yaml

from .paths import CONFIG, MANIFEST_JSONL, RAW

UA = "nychwm-research-mvp/0.1 (academic research; python-requests)"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registry() -> dict:
    return yaml.safe_load((CONFIG / "sources.yaml").read_text())


def _log(rec: dict) -> None:
    with open(MANIFEST_JSONL, "a") as f:
        f.write(json.dumps(rec) + "\n")


def fetch(src: dict, retries: int = 3) -> dict:
    url = src["url"]
    fname = url.split("/")[-1].split("?")[0].replace("%20", "_")
    dest_dir = RAW / src["id"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / fname
    rec = {"source_id": src["id"], "url": url, "local_path": str(dest.relative_to(RAW.parent.parent))}
    if dest.exists() and (dest_dir / ".complete").exists():
        meta = json.loads((dest_dir / ".complete").read_text())
        rec.update(meta, cached=True)
        return rec
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            t0 = time.time()
            with requests.get(url, stream=True, timeout=120, headers={"User-Agent": UA}) as r:
                rec["http_status"] = r.status_code
                rec["last_modified"] = r.headers.get("Last-Modified")
                rec["content_type"] = r.headers.get("Content-Type")
                r.raise_for_status()
                tmp = dest.with_suffix(dest.suffix + ".part")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                tmp.rename(dest)
            rec.update(
                retrieved_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                bytes=dest.stat().st_size,
                sha256=sha256(dest),
                seconds=round(time.time() - t0, 1),
                access_result="ok",
                attempt=attempt,
            )
            (dest_dir / ".complete").write_text(json.dumps({k: rec[k] for k in rec if k not in ("source_id", "url", "local_path")}))
            _log(rec)
            return rec
        except Exception as e:  # record the actual failure
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(3 * attempt)
    rec.update(access_result="failed", error=last_err,
               retrieved_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    _log(rec)
    return rec


def main(ids: list[str] | None = None) -> None:
    reg = load_registry()
    for src in reg["sources"]:
        if ids and src["id"] not in ids:
            continue
        rec = fetch(src)
        print(f"{src['id']:28s} {rec.get('access_result')} {rec.get('bytes', '')} cached={rec.get('cached', False)} {rec.get('error', '')}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
