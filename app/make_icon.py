"""產生 exe 和系統匣用的圖示 icon.ico（跟 lyric_island.tray_image 同一個圖）。"""
from PIL import Image, ImageDraw


def draw(size=256):
    s = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4 * s, 20 * s, 60 * s, 44 * s), radius=12 * s, fill=(20, 20, 22, 255), outline=(255, 255, 255, 200), width=max(1, int(2 * s)))
    for i, h in enumerate((6, 12, 8)):
        d.rectangle(((40 + i * 5) * s, (32 - h / 2) * s, (42 + i * 5) * s, (32 + h / 2) * s), fill=(255, 255, 255, 255))
    d.rounded_rectangle((12 * s, 28 * s, 34 * s, 36 * s), radius=4 * s, fill=(255, 255, 255, 230))
    return img


if __name__ == "__main__":
    draw().save("icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
