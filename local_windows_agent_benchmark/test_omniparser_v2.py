"""Live CPU smoke test for microsoft/OmniParser-v2.0 (YOLO icon_detect + Florence-2 icon_caption).

Measures on HP Z440 (Windows 11, CPU):
  - YOLO icon_detect load time, inference latency, detected box count
  - Florence-2 icon_caption load time, per-crop caption latency, peak RSS
  - Saves annotated screenshot + JSON summary to results/omniparser_v2_smoke_<ts>/
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List

import psutil
import torch
from PIL import Image, ImageDraw, ImageGrab
from transformers import AutoConfig, AutoModelForCausalLM, AutoProcessor, PretrainedConfig
from ultralytics import YOLO

MODEL_DIR = Path(r"C:\AI\models\OmniParser-v2.0")
DETECT_PT = MODEL_DIR / "icon_detect" / "model.pt"
CAPTION_DIR = MODEL_DIR / "icon_caption"
OUT_ROOT = Path(__file__).parent / "results"


def rss_mb() -> float:
    return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)


def capture_or_synthetic(out_path: Path) -> tuple[Image.Image, str]:
    try:
        img = ImageGrab.grab()
        img.save(out_path)
        return img.convert("RGB"), "live_desktop"
    except Exception as exc:
        # Fallback only if session has no interactive desktop
        img = Image.new("RGB", (1280, 720), (240, 242, 245))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 40, 200, 90], fill=(0, 120, 212))
        draw.text((70, 58), "Save File", fill=(255, 255, 255))
        draw.rectangle([240, 40, 400, 90], fill=(220, 220, 220), outline=(80, 80, 80))
        draw.text((285, 58), "Cancel", fill=(20, 20, 20))
        draw.rectangle([40, 140, 640, 185], fill=(255, 255, 255), outline=(120, 120, 120))
        draw.text((55, 155), "Search settings...", fill=(100, 100, 100))
        img.save(out_path)
        return img, f"synthetic_fallback:{exc}"


def main() -> int:
    run_dir = OUT_ROOT / f"omniparser_v2_smoke_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    raw_png = run_dir / "input.png"
    ann_png = run_dir / "annotated.png"

    report: Dict[str, Any] = {
        "model_dir": str(MODEL_DIR),
        "device": "cpu",
        "rss_start_mb": rss_mb(),
    }

    img, source = capture_or_synthetic(raw_png)
    report["image_source"] = source
    report["image_size"] = list(img.size)
    print(f"INPUT: source={source} size={img.size} rss={rss_mb()}MB", flush=True)

    # 1. YOLO icon_detect
    t0 = time.perf_counter()
    yolo = YOLO(str(DETECT_PT))
    yolo_load_s = round(time.perf_counter() - t0, 3)
    report["yolo_load_s"] = yolo_load_s
    report["rss_after_yolo_mb"] = rss_mb()

    t0 = time.perf_counter()
    res = yolo.predict(source=img, conf=0.05, iou=0.1, verbose=False)[0]
    yolo_infer_s = round(time.perf_counter() - t0, 3)
    boxes = res.boxes.xyxy.cpu().tolist() if res.boxes is not None else []
    confs = res.boxes.conf.cpu().tolist() if res.boxes is not None else []
    report["yolo_infer_s"] = yolo_infer_s
    report["num_boxes"] = len(boxes)
    print(f"YOLO: load={yolo_load_s}s infer={yolo_infer_s}s boxes={len(boxes)} rss={rss_mb()}MB", flush=True)

    # Sort top 5 highest-confidence non-tiny boxes for Florence-2 caption test
    ranked = sorted(zip(boxes, confs), key=lambda x: x[1], reverse=True)
    top_crops: List[Dict[str, Any]] = []
    draw = ImageDraw.Draw(img)
    for idx, (box, conf) in enumerate(ranked):
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        if (x2 - x1) < 12 or (y2 - y1) < 12:
            continue
        draw.rectangle([x1, y1, x2, y2], outline=(255, 64, 64), width=2)
        if len(top_crops) < 5:
            top_crops.append({"id": len(top_crops), "box": [x1, y1, x2, y2], "conf": round(conf, 4)})
    img.save(ann_png)

    # 2. Florence-2 icon_caption
    try:
        t0 = time.perf_counter()
        # transformers 5.x removed default forced_bos_token_id expected by Florence-2's remote config
        if not hasattr(PretrainedConfig, "forced_bos_token_id"):
            PretrainedConfig.forced_bos_token_id = None
        processor = AutoProcessor.from_pretrained("microsoft/Florence-2-base-ft", trust_remote_code=True)
        cfg = AutoConfig.from_pretrained(str(CAPTION_DIR), trust_remote_code=True)
        caption_model = AutoModelForCausalLM.from_pretrained(
            str(CAPTION_DIR),
            config=cfg,
            torch_dtype=torch.float32,
            trust_remote_code=True,
        )
        caption_model.eval()
        florence_load_s = round(time.perf_counter() - t0, 3)
        report["florence_load_s"] = florence_load_s
        report["rss_after_florence_mb"] = rss_mb()
        print(f"FLORENCE: load={florence_load_s}s rss={rss_mb()}MB", flush=True)

        orig = Image.open(raw_png).convert("RGB")
        captions = []
        for item in top_crops:
            x1, y1, x2, y2 = item["box"]
            crop = orig.crop((x1, y1, x2, y2)).resize((64, 64))
            tc = time.perf_counter()
            inputs = processor(text="<CAPTION>", images=crop, return_tensors="pt")
            with torch.no_grad():
                gen_ids = caption_model.generate(
                    input_ids=inputs["input_ids"],
                    pixel_values=inputs["pixel_values"],
                    max_new_tokens=20,
                    num_beams=1,
                    do_sample=False,
                )
            text = processor.batch_decode(gen_ids, skip_special_tokens=True)[0].strip()
            dt = round(time.perf_counter() - tc, 3)
            rec = {**item, "caption": text, "latency_s": dt}
            captions.append(rec)
            print(f"  CROP {item['id']} box={item['box']} conf={item['conf']} dt={dt}s -> {text!r}", flush=True)
        report["captions"] = captions
        report["florence_status"] = "OK"
    except Exception as exc:
        report["florence_status"] = f"ERROR: {type(exc).__name__}: {exc}"
        print(f"FLORENCE ERROR: {report['florence_status']}", flush=True)

    report["rss_peak_mb"] = rss_mb()
    out_json = run_dir / "report.json"
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"SAVED: {out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
