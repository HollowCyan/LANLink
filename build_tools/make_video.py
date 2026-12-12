#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LANLink 宣传视频生成器（B 站 16:9，1920x1080 @30fps，约 80 秒）。

用 Pillow 逐帧渲染画面、numpy 合成背景音乐、ffmpeg 管道编码，
完全本地运行，不消耗任何 AI token。

8 个场景：开场 → 痛点 → 定位 → 界面展示 → 优化细节 → 实测数据 → 三步上手 → 结尾

用法:
    python build_tools/make_video.py            # 渲染 docs/video/LANLink_v1.1.0.mp4
    python build_tools/make_video.py --preview  # 只渲染预览帧（检查排版）
    python build_tools/make_video.py --selftest # 编码管线自检
"""

import argparse
import math
import os
import re
import shutil
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS_DIR = os.path.join(ROOT, "docs", "screenshots")
LOGO_PATH = os.path.join(ROOT, "assets", "logo.png")
OUT_DIR = os.path.join(ROOT, "docs", "video")

W, H, FPS = 1920, 1080, 30
DURATION = 80.0
NFRAMES = int(round(DURATION * FPS))

FONT_DIR = r"C:\Windows\Fonts"
FONTS = {
    "bold": os.path.join(FONT_DIR, "msyhbd.ttc"),
    "reg": os.path.join(FONT_DIR, "msyh.ttc"),
    "light": os.path.join(FONT_DIR, "msyhl.ttc"),
}

# ---------------------------------------------------------------- 颜色
WHITE = (238, 244, 252)
SUB = (156, 176, 202)
DIM = (130, 152, 182)
ACCENT = (0, 208, 255)
ACCENT_SOFT = (140, 230, 255)
RED = (255, 96, 96)
RED_SOFT = (255, 150, 150)
CARD_FILL = (21, 31, 50)
CARD_LINE = (56, 86, 128)


# ---------------------------------------------------------------- 基础工具
def clamp01(p):
    return 0.0 if p < 0 else (1.0 if p > 1 else p)


def ease_out_cubic(p):
    p = clamp01(p)
    return 1 - (1 - p) ** 3


def ease_out_back(p):
    p = clamp01(p)
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


def ease(lt, start, dur=0.6):
    """场景内元素入场进度 0..1（ease-out）。"""
    return ease_out_cubic((lt - start) / dur)


_font_cache = {}


def font(kind, size):
    key = (kind, int(size))
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONTS[kind], int(size))
    return _font_cache[key]


def _clamp_dest(dx, dy, tw, th):
    return (max(0, min(W - tw, int(dx))), max(0, min(H - th, int(dy))))


def draw_text(img, xy, s, fnt, fill, alpha=255, anchor="mm", stroke=0, shadow=False):
    """带透明度地绘制单行文字（支持 mm/lm/la/rm/ra 锚点）。"""
    if not s or alpha <= 0:
        return
    alpha = int(max(0, min(255, alpha)))
    bbox = fnt.getbbox(s, stroke_width=stroke)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad = 8
    tmp = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    ox, oy = pad - bbox[0], pad - bbox[1]
    kw = dict(font=fnt, fill=fill + (alpha,))
    if stroke:
        kw.update(stroke_width=stroke, stroke_fill=(0, 0, 0, alpha))
    if shadow:
        skw = dict(kw)
        skw["fill"] = (0, 0, 0, int(alpha * 0.55))
        td.text((ox + 3, oy + 4), s, **skw)
    td.text((ox, oy), s, **kw)

    x, y = xy
    if anchor == "lm":
        dx, dy = x - pad, y - h / 2 - pad
    elif anchor == "la":
        dx, dy = x - pad, y - pad
    elif anchor == "rm":
        dx, dy = x - w - pad, y - h / 2 - pad
    elif anchor == "ra":
        dx, dy = x - w - pad, y - pad
    else:
        dx, dy = x - w / 2 - pad, y - h / 2 - pad
    img.alpha_composite(tmp, dest=_clamp_dest(dx, dy, tmp.width, tmp.height))


def draw_tracked(img, xy, s, fnt, fill, tracking, alpha=255, stroke=0):
    """字距可调的文字（用于大标题）。"""
    if not s or alpha <= 0:
        return
    alpha = int(max(0, min(255, alpha)))
    widths = [fnt.getlength(c) for c in s]
    total = sum(widths) + tracking * (len(s) - 1)
    bbox = fnt.getbbox(s, stroke_width=stroke)
    w, h = int(total), bbox[3] - bbox[1]
    pad = 10
    tmp = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    kw = dict(font=fnt, fill=fill + (alpha,))
    if stroke:
        kw.update(stroke_width=stroke, stroke_fill=(0, 0, 0, alpha))
    x = pad - bbox[0]
    for c, cw in zip(s, widths):
        td.text((x, pad - bbox[1]), c, **kw)
        x += cw + tracking
    px, py = xy
    dx, dy = px - w / 2 - pad, py - h / 2 - pad
    img.alpha_composite(tmp, dest=_clamp_dest(dx, dy, tmp.width, tmp.height))


def card(img, box, a, fill=CARD_FILL, outline=CARD_LINE, radius=20, shadow=10):
    """带阴影的圆角卡片，a 为 0..1 的整体透明度。"""
    if a <= 0:
        return
    x0, y0, x1, y1 = [int(v) for v in box]
    pad = shadow + 8
    ov = Image.new("RGBA", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    if shadow:
        d.rounded_rectangle(
            [pad + 3, pad + shadow, pad + (x1 - x0) + 3, pad + (y1 - y0) + shadow],
            radius=radius, fill=(0, 0, 0, int(70 * a)))
        d.rounded_rectangle(
            [pad + 1, pad + shadow // 2, pad + (x1 - x0) + 1,
             pad + (y1 - y0) + shadow // 2],
            radius=radius, fill=(0, 0, 0, int(90 * a)))
    d.rounded_rectangle(
        [pad, pad, pad + (x1 - x0), pad + (y1 - y0)],
        radius=radius, fill=fill + (int(238 * a),),
        outline=outline + (int(255 * a),), width=2)
    img.alpha_composite(ov, dest=_clamp_dest(x0 - pad, y0 - pad, ov.width, ov.height))


def pill(img, cx, cy, text, fnt, a, fill=(16, 26, 44), line=(60, 100, 150),
         txt_fill=WHITE, padx=34, pady=16):
    """胶囊标签，返回其宽度。"""
    tw = int(fnt.getlength(text))
    bbox = fnt.getbbox(text)
    th = bbox[3] - bbox[1]
    x0, y0 = cx - tw // 2 - padx, cy - th // 2 - pady
    x1, y1 = cx + tw // 2 + padx, cy + th // 2 + pady
    card(img, (x0, y0, x1, y1), a, fill=fill, outline=line,
         radius=(y1 - y0) // 2, shadow=6)
    draw_text(img, (cx, cy), text, fnt, txt_fill, alpha=int(255 * a))
    return x1 - x0


def chips_row(img, cy, items, fnt, alphas, gap=22, padx=26, pady=13,
              fill=(16, 26, 44), line=(60, 100, 150), txt=WHITE):
    """一排居中的胶囊标签，每项可有独立透明度。"""
    metas = []
    for s in items:
        tw = int(fnt.getlength(s))
        bb = fnt.getbbox(s)
        metas.append((tw + 2 * padx, bb[3] - bb[1] + 2 * pady))
    total = sum(m[0] for m in metas) + gap * (len(items) - 1)
    x = 960 - total / 2
    for (bw, bh), s, a in zip(metas, items, alphas):
        if a > 0.01:
            card(img, (x, cy - bh // 2, x + bw, cy + bh // 2), a,
                 fill=fill, outline=line, radius=bh // 2, shadow=6)
            draw_text(img, (x + bw // 2, cy), s, fnt, txt, alpha=int(255 * a))
        x += bw + gap


def dashed_line(img, x0, x1, y, a, color=ACCENT, dash=9, gapd=7, width=4):
    """水平虚线。"""
    if a <= 0.01 or x1 <= x0:
        return
    span = int(x1 - x0)
    ov = Image.new("RGBA", (span + 8, width + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    x = 0
    while x < span:
        xe = min(x + dash, span)
        d.line([4 + x, 6 + width // 2, 4 + xe, 6 + width // 2],
               fill=color + (int(220 * a),), width=width)
        x = xe + gapd
    img.alpha_composite(ov, dest=_clamp_dest(x0 - 4, y - 6 - width // 2,
                                             ov.width, ov.height))


def bar_row(img, x0, y0, w, h, frac, color, a, track_a=0.10):
    """水平条形图（含底槽）。"""
    if a <= 0.01:
        return
    pad = 8
    ov = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([pad, pad, pad + w, pad + h], radius=h // 2,
                        fill=(255, 255, 255, int(255 * track_a * a)))
    ww = int(w * frac)
    if frac > 0 and ww > 0:
        ww = max(ww, 4)
        rr = min(h // 2, ww // 2)
        d.rounded_rectangle([pad, pad, pad + ww, pad + h], radius=rr,
                            fill=color + (int(240 * a),))
    img.alpha_composite(ov, dest=_clamp_dest(x0 - pad, y0 - pad,
                                             ov.width, ov.height))


def _badge(img, cx, cy, r, num, a, fs=40):
    """序号圆徽章。"""
    if a <= 0.01:
        return
    ov = Image.new("RGBA", (r * 2 + 10, r * 2 + 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.ellipse([5, 5, 5 + r * 2, 5 + r * 2],
              fill=(0, 208, 255, int(36 * a)),
              outline=(0, 208, 255, int(230 * a)), width=3)
    img.alpha_composite(ov, dest=(int(cx) - r - 5, int(cy) - r - 5))
    draw_text(img, (cx, cy), num, font("bold", fs), ACCENT, alpha=int(255 * a))


def draw_icon(img, kind, cx, cy, r, a, color=ACCENT):
    """线性图标：wifi / shield / bolt / battery / gauge / packets / radar / clock。"""
    if a <= 0.01:
        return
    pad = 10
    size = r * 2 + pad * 2
    ov = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    C = r + pad
    ai = int(255 * a)
    col = color + (ai,)
    d.ellipse([C - r, C - r, C + r, C + r],
              fill=color + (int(26 * a),),
              outline=color + (int(95 * a),), width=2)
    g = r * 0.55
    lw = max(3, int(r * 0.11))
    if kind == "bolt":
        pts = [(-0.18, -0.62), (0.28, -0.62), (0.04, -0.08), (0.34, -0.08),
               (-0.16, 0.66), (-0.02, 0.10), (-0.34, 0.10)]
        d.polygon([(C + x * g, C + y * g) for x, y in pts], fill=col)
    elif kind == "gauge":
        d.arc([C - g, C - g, C + g, C + g], 200, 340, fill=col, width=lw)
        ang = math.radians(305)
        d.line([C, C, C + g * 0.78 * math.cos(ang), C + g * 0.78 * math.sin(ang)],
               fill=col, width=max(3, int(r * 0.09)))
        rr = r * 0.07
        d.ellipse([C - rr, C - rr, C + rr, C + rr], fill=col)
    elif kind == "packets":
        for i, wf in enumerate((1.0, 0.66, 0.86)):
            y = C + (i - 1) * g * 0.62
            hh = g * 0.24
            d.rounded_rectangle([C - g, y - hh, C - g + 2 * g * wf, y + hh],
                                radius=hh, fill=col)
    elif kind == "radar":
        d.ellipse([C - g, C - g, C + g, C + g], outline=col, width=lw)
        d.ellipse([C - g * 0.55, C - g * 0.55, C + g * 0.55, C + g * 0.55],
                  outline=col, width=max(2, int(r * 0.07)))
        ang = math.radians(315)
        d.line([C, C, C + g * math.cos(ang), C + g * math.sin(ang)],
               fill=col, width=max(3, int(r * 0.09)))
        dr = max(3, int(r * 0.08))
        d.ellipse([C + g * 0.34 - dr, C - g * 0.5 - dr,
                   C + g * 0.34 + dr, C - g * 0.5 + dr], fill=col)
    elif kind == "clock":
        d.ellipse([C - g, C - g, C + g, C + g], outline=col, width=lw)
        d.line([C, C, C, C - g * 0.6], fill=col, width=max(3, int(r * 0.09)))
        d.line([C, C, C + g * 0.5, C + g * 0.2], fill=col, width=max(3, int(r * 0.09)))
        d.line([C - g * 0.2, C - g - 6, C + g * 0.2, C - g - 6],
               fill=col, width=max(3, int(r * 0.08)))
    elif kind == "wifi":
        dy = C + g * 0.55
        for rr in (g * 0.45, g * 0.75, g * 1.05):
            d.arc([C - rr, dy - rr, C + rr, dy + rr], 210, 330,
                  fill=col, width=max(3, int(r * 0.1)))
        dr = g * 0.12
        d.ellipse([C - dr, dy - dr, C + dr, dy + dr], fill=col)
    elif kind == "shield":
        pts = [(0, -0.78), (0.66, -0.42), (0.66, 0.12), (0, 0.78),
               (-0.66, 0.12), (-0.66, -0.42)]
        d.polygon([(C + x * g, C + y * g) for x, y in pts],
                  outline=col, width=lw)
        ck = [(-0.26, 0.0), (-0.06, 0.22), (0.32, -0.24)]
        d.line([(C + x * g, C + y * g) for x, y in ck],
               fill=col, width=max(3, int(r * 0.1)), joint="curve")
    elif kind == "battery":
        d.rounded_rectangle([C - g, C - g * 0.42, C + g * 0.68, C + g * 0.42],
                            radius=g * 0.14, outline=col, width=lw)
        d.rounded_rectangle([C + g * 0.76, C - g * 0.18, C + g * 0.96, C + g * 0.18],
                            radius=g * 0.08, fill=col)
        red = (255, 96, 96, ai)
        d.line([C - g * 0.9, C + g * 0.72, C + g * 0.5, C - g * 0.72],
               fill=red, width=max(4, int(r * 0.13)))
    img.alpha_composite(ov, dest=(int(cx) - size // 2, int(cy) - size // 2))


# ---------------------------------------------------------------- 背景
_STARS = None
_PARTS = None


def build_background():
    global _STARS, _PARTS
    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None, None]   # (H,1,1)
    top = np.array([9, 13, 21], np.float32)
    bot = np.array([14, 24, 41], np.float32)
    grad = top + (bot - top) * y                                     # (H,1,3)
    grad = np.ascontiguousarray(np.broadcast_to(grad, (H, W, 3)))
    base = Image.fromarray(grad.astype(np.uint8), "RGB").convert("RGBA")

    rng = np.random.default_rng(11)
    stars = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(110):
        sx, sy = int(rng.integers(0, W)), int(rng.integers(0, H))
        r = float(rng.uniform(0.6, 1.9))
        al = int(rng.integers(30, 130))
        sd.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(210, 235, 255, al))
    _STARS = stars

    n = 36
    _PARTS = dict(
        x=rng.uniform(-20, W + 20, n),
        y=rng.uniform(0, H, n),
        v=rng.uniform(4, 14, n),
        s=rng.uniform(0.4, 1.3, n),
        ph=rng.uniform(0, 6.28, n),
        r=rng.uniform(1.0, 2.6, n),
        a=rng.uniform(40, 110, n),
    )
    return base


def make_glow(size, color, peak):
    n = size
    yy, xx = np.mgrid[0:n, 0:n]
    dd = np.sqrt((xx - n / 2) ** 2 + (yy - n / 2) ** 2) / (n / 2)
    al = np.clip(1 - dd, 0, 1) ** 2.2 * peak
    arr = np.zeros((n, n, 4), np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = color
    arr[..., 3] = al.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def make_vignette():
    yy, xx = np.mgrid[0:H, 0:W]
    dd = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    al = np.clip((dd - 0.72) / 0.9, 0, 1) ** 1.6 * 95
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., 3] = al.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def draw_particles(img, t):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    P = _PARTS
    for i in range(len(P["x"])):
        px = (P["x"][i] + P["v"][i] * t) % (W + 60) - 30
        py = P["y"][i] + math.sin(t * P["s"][i] + P["ph"][i]) * 20
        r = P["r"][i]
        al = int(P["a"][i] * (0.55 + 0.45 * math.sin(t * 1.4 + P["ph"][i])))
        if al <= 0:
            continue
        d.ellipse([px - r, py - r, px + r, py + r], fill=(150, 220, 255, al))
    img.alpha_composite(ov)


# ---------------------------------------------------------------- 场景
def scene_title(img, lt, A):
    p = clamp01(lt / 0.8)
    sc = 0.84 + 0.16 * ease_out_back(p)
    fa = ease(lt, 0.0, 0.5) * A
    logo = _LOGO.resize((int(190 * sc), int(190 * sc)), Image.Resampling.LANCZOS)
    if fa < 1:
        logo.putalpha(logo.getchannel("A").point(lambda v: int(v * fa)))
    float_y = int(6 * math.sin(lt * 1.2)) if lt > 1.0 else 0
    img.alpha_composite(logo, dest=(960 - logo.width // 2,
                                    200 - logo.height // 2 + float_y))

    a = ease(lt, 0.35, 0.7) * A
    dy = (1 - ease(lt, 0.35, 0.7)) * 26
    draw_tracked(img, (960, 405 + dy), "LANLink", font("bold", 112), WHITE,
                 tracking=10, alpha=int(255 * a), stroke=2)

    a = ease(lt, 0.6, 0.7) * A
    dy = (1 - ease(lt, 0.6, 0.7)) * 22
    draw_text(img, (960, 505 + dy), "局域网直连 · 一键开黑", font("reg", 46),
              ACCENT_SOFT, alpha=int(255 * a), stroke=1)

    # 标题下的生长装饰线
    a = ease(lt, 0.8, 0.7) * A
    if a > 0.01:
        lw = int(560 * ease_out_cubic((lt - 0.8) / 0.9))
        lw = max(lw, 4)
        ov = Image.new("RGBA", (600, 14), (0, 0, 0, 0))
        ImageDraw.Draw(ov).rounded_rectangle(
            [300 - lw // 2, 3, 300 + lw // 2, 8], radius=2,
            fill=ACCENT + (int(230 * a),))
        img.alpha_composite(ov, dest=(660, 552))

    a = ease(lt, 1.0, 0.7) * A
    if a > 0.01:
        pill(img, 960, 632, "没有互联网的 Wi-Fi 局域网 · 游戏联机低延迟",
             font("reg", 32), a, txt_fill=(216, 232, 248))

    alphas = [ease(lt, 1.45 + 0.22 * i, 0.55) * A for i in range(3)]
    chips_row(img, 745, ["不耗手机流量", "同一房间直连", "专治联机掉线"],
              font("reg", 31), alphas, padx=30,
              fill=(18, 30, 50), line=(52, 96, 140), txt=(206, 226, 246))

    a = ease(lt, 2.1, 0.7) * A
    draw_text(img, (960, 990),
              "作者：fly_space_why <fly_space_why@163.com>   ·   "
              "GitHub：HollowCyan/LANLink",
              font("reg", 27), DIM, alpha=int(255 * a))


_LAT = [15, 18, 14, 16, 20, 17, 90, 260, 420, 330, 480, 390, 450, 430]


def _sparkline(img, lt, a):
    """延迟折线图：平稳 → 飙升。"""
    if a <= 0.01:
        return
    gx0, gx1, gy0, gy1 = 200, 1720, 715, 850
    ox, oy = gx0 - 12, gy0 - 12
    ov = Image.new("RGBA", (gx1 - gx0 + 24, gy1 - gy0 + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # 网格
    for gy in (gy0, (gy0 + gy1) // 2, gy1):
        d.line([12, gy - oy, gx1 - gx0 + 12, gy - oy],
               fill=(255, 255, 255, int(22 * a)), width=2)
    n = len(_LAT)
    pts = []
    for i, v in enumerate(_LAT):
        px = gx0 + (gx1 - gx0) * i / (n - 1)
        py = gy1 - (v / 520.0) * (gy1 - gy0)
        pts.append((px - ox, py - oy))
    p = ease(lt, 1.6, 1.5)
    if p <= 0:
        img.alpha_composite(ov, dest=_clamp_dest(ox, oy, ov.width, ov.height))
        return
    idx_f = p * (n - 1)
    drawn = [pts[i] for i in range(n) if i <= idx_f]
    i = min(int(idx_f), n - 2)
    frac = idx_f - i
    if 0 < frac < 1:
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        drawn.append((ax + (bx - ax) * frac, ay + (by - ay) * frac))
    if len(drawn) >= 3:
        base_y = gy1 - oy
        poly = drawn + [(drawn[-1][0], base_y), (drawn[0][0], base_y)]
        d.polygon(poly, fill=(255, 96, 96, int(36 * a)))
    if len(drawn) >= 2:
        d.line(drawn, fill=(255, 96, 96, int(245 * a)), width=5, joint="curve")
    if p > 0.985:
        ex, ey = pts[-1]
        pr = 7 + 3 * math.sin(lt * 6)
        d.ellipse([ex - pr, ey - pr, ex + pr, ey + pr],
                  fill=(255, 96, 96, int(240 * a)))
        d.ellipse([ex - 3, ey - 3, ex + 3, ey + 3], fill=(255, 240, 240, ai(a)))
    img.alpha_composite(ov, dest=_clamp_dest(ox, oy, ov.width, ov.height))
    if p > 0.9:
        draw_text(img, (1712, pts[-1][1] + oy - 30), f"{_LAT[-1]}ms",
                  font("bold", 32), RED_SOFT, alpha=int(255 * a), anchor="ra")


def ai(a):
    return int(255 * a)


def scene_pain(img, lt, A):
    a = ease(lt, 0.0, 0.6) * A
    dy = (1 - ease(lt, 0.0, 0.6)) * 26
    draw_text(img, (960, 255 + dy), "我的世界联机，总被「Timed out」踢出去？",
              font("bold", 58), WHITE, alpha=int(255 * a), stroke=2)

    items = [
        (140, "1", "无线网卡自动省电", ["延迟飙升、随机丢包，", "联机说断就断"], 0.45),
        (980, "2", "旧版每 10 秒全网段扫描", ["254 个地址挨个 ping，", "抢占无线空口"], 0.75),
    ]
    for x0, num, title, lines, t0 in items:
        a = ease(lt, t0, 0.6) * A
        dy = (1 - ease(lt, t0, 0.6)) * 30
        y0, y1 = 340 + dy, 560 + dy
        card(img, (x0, y0, x0 + 800, y1), a)
        _badge(img, x0 + 78, y0 + 74, 34, num, a)
        draw_text(img, (x0 + 146, y0 + 68), title, font("bold", 40), WHITE,
                  alpha=int(255 * a), anchor="lm", stroke=1)
        draw_text(img, (x0 + 146, y0 + 138), lines[0], font("reg", 30), SUB,
                  alpha=int(255 * a), anchor="lm")
        draw_text(img, (x0 + 146, y0 + 184), lines[1], font("reg", 30), SUB,
                  alpha=int(255 * a), anchor="lm")

    a = ease(lt, 1.3, 0.6) * A
    card(img, (140, 620, 1780, 880), a, fill=(19, 28, 46))
    draw_text(img, (182, 668), "典型表现：延迟从 15ms 飙到 400ms+",
              font("reg", 32), WHITE, alpha=int(255 * a), anchor="lm")
    _sparkline(img, lt, a)

    a = ease(lt, 2.0, 0.7) * A
    draw_text(img, (960, 940), "LANLink 一键搞定", font("bold", 52), ACCENT,
              alpha=int(255 * a), stroke=1)
    a = ease(lt, 2.6, 0.7) * A
    draw_text(img, (960, 998),
              "关闭省电 · 高性能电源 · TCP 调优 · 扫描只探 ARP",
              font("reg", 30), SUB, alpha=int(255 * a))


_ABOUT = [
    ("wifi", "一键热点", ["Wi-Fi Direct 直连组网", "无需路由器与互联网",
                     "同一房间就能开黑"]),
    ("shield", "安全隔离", ["防火墙 + ICS 三重隔离", "不影响主机正常上网",
                      "断网环境照样能用"]),
    ("bolt", "游戏优化", ["自动关闭网卡省电", "TCP 调优 · 高性能电源",
                     "专治超时掉线卡出去"]),
]


def scene_about(img, lt, A):
    a = ease(lt, 0.0, 0.6) * A
    dy = (1 - ease(lt, 0.0, 0.6)) * 26
    draw_text(img, (960, 245 + dy), "为局域网游戏而生", font("bold", 56), WHITE,
              alpha=int(255 * a), stroke=2)
    a = ease(lt, 0.3, 0.6) * A
    draw_text(img, (960, 318), "没有路由器、没有互联网，也能开的 Wi-Fi 局域网",
              font("light", 34), SUB, alpha=int(255 * a))

    for i, (icon, title, lines) in enumerate(_ABOUT):
        t0 = 0.55 + 0.25 * i
        a = ease(lt, t0, 0.65) * A
        dy = (1 - ease(lt, t0, 0.65)) * 34
        x0 = 80 + i * 600
        y0, y1 = 396 + dy, 792 + dy
        card(img, (x0, y0, x0 + 560, y1), a)
        pulse = 0.92 + 0.08 * math.sin(lt * 2.4 + i) if lt > t0 + 0.7 else 1.0
        draw_icon(img, icon, x0 + 280, y0 + 88, 44, a * pulse)
        draw_text(img, (x0 + 280, y0 + 196), title, font("bold", 38), WHITE,
                  alpha=int(255 * a), stroke=1)
        for j, s in enumerate(lines):
            draw_text(img, (x0 + 280, y0 + 262 + j * 48), s, font("reg", 27),
                      SUB, alpha=int(255 * a))

    a = ease(lt, 2.4, 0.7) * A
    if a > 0.01:
        card(img, (80, 815, 1840, 915), a, fill=(17, 26, 43),
             outline=(48, 76, 116), radius=18, shadow=8)
        draw_text(img, (960, 865),
                  "Windows 10 / 11   ·   管理员权限即可运行   ·   "
                  "完全免费 · 无广告 · 无账号",
                  font("reg", 31), (196, 214, 236), alpha=int(255 * a))


_SHOT_META = [
    ("01", "控制台", "一键启动局域网，运行保障实时可见"),
    ("02", "设备列表", "自动发现局域网里的玩家"),
    ("03", "设置", "性能优化开关 · 开机自启 · 网卡选择"),
    ("04", "帮助", "游戏联机优化说明 · 关于作者"),
    ("05", "日志", "每一步操作都有据可查，可一键导出"),
]
_SHOT_W, _SHOT_H = 1300, 729
_SHOT_CY = 492
_SHOT_SRC_SCALE = 1.05


def _draw_shot(img, idx, st, a, num, name, caption):
    src = _SHOTS[idx]
    z = 1.0 + 0.045 * clamp01(st / 2.6)
    cw = int(_SHOT_W / z)
    ch = int(_SHOT_H / z)
    cw = min(cw, src.width)
    ch = min(ch, src.height)
    ox = (src.width - cw) // 2
    oy = (src.height - ch) // 2
    crop = src.crop((ox, oy, ox + cw, oy + ch))
    if (cw, ch) != (_SHOT_W, _SHOT_H):
        crop = crop.resize((_SHOT_W, _SHOT_H), Image.Resampling.LANCZOS)
    x0 = 960 - _SHOT_W // 2
    y0 = _SHOT_CY - _SHOT_H // 2

    # 阴影
    sh = _SHOT_SHADOW.copy()
    if a < 1:
        sh.putalpha(sh.getchannel("A").point(lambda v: int(v * a)))
    img.alpha_composite(sh, dest=(x0 - 20, y0 - 26))

    # 圆角截图
    rgba = crop.convert("RGBA")
    rgba.putalpha(_SHOT_MASK.point(lambda v: int(v * a)))
    img.alpha_composite(rgba, dest=(x0, y0))

    # 描边
    bd = _SHOT_BORDER.copy()
    if a < 1:
        bd.putalpha(bd.getchannel("A").point(lambda v: int(v * a)))
    img.alpha_composite(bd, dest=(x0 - 2, y0 - 2))

    draw_text(img, (960, y0 - 46), f"{num}  {name}", font("bold", 34), ACCENT,
              alpha=int(255 * a), stroke=1)
    pill(img, 960, y0 + _SHOT_H + 62, caption, font("reg", 31), a,
         fill=(14, 23, 39), line=(54, 88, 132), txt_fill=(222, 236, 250))


def scene_shots(img, lt, A):
    for i, (num, name, caption) in enumerate(_SHOT_META):
        s0 = 0.9 + 2.6 * i
        s1 = s0 + 2.6
        fade = 0.5
        a = min(clamp01((lt - (s0 - fade)) / fade),
                clamp01((s1 - lt) / fade)) * A
        if a <= 0.01:
            continue
        _draw_shot(img, i, lt - s0, a, num, name, caption)
        break


_PERF_TOP = [
    ("battery", "关闭网卡省电", ["PnPCapabilities 禁用省电",
                            "UAPSD / 驱动级节能全关",
                            "吞吐加速 · 关闭中断合并"]),
    ("gauge", "高性能电源", ["运行期间切换高性能计划",
                       "CPU / 网卡不再降频",
                       "停止后还原原电源计划"]),
    ("packets", "TCP 协议栈调优", ["接收窗口自动调节",
                             "CTCP 拥塞控制 · RSS",
                             "关闭 RSC 减少延迟抖动"]),
]
_PERF_BOTTOM = [
    ("radar", "27 毫秒设备发现", ["只探测 ARP 邻居，不再全网段 ping",
                            "空口让给游戏，刷新几乎零开销"]),
    ("clock", "47 秒 → 2 秒启动", ["ICS 检查加 5 秒超时，永不卡启动",
                             "每步耗时写入日志，问题可追溯"]),
]


def scene_perf(img, lt, A):
    a = ease(lt, 0.0, 0.6) * A
    dy = (1 - ease(lt, 0.0, 0.6)) * 26
    draw_text(img, (960, 205 + dy), "游戏联机优化 · 自动生效", font("bold", 54),
              WHITE, alpha=int(255 * a), stroke=2)
    a = ease(lt, 0.3, 0.6) * A
    draw_text(img, (960, 275), "启动热点时自动执行，停止热点后全部还原",
              font("light", 32), SUB, alpha=int(255 * a))

    for i, (icon, title, lines) in enumerate(_PERF_TOP):
        t0 = 0.55 + 0.25 * i
        a = ease(lt, t0, 0.65) * A
        dy = (1 - ease(lt, t0, 0.65)) * 34
        x0 = 80 + i * 600
        y0, y1 = 335 + dy, 615 + dy
        card(img, (x0, y0, x0 + 560, y1), a)
        pulse = 0.92 + 0.08 * math.sin(lt * 2.4 + i) if lt > t0 + 0.7 else 1.0
        draw_icon(img, icon, x0 + 72, y0 + 72, 38, a * pulse)
        draw_text(img, (x0 + 134, y0 + 66), title, font("bold", 34), WHITE,
                  alpha=int(255 * a), anchor="lm", stroke=1)
        for j, s in enumerate(lines):
            draw_text(img, (x0 + 40, y0 + 150 + j * 45), s, font("reg", 26),
                      SUB, alpha=int(255 * a), anchor="lm")

    for i, (icon, title, lines) in enumerate(_PERF_BOTTOM):
        t0 = 1.3 + 0.25 * i
        a = ease(lt, t0, 0.65) * A
        dy = (1 - ease(lt, t0, 0.65)) * 34
        x0 = 80 + i * 900
        y0, y1 = 655 + dy, 875 + dy
        card(img, (x0, y0, x0 + 860, y1), a)
        pulse = 0.92 + 0.08 * math.sin(lt * 2.4 + i + 3) if lt > t0 + 0.7 else 1.0
        draw_icon(img, icon, x0 + 72, y0 + 70, 36, a * pulse)
        draw_text(img, (x0 + 134, y0 + 64), title, font("bold", 32), WHITE,
                  alpha=int(255 * a), anchor="lm", stroke=1)
        for j, s in enumerate(lines):
            draw_text(img, (x0 + 40, y0 + 140 + j * 45), s, font("reg", 26),
                      SUB, alpha=int(255 * a), anchor="lm")

    a = ease(lt, 2.2, 0.7) * A
    draw_text(img, (960, 945), "所有改动均记录原值 · 一键还原 · 绝不留后患",
              font("reg", 30), (196, 214, 236), alpha=int(255 * a))


def _stat_group(img, lt, t0, label, y_label, y_row1, y_row2,
                before, after, unit, scale_max, A):
    """一组前后对比条形图。"""
    a = ease(lt, t0, 0.6) * A
    if a <= 0.01:
        return
    draw_text(img, (140, y_label), label, font("bold", 34), WHITE,
              alpha=int(255 * a), anchor="lm", stroke=1)
    p = ease(lt, t0, 1.1)
    rows = [
        ("优化前", before, RED, (46, 22, 26), (255, 96, 96), RED_SOFT, y_row1),
        ("优化后", after, ACCENT, (14, 38, 46), (0, 208, 255),
         (140, 230, 255), y_row2),
    ]
    for tag, target, color, cfill, cline, ctxt, ry in rows:
        pill(img, 220, ry + 27, tag, font("reg", 28), a, fill=cfill,
             line=cline, txt_fill=ctxt, padx=24, pady=12)
        frac = (target / scale_max) * p
        bar_row(img, 340, ry, 1280, 54, frac, color, a)
        val = int(round(target * p))
        vx = 340 + max(int(1280 * frac), 6) + 18
        draw_text(img, (vx, ry + 27), f"{val} {unit}", font("bold", 36), ctxt,
                  alpha=int(255 * a), anchor="lm", stroke=1)


def scene_stats(img, lt, A):
    a = ease(lt, 0.0, 0.6) * A
    dy = (1 - ease(lt, 0.0, 0.6)) * 26
    draw_text(img, (960, 200 + dy), "实测数据 · 提升明显", font("bold", 56),
              WHITE, alpha=int(255 * a), stroke=2)
    a = ease(lt, 0.3, 0.6) * A
    draw_text(img, (960, 270), "同一台电脑，优化前后对比", font("light", 32),
              SUB, alpha=int(255 * a))

    _stat_group(img, lt, 0.7, "热点启动耗时", 352, 390, 460,
                47, 2, "秒", 50.0, A)
    _stat_group(img, lt, 1.7, "设备自动刷新", 612, 650, 720,
                2000, 27, "毫秒", 2200.0, A)

    a = ease(lt, 2.8, 0.7) * A
    draw_text(img, (960, 870), "5 项性能优化自动生效 · 停止热点后全部还原",
              font("reg", 32), ACCENT_SOFT, alpha=int(255 * a))


_STEPS = [
    ("下载运行", ["下载 LANLink.exe", "右键 → 以管理员身份运行",
              "允许 UAC 弹窗"]),
    ("启动局域网", ["确认无线网卡型号", "点击「启动局域网」",
                "2 秒完成，状态实时显示"]),
    ("好友加入", ["连接 Wi-Fi 或扫码加入", "游戏内选择「对局域网开放」",
              "好友列表直接进房间"]),
]


def scene_steps(img, lt, A):
    a = ease(lt, 0.0, 0.6) * A
    dy = (1 - ease(lt, 0.0, 0.6)) * 26
    draw_text(img, (960, 230 + dy), "三步开黑", font("bold", 56), WHITE,
              alpha=int(255 * a), stroke=2)
    a = ease(lt, 0.3, 0.6) * A
    draw_text(img, (960, 302), "从下载到进游戏，不到一分钟", font("light", 32),
              SUB, alpha=int(255 * a))

    for i, (title, lines) in enumerate(_STEPS):
        t0 = 0.6 + 0.4 * i
        a = ease(lt, t0, 0.65) * A
        dy = (1 - ease(lt, t0, 0.65)) * 34
        x0 = 90 + i * 600
        y0, y1 = 390 + dy, 830 + dy
        card(img, (x0, y0, x0 + 540, y1), a)
        pulse = 1.0
        if lt > t0 + 0.7:
            pulse = 0.9 + 0.1 * math.sin((lt - t0) * 2.2)
        _badge(img, x0 + 270, y0 + 82, 46, str(i + 1), a * pulse, fs=44)
        draw_text(img, (x0 + 270, y0 + 180), title, font("bold", 36), WHITE,
                  alpha=int(255 * a), stroke=1)
        for j, s in enumerate(lines):
            draw_text(img, (x0 + 270, y0 + 255 + j * 55), s, font("reg", 27),
                      SUB, alpha=int(255 * a))

    a = ease(lt, 1.9, 0.7) * A
    if a > 0.01:
        y = 472
        dashed_line(img, 634, 686, y, a)
        dashed_line(img, 1234, 1286, y, a)
        draw_text(img, (660, y), "›", font("bold", 40), ACCENT,
                  alpha=int(255 * a))
        draw_text(img, (1260, y), "›", font("bold", 40), ACCENT,
                  alpha=int(255 * a))

    a = ease(lt, 2.4, 0.7) * A
    draw_text(img, (960, 915), "多设备同时在线 · 扫码分享更快",
              font("reg", 30), DIM, alpha=int(255 * a))


def scene_outro(img, lt, A):
    p = clamp01(lt / 0.7)
    sc = 0.88 + 0.12 * ease_out_back(p)
    fa = ease(lt, 0.0, 0.5) * A
    logo = _LOGO.resize((int(130 * sc), int(130 * sc)), Image.Resampling.LANCZOS)
    if fa < 1:
        logo.putalpha(logo.getchannel("A").point(lambda v: int(v * fa)))
    float_y = int(6 * math.sin(lt * 1.1)) if lt > 1.0 else 0
    img.alpha_composite(logo, dest=(960 - logo.width // 2,
                                    195 - logo.height // 2 + float_y))

    a = ease(lt, 0.4, 0.6) * A
    draw_text(img, (960, 335), "立即下载体验", font("reg", 40), SUB,
              alpha=int(255 * a))

    a = ease(lt, 0.65, 0.7) * A
    dy = (1 - ease(lt, 0.65, 0.7)) * 24
    url = "github.com/HollowCyan/LANLink"
    draw_text(img, (960, 445 + dy), url, font("bold", 64), ACCENT_SOFT,
              alpha=int(255 * a), stroke=2)
    # URL 下方脉动光线
    if a > 0.01:
        glow = 0.55 + 0.45 * math.sin(lt * 2.4)
        lw = 620
        ov = Image.new("RGBA", (660, 12), (0, 0, 0, 0))
        ImageDraw.Draw(ov).rounded_rectangle(
            [330 - lw // 2, 3, 330 + lw // 2, 8], radius=2,
            fill=ACCENT + (int(200 * a * glow),))
        img.alpha_composite(ov, dest=(630, 495))

    a = ease(lt, 1.0, 0.7) * A
    if a > 0.01:
        pill(img, 960, 575, "LANLink.exe  ·  73 MB  ·  Windows 10 / 11",
             font("reg", 33), a, txt_fill=(216, 232, 248))

    alphas = [ease(lt, 1.4 + 0.18 * i, 0.55) * A for i in range(4)]
    chips_row(img, 690, ["MIT 开源", "开机自启", "崩溃自动报告", "日志一键导出"],
              font("reg", 30), alphas, padx=26,
              fill=(18, 30, 50), line=(52, 96, 140), txt=(206, 226, 246))

    a = ease(lt, 1.9, 0.7) * A
    draw_text(img, (960, 795), "作者：fly_space_why <fly_space_why@163.com>",
              font("reg", 30), DIM, alpha=int(255 * a))

    a = ease(lt, 2.3, 0.7) * A
    draw_text(img, (960, 900), "感谢观看 · 欢迎 Star，让更多人看到",
              font("reg", 34), (196, 214, 236), alpha=int(255 * a))


SCENES = [
    (0.0, 7.0, scene_title),
    (6.4, 14.4, scene_pain),
    (13.8, 21.4, scene_about),
    (20.8, 35.4, scene_shots),
    (34.8, 45.4, scene_perf),
    (44.8, 55.4, scene_stats),
    (54.8, 65.4, scene_steps),
    (64.8, 80.0, scene_outro),
]


def scene_alpha(t, s, e, fin=0.6, fout=0.6):
    """顺序式换场：重叠窗口 [e-0.6, e]（=[s, s+0.6]）前半段旧场景淡出、
    后半段新场景淡入，两者不同时可见——标题绝不叠字。
    首场景特殊处理：从 t=0 直接淡入。"""
    a = 1.0
    if t < s + fin:
        if s > 0:
            a = clamp01((t - (s + fin / 2)) / (fin / 2))
        else:
            a = clamp01(t / (fin / 2))
    if e < DURATION - 0.01 and t > e - fout:
        a = min(a, clamp01((e - fout / 2 - t) / (fout / 2)))
    return a


def draw_progress(img, t):
    """底部场景进度点。"""
    idx = 0
    for i, (s, _e, _f) in enumerate(SCENES):
        if t >= s:
            idx = i
    n = len(SCENES)
    gap = 16
    widths = [26 if i == idx else 10 for i in range(n)]
    total = sum(widths) + gap * (n - 1)
    ov = Image.new("RGBA", (total + 20, 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    x = 10
    for i, w in enumerate(widths):
        if i == idx:
            d.rounded_rectangle([x, 9, x + w, 21], radius=6,
                                fill=(0, 208, 255, 235))
        else:
            d.rounded_rectangle([x, 11, x + w, 19], radius=4,
                                fill=(95, 118, 150, 170))
        x += w + gap
    img.alpha_composite(ov, dest=(960 - total // 2 - 10, 1030))


# ---------------------------------------------------------------- 渲染
_LOGO = None
_BASE = None
_SHOTS = []
_GLLOW_A = None
_GLLOW_B = None
_VIGNETTE = None
_SHOT_MASK = None
_SHOT_SHADOW = None
_SHOT_BORDER = None


def load_assets():
    global _LOGO, _BASE, _GLLOW_A, _GLLOW_B, _VIGNETTE, _SHOTS
    global _SHOT_MASK, _SHOT_SHADOW, _SHOT_BORDER
    _LOGO = Image.open(LOGO_PATH).convert("RGBA")
    _BASE = build_background()
    _GLLOW_A = make_glow(760, (0, 150, 220), 70)
    _GLLOW_B = make_glow(680, (110, 80, 230), 60)
    _VIGNETTE = make_vignette()

    _SHOTS = []
    for name in ("dashboard", "devices", "settings", "help", "logs"):
        p = os.path.join(SHOTS_DIR, f"{name}.png")
        im = Image.open(p).convert("RGB")
        im = im.resize((int(_SHOT_W * _SHOT_SRC_SCALE),
                        int(_SHOT_H * _SHOT_SRC_SCALE)),
                       Image.Resampling.LANCZOS)
        _SHOTS.append(im)

    _SHOT_MASK = Image.new("L", (_SHOT_W, _SHOT_H), 0)
    ImageDraw.Draw(_SHOT_MASK).rounded_rectangle(
        [0, 0, _SHOT_W - 1, _SHOT_H - 1], radius=18, fill=255)

    _SHOT_SHADOW = Image.new("RGBA", (_SHOT_W + 40, _SHOT_H + 50), (0, 0, 0, 0))
    ImageDraw.Draw(_SHOT_SHADOW).rounded_rectangle(
        [20, 26, 20 + _SHOT_W, 26 + _SHOT_H], radius=18, fill=(0, 0, 0, 130))

    _SHOT_BORDER = Image.new("RGBA", (_SHOT_W + 8, _SHOT_H + 8), (0, 0, 0, 0))
    ImageDraw.Draw(_SHOT_BORDER).rounded_rectangle(
        [2, 2, 2 + _SHOT_W, 2 + _SHOT_H], radius=18,
        outline=(90, 130, 180, 200), width=3)


def render_frame(t):
    img = _BASE.copy()
    gx = int(760 + 60 * math.sin(t * 0.45))
    gy = int(300 + 40 * math.cos(t * 0.35))
    img.alpha_composite(_GLLOW_A, dest=(gx - _GLLOW_A.width // 2,
                                        gy - _GLLOW_A.height // 2))
    gx2 = int(1300 + 55 * math.cos(t * 0.4 + 1.2))
    gy2 = int(760 + 45 * math.sin(t * 0.3 + 0.6))
    img.alpha_composite(_GLLOW_B, dest=(gx2 - _GLLOW_B.width // 2,
                                        gy2 - _GLLOW_B.height // 2))
    img.alpha_composite(_STARS)
    draw_particles(img, t)

    for s, e, fn in SCENES:
        if s - 0.7 <= t <= e + 0.05:
            a = scene_alpha(t, s, e)
            if a > 0.004:
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                fn(layer, t - s, a)
                # 滑动转场：与顺序淡化同步——旧场景在前半段上移淡出，
                # 新场景在后半段自下方升入，位移窗口互不重叠
                if e < DURATION - 0.01 and t >= e - 0.6:
                    off = -int(clamp01((t - (e - 0.6)) / 0.3) * 160)
                elif t >= s + 0.3:
                    off = int((1 - clamp01((t - (s + 0.3)) / 0.3)) * 160)
                else:
                    off = 160 if s > 0 else 0
                if off == 0:
                    img.alpha_composite(layer)
                elif off > 0:
                    img.alpha_composite(layer.crop((0, 0, W, H - off)),
                                         dest=(0, off))
                else:
                    img.alpha_composite(layer.crop((0, -off, W, H)),
                                         dest=(0, 0))

    img.alpha_composite(_VIGNETTE)

    # 左上角品牌角标
    if t >= 6.5:
        a = int(185 * clamp01((t - 6.5) / 1.0))
        lg = _LOGO.resize((30, 30), Image.Resampling.LANCZOS)
        if a < 255:
            lg.putalpha(lg.getchannel("A").point(lambda v: int(v * a / 255)))
        img.alpha_composite(lg, dest=(40, 30))
        draw_text(img, (82, 45), "LANLink", font("bold", 24), WHITE,
                  alpha=a, anchor="lm")

    # 右下角水印
    if t > 4.0:
        draw_text(img, (1900, 1052),
                  "LANLink v1.1.0  ·  github.com/HollowCyan/LANLink",
                  font("reg", 24), (110, 132, 162),
                  alpha=int(150 * clamp01((t - 4.0) / 1.0)), anchor="rm")

    draw_progress(img, t)

    # 片尾渐隐到黑
    if t > DURATION - 1.4:
        k = clamp01((t - (DURATION - 1.4)) / 1.4)
        ov = Image.new("RGBA", (W, H), (0, 0, 0, int(255 * k)))
        img.alpha_composite(ov)
    return img


# ---------------------------------------------------------------- 背景音乐
def make_music(path, dur=DURATION, sr=44100):
    """合成 80 秒电子氛围 BGM（和弦 pad + 琶音 + 轻鼓点，后半段加入主旋律）。"""
    n = int(dur * sr)
    t = np.arange(n) / sr
    L = np.zeros(n)
    R = np.zeros(n)

    chords = [
        ([220.00, 261.63, 329.63], 110.00),   # Am
        ([174.61, 220.00, 261.63], 87.31),    # F
        ([261.63, 329.63, 392.00], 130.81),   # C
        ([196.00, 246.94, 293.66], 98.00),    # G
    ]
    seg = 4.0
    nseg = int(math.ceil(dur / seg))
    for si in range(nseg):
        tones, bassf = chords[si % 4]
        s = si * seg
        e = min(s + seg, dur)
        i0, i1 = int(s * sr), min(n, int(e * sr))
        if i0 >= n:
            break
        tt = t[i0:i1] - s
        env = np.clip(np.minimum(tt / 0.9, (seg - tt + 0.5) / 0.9), 0, 1)
        for k, f in enumerate(tones):
            base = (np.sin(2 * np.pi * f * tt + k * 0.7)
                    + 0.32 * np.sin(4 * np.pi * f * tt + k * 1.1))
            v = base * env * 0.085
            L[i0:i1] += v * (1.15 if k != 1 else 0.8)
            R[i0:i1] += v * (0.85 if k != 1 else 1.15)
        vb = np.sin(2 * np.pi * bassf * tt) * env * 0.20
        L[i0:i1] += vb
        R[i0:i1] += vb

        step = 0.25
        for j in range(int(seg / step) + 1):
            ts = s + j * step
            if ts >= dur - 0.05:
                break
            j0 = int(ts * sr)
            j1 = min(n, j0 + int(0.4 * sr))
            tt2 = np.arange(j1 - j0) / sr
            f = tones[j % 3] * 2.0
            env2 = np.exp(-tt2 * 8.0) * np.clip(tt2 * 300, 0, 1)
            v = (np.sin(2 * np.pi * f * tt2)
                 + 0.28 * np.sin(4 * np.pi * f * tt2)) * env2 * 0.062
            pan = 0.5 + 0.32 * (1 if j % 2 else -1)
            L[j0:j1] += v * (1 - pan) * 1.5
            R[j0:j1] += v * pan * 1.5

        # 后半段主旋律
        if s >= 40.0:
            for off, k in ((0.5, 2), (1.5, 1), (2.0, 2), (3.0, 0)):
                ts = s + off
                if ts >= dur - 0.1:
                    break
                j0 = int(ts * sr)
                j1 = min(n, j0 + int(1.2 * sr))
                tt2 = np.arange(j1 - j0) / sr
                f = tones[k] * 4.0
                vib = 1 + 0.005 * np.sin(2 * np.pi * 5.5 * tt2)
                env2 = np.exp(-tt2 * 2.0) * np.clip(tt2 * 30, 0, 1)
                v = np.sin(2 * np.pi * f * vib * tt2) * env2 * 0.050
                L[j0:j1] += v * 0.9
                R[j0:j1] += v * 1.1

    rng = np.random.default_rng(5)
    for b in range(int(dur)):
        i0 = int(b * sr)
        i1 = min(n, i0 + int(0.3 * sr))
        if i0 >= n:
            break
        tt3 = np.arange(i1 - i0) / sr
        fsw = 46 + 90 * np.exp(-tt3 * 30)
        ph = 2 * np.pi * np.cumsum(fsw) / sr
        v = np.sin(ph) * np.exp(-tt3 * 12) * 0.30
        L[i0:i1] += v
        R[i0:i1] += v
    for b in np.arange(0.5, dur, 1.0):
        i0 = int(b * sr)
        i1 = min(n, i0 + int(0.12 * sr))
        if i0 >= n:
            break
        tt4 = np.arange(i1 - i0) / sr
        noise = rng.standard_normal(i1 - i0)
        noise = np.diff(noise, prepend=noise[:1])
        v = noise * np.exp(-tt4 * 55) * 0.030
        L[i0:i1] += v
        R[i0:i1] += v * 0.8

    fin = int(1.6 * sr)
    fout = int(3.0 * sr)
    for ch in (L, R):
        ch[:fin] *= np.linspace(0, 1, fin)
        ch[-fout:] *= np.linspace(1, 0, fout)
    peak = max(np.abs(L).max(), np.abs(R).max(), 1e-9)
    L *= 0.88 / peak
    R *= 0.88 / peak

    data = np.stack([L, R], axis=1)
    data = np.tanh(data * 1.15) / np.tanh(1.15) * 0.95
    pcm = (data * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- ffmpeg
def find_ffmpeg():
    try:
        import imageio_ffmpeg  # type: ignore
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def ffmpeg_info(exe):
    out = subprocess.run([exe, "-version"], capture_output=True).stdout.decode(
        "utf-8", "replace")
    first = out.splitlines()[0] if out else ""
    enc = subprocess.run([exe, "-encoders"], capture_output=True)
    enc_txt = (enc.stdout + enc.stderr).decode("utf-8", "replace")
    old = "version N-" in first or not re.search(r"version\s+\d", first)
    return first, old, enc_txt


def build_cmd(exe, old, enc_txt, wav, out):
    if " aac" in enc_txt:
        acodec = ["-c:a", "aac", "-b:a", "192k"]
        extra = ["-strict", "-2"] if old else []
    elif "libmp3lame" in enc_txt:
        acodec, extra = ["-c:a", "libmp3lame", "-b:a", "192k"], []
    else:
        acodec, extra = ["-an"], []
    cmd = [exe, "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-"]
    if wav:
        cmd += ["-i", wav]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-pix_fmt", "yuv420p"]
    if wav:
        cmd += acodec + extra
    if not old:
        cmd += ["-movflags", "+faststart"]
    if wav:
        cmd += ["-shortest"]
    cmd += [out]
    return cmd


def encode(frames_iter, nframes, wav, out, exe, old, enc_txt, quiet=False):
    cmd = build_cmd(exe, old, enc_txt, wav, out)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for i, frame in enumerate(frames_iter):
            p.stdin.write(frame.convert("RGB").tobytes())
            if not quiet and i % 300 == 0:
                print(f"  帧 {i}/{nframes} ({i * 100 // max(1, nframes)}%)",
                      flush=True)
            if p.poll() is not None:
                raise RuntimeError("ffmpeg 提前退出")
    finally:
        try:
            p.stdin.close()
        except Exception:
            pass
    err = p.stderr.read().decode("utf-8", "replace") if p.stderr else ""
    rc = p.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg 失败 rc={rc}\n{err[-2000:]}")
    return err


# ---------------------------------------------------------------- 入口
def run_preview(times):
    load_assets()
    prev = os.path.join(OUT_DIR, "preview")
    os.makedirs(prev, exist_ok=True)
    for t in times:
        img = render_frame(t)
        path = os.path.join(prev, f"t{t:05.1f}.png")
        img.convert("RGB").save(path)
        print("预览:", path)


def run_selftest():
    load_assets()
    exe = find_ffmpeg()
    if not exe:
        print("找不到 ffmpeg")
        return 1
    first, old, enc = ffmpeg_info(exe)
    print("ffmpeg:", first)
    print("老旧版本:", old, "| mp3:", "libmp3lame" in enc, "| aac:", " aac" in enc)
    tmp = os.path.join(os.environ.get("TEMP", "."), "lanlink_selftest.mp4")
    frames = (render_frame(i / FPS) for i in range(30))
    encode(frames, 30, None, tmp, exe, old, enc, quiet=True)
    size = os.path.getsize(tmp)
    print(f"自检通过: {tmp} ({size} bytes)")
    os.remove(tmp)
    return 0


def run_render():
    load_assets()
    os.makedirs(OUT_DIR, exist_ok=True)
    exe = find_ffmpeg()
    if not exe:
        print("找不到 ffmpeg")
        return 1
    first, old, enc = ffmpeg_info(exe)
    print("ffmpeg:", first)

    wav = os.path.join(OUT_DIR, "_bgm.wav")
    print("合成背景音乐 ...", flush=True)
    make_music(wav)

    out = os.path.join(OUT_DIR, "LANLink_v1.1.0.mp4")
    print(f"渲染 {NFRAMES} 帧 @ {FPS}fps ...", flush=True)

    def frames():
        for i in range(NFRAMES):
            yield render_frame(i / FPS)

    encode(frames(), NFRAMES, wav, out, exe, old, enc)
    try:
        os.remove(wav)
    except OSError:
        pass
    print(f"完成: {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="LANLink 宣传视频生成器")
    ap.add_argument("--preview", action="store_true", help="只渲染预览帧")
    ap.add_argument("--selftest", action="store_true", help="编码管线自检")
    ap.add_argument("--times", type=float, nargs="*", default=None,
                    help="预览帧时间点")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if args.preview:
        run_preview(args.times or [3.2, 10.5, 17.6, 27.5, 40.0, 49.5, 59.5, 73.0])
        return 0
    return run_render()


if __name__ == "__main__":
    sys.exit(main())
