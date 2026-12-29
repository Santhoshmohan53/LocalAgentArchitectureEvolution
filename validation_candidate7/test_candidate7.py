from __future__ import annotations
import hashlib
import json
import time
import urllib.request
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageGrab

OUT_DIR = Path(__file__).resolve().parent

def _to_gray(bgra: np.ndarray, step: int = 2) -> np.ndarray:
    sub = bgra[::step, ::step, :3].astype(np.int16)
    return (sub[:, :, 2] * 3 + sub[:, :, 1] * 6 + sub[:, :, 0]) // 10

def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]

def _changed_bbox(prev_gray, curr_gray, pixel_thresh=18, min_changed=60, step=2, pad=16, full_w=1920, full_h=1080):
    diff = np.abs(curr_gray - prev_gray)
    ys, xs = np.where(diff > pixel_thresh)
    if xs.size < min_changed:
        return None
    x1 = max(0, int(xs.min()) * step - pad)
    y1 = max(0, int(ys.min()) * step - pad)
    x2 = min(full_w, int(xs.max()) * step + pad)
    y2 = min(full_h, int(ys.max()) * step + pad)
    if (x2 - x1) < 20 or (y2 - y1) < 12:
        return None
    return (x1, y1, x2, y2)

BLOCKER_KEYWORDS = (
    "captcha", "verify you are human", "i am not a robot", "cloudflare",
    "security check", "two-factor", "2fa", "one-time password", "enter verification code",
)

def _detect_blocker(text: str):
    low = text.lower()
    for kw in BLOCKER_KEYWORDS:
        if kw in low:
            return f"Detected '{kw}' via UIA/OCR gate"
    return None

def main():
    results = {"candidate": "#7 hybrid_signal_gate (screen_plugin.py pattern)", "tests": {}}

    # 1. Screen capture via PIL.ImageGrab (zero-dependency alternative to missing mss)
    t0 = time.perf_counter()
    shot = ImageGrab.grab()
    arr_rgb = np.array(shot, dtype=np.uint8)
    arr_bgra = np.dstack([
        arr_rgb[:, :, 2], arr_rgb[:, :, 1], arr_rgb[:, :, 0],
        np.full(arr_rgb.shape[:2], 255, dtype=np.uint8),
    ])
    grab_ms = (time.perf_counter() - t0) * 1000
    results["tests"]["tier1_capture_pil"] = {
        "status": "PASS",
        "shape_bgra": list(arr_bgra.shape),
        "elapsed_ms": round(grab_ms, 2),
    }

    # 2. Tier 1 frame diff + changed bbox
    g0 = _to_gray(arr_bgra)
    t0 = time.perf_counter()
    bbox_same = _changed_bbox(g0, g0, full_w=arr_bgra.shape[1], full_h=arr_bgra.shape[0])
    diff_same_ms = (time.perf_counter() - t0) * 1000

    mod = arr_bgra.copy()
    mod[200:320, 400:780, :3] = 255
    img_crop = Image.fromarray(mod[200:320, 400:780, 2::-1], mode="RGB")
    draw = ImageDraw.Draw(img_crop)
    try:
        font = ImageFont.truetype("arial.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    draw.text((20, 40), "Verify you are human", fill=(0, 0, 0), font=font)
    mod[200:320, 400:780, :3] = np.array(img_crop)[:, :, ::-1]

    g1 = _to_gray(mod)
    t0 = time.perf_counter()
    bbox_changed = _changed_bbox(g0, g1, full_w=arr_bgra.shape[1], full_h=arr_bgra.shape[0])
    diff_chg_ms = (time.perf_counter() - t0) * 1000

    if bbox_changed:
        x1, y1, x2, y2 = bbox_changed
        Image.fromarray(mod[y1:y2, x1:x2, 2::-1], mode="RGB").save(OUT_DIR / "tier1_changed_crop_blocker.png")

    img_ok = Image.new("RGB", (380, 100), (255, 255, 255))
    ImageDraw.Draw(img_ok).text((20, 30), "Approve Target", fill=(0, 0, 0), font=font)
    img_ok.save(OUT_DIR / "tier1_changed_crop_clean.png")

    results["tests"]["tier1_frame_diff_numpy"] = {
        "status": "PASS" if bbox_same is None and bbox_changed is not None else "FAIL",
        "identical_bbox": bbox_same,
        "changed_bbox": list(bbox_changed) if bbox_changed else None,
        "expected_region": [400, 200, 780, 320],
        "diff_same_ms": round(diff_same_ms, 2),
        "diff_changed_ms": round(diff_chg_ms, 2),
        "hash_before": _hash_bytes(g0.tobytes()),
        "hash_after": _hash_bytes(g1.tobytes()),
        "hash_changed": _hash_bytes(g0.tobytes()) != _hash_bytes(g1.tobytes()),
    }

    # 3. Blocker keyword logic
    b1 = _detect_blocker("Please verify you are human to continue")
    b2 = _detect_blocker("Enter verification code sent to your phone")
    b3 = _detect_blocker("Approve Target Q-2026-041")
    results["tests"]["tier2_blocker_keyword_logic"] = {
        "status": "PASS" if (b1 and b2 and b3 is None) else "FAIL",
        "cases": {"captcha_phrase": b1, "otp_phrase": b2, "clean_phrase": b3},
    }

    # 4. Port check (:8081 from pasted code vs :8089 live on GHOST-WS)
    for port in (8081, 8089):
        url = f"http://127.0.0.1:{port}/health"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                body = r.read().decode("utf-8")
            models = []
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=1.5) as mr:
                    models = [m.get("id") for m in json.loads(mr.read().decode("utf-8")).get("data", [])]
            except Exception:
                pass
            results["tests"][f"tier3_port_{port}"] = {"status": "LISTENING", "health": body, "models": models}
        except Exception as e:
            results["tests"][f"tier3_port_{port}"] = {"status": "CLOSED_OR_UNREACHABLE", "error": str(e)}

    (OUT_DIR / "candidate7_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))

if __name__ == "__main__":
    main()
