"""Build the landing hero photos (public/landing/*.webp) from Unsplash originals.
Unsplash License: free for commercial use, no permission or attribution required (credited anyway on the page footer).
Run: python3 scripts/landing/build_hero.py   (needs Pillow and network; Unsplash CDN gives full-size originals)."""
import io, pathlib, subprocess
from PIL import Image, ImageOps

OUT = pathlib.Path(__file__).resolve().parents[2] / "public" / "landing"
# name, unsplash photo id, focal point (x, y), optional crop box (x0, y0, width) as fractions of the source (16:9 kept)
PHOTOS = [
    ("hero-1", "1541888946425-d81bb19240f5", (0.5, 0.55)),   # crew on a slab at golden hour
    ("hero-2", "1429497419816-9ca5cfb4571a", (0.55, 0.5)),   # tower cranes over a frame
    ("hero-3", "1531834685032-c34bf0d84c77", (0.5, 0.45)),   # crew on rebar scaffolding
    ("hero-4", "1503387762-592deb58ef4e", (0.5, 0.5), (0.0, 0.43, 0.58)),  # hands over a drawing; crop drops the shirt logo
    ("closing", "1504307651254-35680f356dfd", (0.5, 0.5)),   # aerial view of a pour
]
MAX_KB = 200

def fetch(pid):
    url = f"https://images.unsplash.com/photo-{pid}?w=2400&q=85&fm=jpg&fit=max"
    return Image.open(io.BytesIO(subprocess.run(["curl", "-s", "-m", "120", url], capture_output=True, check=True).stdout)).convert("RGB")

def save(im, path, kb):
    for q in range(78, 50, -3):
        im.save(path, "WEBP", quality=q, method=6)
        if path.stat().st_size <= kb * 1024: return q
    return q

OUT.mkdir(parents=True, exist_ok=True)
for name, pid, focal, *crop in PHOTOS:
    src = fetch(pid)
    if crop:
        x0, y0, w = crop[0]
        cw = int(src.width * w)
        src = src.crop((int(src.width * x0), int(src.height * y0), int(src.width * x0) + cw, int(src.height * y0) + cw * 9 // 16))
    big = ImageOps.fit(src, (1600, 900), Image.LANCZOS, centering=focal)
    q = save(big, OUT / f"{name}.webp", MAX_KB)
    save(big.resize((960, 540), Image.LANCZOS), OUT / f"{name}-960.webp", 70)
    print(name, q, (OUT / f"{name}.webp").stat().st_size // 1024, "KB")
