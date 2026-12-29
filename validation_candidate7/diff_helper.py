import hashlib, json, sys
import numpy as np
from PIL import Image

prev_p, curr_p, crop_p = sys.argv[1], sys.argv[2], sys.argv[3]
a = np.array(Image.open(prev_p).convert("RGB"), dtype=np.int16)
b = np.array(Image.open(curr_p).convert("RGB"), dtype=np.int16)
ga = (a[::2,::2,0]*3 + a[::2,::2,1]*6 + a[::2,::2,2]) // 10
gb = (b[::2,::2,0]*3 + b[::2,::2,1]*6 + b[::2,::2,2]) // 10
diff = np.abs(gb - ga)
ys, xs = np.where(diff > 18)
ha = hashlib.sha256(ga.tobytes()).hexdigest()[:16]
hb = hashlib.sha256(gb.tobytes()).hexdigest()[:16]
if xs.size < 60:
    print(json.dumps({"changed": False, "hash_before": ha, "hash_after": hb, "bbox": None}))
else:
    h, w, _ = b.shape
    x1 = max(0, int(xs.min())*2 - 16); y1 = max(0, int(ys.min())*2 - 16)
    x2 = min(w, int(xs.max())*2 + 16); y2 = min(h, int(ys.max())*2 + 16)
    Image.fromarray(b[y1:y2, x1:x2].astype(np.uint8)).save(crop_p)
    print(json.dumps({"changed": True, "hash_before": ha, "hash_after": hb, "bbox": [x1,y1,x2,y2]}))
