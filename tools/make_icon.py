# -*- coding: utf-8 -*-
"""生成 app.ico：白底圆角方块 + 上方两条黑色横条 + 放大的黑色 JM 字母。"""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "app.ico")
PREVIEW = os.path.join(ROOT, "shots_web", "icon_preview.png")


def draw(size):
    K = 4 if size <= 64 else 2
    W = size * K
    im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, W - 1, W - 1], radius=int(W * 0.22),
                        fill=(255, 255, 255, 255), outline=(28, 28, 30, 255),
                        width=max(1, int(W * 0.03)))
    ink = (24, 24, 26, 255)

    def bar(x0, y0, x1, y1, rad):
        d.rounded_rectangle([int(W * x0), int(W * y0), int(W * x1), int(W * y1)],
                            radius=int(W * rad), fill=ink)

    # 上方两条短横条（占 16%–43%），下面留给大号 JM 字母
    bar(0.20, 0.14, 0.80, 0.255, 0.04)
    bar(0.20, 0.295, 0.80, 0.41, 0.04)

    # 大号 JM：占图标高度约 42%，水平居中、底部对齐到 91%
    fs = int(W * 0.58)
    try:
        f = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", fs)
    except Exception:
        f = ImageFont.load_default()
    text = "JM"
    bbox = d.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (W - tw) // 2 - bbox[0]
    y = int(W * 0.925) - th - bbox[1]
    d.text((x, y), text, font=f, fill=ink)
    return im.resize((size, size), Image.LANCZOS)


def build():
    sizes = [256, 128, 64, 48, 32, 24, 16]
    imgs = [draw(s) for s in sizes]
    imgs[0].save(OUT, format="ICO", sizes=[(s, s) for s in sizes])
    # 预览：把各尺寸排在一张白底图上
    sheet = Image.new("RGBA", (900, 300), (246, 246, 247, 255))
    x = 16
    for s in sizes:
        im = draw(s)
        sheet.alpha_composite(im, (x, 22 + (256 - s) // 2))
        x += s + 18
    sheet.save(PREVIEW)
    print("icon", os.path.getsize(OUT), "preview", PREVIEW)


if __name__ == "__main__":
    build()
