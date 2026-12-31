"""Draws the app icon (a placeholder until the logo is redesigned).   python tools/make_icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "ui" / "styles" / "icons"
image = Image.new("RGBA", (256, 256), (11, 19, 43, 255))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, 248, 248), radius=44, fill=(20, 30, 56, 255), outline=(0, 229, 255, 255), width=8)
try:
    font = ImageFont.truetype("Arial Bold.ttf", 120)
except OSError:
    font = ImageFont.load_default(size=120)
draw.text((128, 128), "LC", fill=(0, 229, 255, 255), font=font, anchor="mm")
image.save(OUT / "app.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
image.save(OUT / "app.png")
print("wrote", OUT / "app.ico")
