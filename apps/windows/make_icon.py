"""Draws the Kokpit icon (the one of the Android app, apps/android/res/drawable/icon.xml) as icon.ico for the .exe
and icon.rgba (64x64, read by src/main.rs for the window and the taskbar). Run once after changing the drawing:
python make_icon.py (Pillow)."""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
BIG = 1024                                   # drawn large then scaled down: smooth edges


def draw() -> Image.Image:
    k = BIG / 512
    img = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, BIG - 1, BIG - 1), radius=int(112 * k), fill="#1A1714")
    # the arc of the dial: centre (256,256), radius 176, from 340 on the left to 340 on the right, over the top
    w = int(44 * k)
    r = 176 * k + w / 2                      # PIL draws the width inwards from the box
    d.arc((256 * k - r, 256 * k - r, 256 * k + r, 256 * k + r), start=152.3, end=27.7, fill="#E8A33D", width=w)
    for x in (96, 416):                      # its round caps
        d.ellipse((x * k - w / 2, 340 * k - w / 2, x * k + w / 2, 340 * k + w / 2), fill="#E8A33D")
    nw = int(30 * k)
    d.line((256 * k, 290 * k, 338 * k, 178 * k), fill="#EDE6DA", width=nw)
    for x, y in ((256, 290), (338, 178)):
        d.ellipse((x * k - nw / 2, y * k - nw / 2, x * k + nw / 2, y * k + nw / 2), fill="#EDE6DA")
    d.ellipse((216 * k, 250 * k, 296 * k, 330 * k), fill="#D9694A")
    return img


if __name__ == "__main__":
    icon = draw()
    icon.save(HERE / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    (HERE / "icon.rgba").write_bytes(icon.resize((64, 64), Image.LANCZOS).tobytes())
    print("icon.ico, icon.rgba")
