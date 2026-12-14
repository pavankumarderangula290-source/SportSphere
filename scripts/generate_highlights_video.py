"""Generate a browser-compatible H.264 MP4 match highlights reel from real stadium photos."""

import os
import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont


SCENES = [
    ("cricket.png", "CRICKET HIGHLIGHTS", "MUMBAI TITANS 198/4  vs  BENGALURU ROYALS", "LAST-OVER SIXER · WANKHEDE STADIUM"),
    ("football.png", "FOOTBALL HIGHLIGHTS", "METRO UNITED  2  -  1  FC ATLAS", "89' TOP-CORNER WINNER · EMERALD ARENA"),
    ("kabaddi.png", "KABADDI HIGHLIGHTS", "BENGALURU BULLS  38  -  35  JAIPUR PANTHERS", "SUPER RAID 4 PTS · KANTEERAVA INDOOR"),
    ("tennis.png", "TENNIS HIGHLIGHTS", "GRAND SLAM MASTERS · SET 3 TIEBREAK", "134 MPH CHAMPIONSHIP ACE · CENTER COURT"),
    ("motorsport.png", "MOTORSPORT HIGHLIGHTS", "NIGHT CIRCUIT GRAND PRIX · FINAL LAP", "DRS OVERTAKE AT TURN 7 · MARINA BAY"),
]


def _load_font(size: int, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/seguiemj.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def build_highlights_video(out_path: str = "app/static/videos/match_highlights.mp4") -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    width, height = 960, 540
    fps = 24
    sec_per_scene = 3
    frames_per_scene = fps * sec_per_scene

    font_tag = _load_font(16, bold=True)
    font_title = _load_font(28, bold=True)
    font_sub = _load_font(18, bold=False)

    # Pre-load & scale images slightly larger for smooth Ken Burns zoom/pan
    loaded = []
    for fname, tag, title, sub in SCENES:
        img = Image.open(os.path.join("app/static/images", fname)).convert("RGB")
        img = img.resize((1120, 630), Image.Resampling.LANCZOS)
        loaded.append((img, tag, title, sub))

    container = av.open(out_path, mode="w", options={"movflags": "faststart"})
    stream = container.add_stream("libx264", rate=fps)
    stream.width = width
    stream.height = height
    stream.pix_fmt = "yuv420p"
    stream.options = {"crf": "23", "preset": "veryfast"}

    for idx, (src_img, tag, title, sub) in enumerate(loaded):
        next_img = loaded[(idx + 1) % len(loaded)][0]
        for f in range(frames_per_scene):
            t = f / max(frames_per_scene - 1, 1)
            # Smooth zoom crop
            scale = 1.0 + 0.10 * t
            crop_w = int(1120 / scale)
            crop_h = int(630 / scale)
            x0 = int((1120 - crop_w) * (0.2 + 0.6 * t))
            y0 = int((630 - crop_h) * 0.45)
            cropped = src_img.crop((x0, y0, x0 + crop_w, y0 + crop_h)).resize((width, height), Image.Resampling.BILINEAR)

            # Subtle cross-fade in last 8 frames
            if f >= frames_per_scene - 8:
                alpha = (f - (frames_per_scene - 8)) / 8.0
                next_crop = next_img.crop((0, 0, 1020, 574)).resize((width, height), Image.Resampling.BILINEAR)
                cropped = Image.blend(cropped, next_crop, alpha * 0.65)

            # Broadcast scoreboard HUD overlay
            overlay = cropped.convert("RGBA")
            hud = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(hud)

            # Top-left live replay pill
            draw.rounded_rectangle([(24, 22), (240, 56)], radius=16, fill=(11, 15, 25, 210), outline=(16, 185, 129, 220), width=2)
            draw.ellipse([(38, 33), (50, 45)], fill=(16, 185, 129, 255))
            draw.text((58, 30), tag, font=font_tag, fill=(255, 255, 255, 255))

            # Bottom broadcast ticker bar
            draw.rectangle([(0, height - 108), (width, height)], fill=(11, 15, 25, 215))
            draw.rectangle([(0, height - 108), (8, height)], fill=(16, 185, 129, 255))
            draw.text((28, height - 92), title, font=font_title, fill=(255, 255, 255, 255))
            draw.text((28, height - 50), sub, font=font_sub, fill=(245, 158, 11, 255))

            # Progress bar across bottom
            prog_w = int((width * ((idx * frames_per_scene + f + 1) / (len(loaded) * frames_per_scene))))
            draw.rectangle([(0, height - 5), (prog_w, height)], fill=(16, 185, 129, 255))

            composed = Image.alpha_composite(overlay, hud).convert("RGB")
            frame = av.VideoFrame.from_ndarray(np.asarray(composed), format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)

    for packet in stream.encode():
        container.mux(packet)
    container.close()
    print(f"Generated {out_path} ({os.path.getsize(out_path) // 1024} KB)")


if __name__ == "__main__":
    build_highlights_video()
