#!/usr/bin/env python3
"""S-Timer (Sheolware) — cam ve ışık almış butonlu (skeuomorfik) Linux kapatma zamanlayıcısı.
Arayüz İngilizcedir; kod açıklamaları Türkçe.

Çalıştırma:
    python3 kapatici.py           # süre dolunca bilgisayarı kapatır
    python3 kapatici.py --test    # test modu: hiçbir şeyi kapatmaz

Kullanım:
    Start veya Boşluk      başlat / duraklat (Pause) / devam (Resume)
    Kaydırak               süreyi seç (5 min – 3 h); hazır süreler ve özel (Custom) kutu da var
    Custom                 dakika (75) ya da saat:dakika süre (2:15); "min" yazısına tıklayınca
                           kapanma saati yazılır (23:30)
    + 5 min                sayım sürerken süreye 5 dakika ekler (son dakika bildiriminde de var)
    Minimize veya Esc      ekranın sağ alt köşesindeki mini pencereye geç

systemd kullanılmaz: kapatma ve uyku kilidi, menüdeki "Shut Down" gibi masaüstü oturumundan
(KDE, Xfce, GNOME) D-Bus üzerinden istenir. Bildirimler her masaüstünün uyduğu freedesktop
bildirim standardıyla gider.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.util
import math
import os
import shutil
import subprocess
import sys
import time
import zlib
from datetime import datetime, timedelta
from functools import partial

from PySide6.QtCore import (Q_ARG, Q_RETURN_ARG, SLOT, QAbstractAnimation, QEasingCurve, QEvent, QMetaObject,
                            QObject, QParallelAnimationGroup, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
                            QRegularExpression, QSettings, QStandardPaths, Qt, QTimer, QVariantAnimation, Signal,
                            Slot)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontMetricsF, QGuiApplication, QIcon, QImage,
                           QKeySequence, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
                           QPixmap, QPolygonF, QRadialGradient, QRegularExpressionValidator, QShortcut,
                           QTransform)
from PySide6.QtNetwork import QLocalServer, QLocalSocket

try:  # masaüstüyle konuşmak için (kapatma, uyku kilidi, bildirim); bazı dağıtımlarda ayrı paket olarak gelir
    from PySide6.QtDBus import QDBus, QDBusConnection, QDBusInterface, QDBusMessage
except ImportError:
    QDBus = QDBusConnection = QDBusInterface = QDBusMessage = None
from PySide6.QtWidgets import (QAbstractButton, QApplication, QGraphicsBlurEffect,
                               QGraphicsOpacityEffect, QGraphicsPixmapItem,
                               QGraphicsScene,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget)

APP_NAME = "S-Timer"
DESKTOP_ID = "s-timer"  # install.sh'in menüye eklediği kaydın adı
SLIDER_MIN, SLIDER_MAX, SLIDER_STEP = 1, 180, 1   # sürüklerken dakika dakika ayarlanır
WHEEL_STEP = 5                                    # fare tekerleği: hızlı ayar için 5 dakika
CUSTOM_MAX = 24 * 60
PRESETS = (15, 30, 45, 60, 90, 120, 150, 180)
WARN_SECONDS = 60
# kapatma istendikten sonra bilgisayar hâlâ açıksa (ör. kaydedilmemiş bir belge yüzünden durdurulduysa) bu kadar
# saniye sonra başa dön; GNOME/MATE'nin 60 sn'lik onay penceresinden uzun olmalı
SHUTDOWN_STALL_SECONDS = 90

RED = QColor("#FF3B30")
AMBER = QColor("#FFB020")
GREEN = QColor("#4CD964")
WHITE = QColor("#FFFFFF")
GREY = QColor("#8E8E93")
RING_COLORS = {
    "idle": (QColor("#E0201A"), QColor("#FF9F43")),
    "running": (QColor("#E0201A"), QColor("#FF9F43")),
    "paused": (QColor("#FF9F1A"), QColor("#FFE07A")),
    "danger": (QColor("#FF2A2A"), QColor("#FF8A5C")),
    "done": (QColor("#FF2A2A"), QColor("#FF7A9A")),
    "test": (QColor("#2FBF5A"), QColor("#7CF0A0")),
}
LED_COLORS = {"idle": RED, "running": RED, "danger": RED, "done": RED, "paused": AMBER, "test": GREEN}

FONT_FAMILIES = ["Noto Sans", "Fira Sans", "Cantarell", "Sans Serif"]


# ── Yardımcılar ────────────────────────────────────────────────────────────
def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = clamp(t, 0.0, 1.0)
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t,
                           a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t,
                           a.alphaF() + (b.alphaF() - a.alphaF()) * t)


def alpha(c: QColor, a: float) -> QColor:
    c = QColor(c)
    c.setAlpha(int(clamp(a, 0, 255)))
    return c


def css_rgba(c: QColor) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})"


def make_font(px: int, weight=QFont.Weight.Normal, tnum: bool = False, spacing: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(px)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    if tnum:  # eşit genişlikli rakamlar: geri sayım titremesin
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except Exception:
            pass
    return f


def fitted_font(text: str, max_w: float, px: int, weight, min_px: int = 16) -> QFont:
    while px > min_px:
        f = make_font(px, weight, tnum=True)
        if QFontMetricsF(f).horizontalAdvance(text) <= max_w:
            return f
        px -= 2
    return make_font(min_px, weight, tnum=True)


def fmt_clock(secs: float) -> str:
    secs = max(0, int(math.ceil(secs - 1e-6)))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_human(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    parts = []
    if h:
        parts.append(f"{h} h")
    if m or not h:
        parts.append(f"{m} min")
    return " ".join(parts)


def preset_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    num = str(int(hours)) if hours.is_integer() else f"{hours:.1f}"
    return f"{num} h"


def parse_custom(text: str) -> int | None:
    """'75' → 75 dk, '1:30' → 90 dk."""
    t = text.strip()
    if not t:
        return None
    try:
        if ":" in t:
            h, _, m = t.partition(":")
            total = int(h or 0) * 60 + int(m or 0)
        else:
            total = int(t)
    except ValueError:
        return None
    return clamp(total, 1, CUSTOM_MAX) if total > 0 else None


def parse_clock(text: str) -> tuple[int, int] | None:
    """Saat: "23:30", "9:05", "2330", "930" ya da yalnızca saat "23" → (saat, dakika)."""
    t = text.strip()
    if not t:
        return None
    try:
        if ":" in t:
            hs, _, ms = t.partition(":")
            if not hs or not ms:
                return None  # "23:" henüz eksik
            h, m = int(hs), int(ms)
        elif len(t) <= 2:
            h, m = int(t), 0
        else:
            h, m = int(t[:-2]), int(t[-2:])
    except ValueError:
        return None
    return (h, m) if h < 24 and m < 60 else None


def next_clock(hm: tuple[int, int], now: datetime) -> datetime:
    """Bu saatin bir sonraki gelişi: bugün geçtiyse yarın."""
    t = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def soft_shadow(w: float, h: float, radius: float, blur: float, color: QColor, dpr: float):
    """Yuvarlatılmış dikdörtgen için gerçek gauss bulanıklıklı gölge üretir."""
    pad = int(blur * 2)
    W, H = int(math.ceil((w + 2 * pad) * dpr)), int(math.ceil((h + 2 * pad) * dpr))
    src = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    src.fill(Qt.GlobalColor.transparent)
    p = QPainter(src)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(pad * dpr, pad * dpr, w * dpr, h * dpr), radius * dpr, radius * dpr)
    p.end()
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(src))
    blur_fx = QGraphicsBlurEffect()
    blur_fx.setBlurRadius(blur * dpr)
    blur_fx.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(blur_fx)
    scene.addItem(item)
    out = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    scene.render(p, QRectF(0, 0, W, H), QRectF(0, 0, W, H))
    p.end()
    out.setDevicePixelRatio(dpr)
    return out, pad


def rounded(r: QRectF, rad: float, corners=None) -> QPainterPath:
    """Yuvarlak köşeli dikdörtgen. `corners` = (sol-üst, sağ-üst, sağ-alt, sol-alt) verilirse yalnızca
    o köşeler yuvarlanır (bitişik buton gruplarında iç köşeler düz kalır)."""
    path = QPainterPath()
    if corners is None or all(corners):
        path.addRoundedRect(r, rad, rad)
        return path
    tl, tr, br, bl = (rad if c else 0.0 for c in corners)
    x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
    path.moveTo(x0 + tl, y0)
    path.lineTo(x1 - tr, y0)
    if tr:
        path.arcTo(QRectF(x1 - 2 * tr, y0, 2 * tr, 2 * tr), 90, -90)
    path.lineTo(x1, y1 - br)
    if br:
        path.arcTo(QRectF(x1 - 2 * br, y1 - 2 * br, 2 * br, 2 * br), 0, -90)
    path.lineTo(x0 + bl, y1)
    if bl:
        path.arcTo(QRectF(x0, y1 - 2 * bl, 2 * bl, 2 * bl), -90, -90)
    path.lineTo(x0, y0 + tl)
    if tl:
        path.arcTo(QRectF(x0, y0, 2 * tl, 2 * tl), 180, -90)
    path.closeSubpath()
    return path


# Düz yüzey renkleri: buton zemini, komşular arasındaki ince çizgi, çukur (kaydırak oluğu, Custom kutusu)
# ve çukurun kenarı
FLAT_SURFACE = QColor("#1C1C1F")
FLAT_SEAM = QColor("#0A0A0C")
FLAT_WELL = QColor("#0F0F11")
FLAT_EDGE = QColor("#2C2C30")


CHROME_STOPS = ((0.0, "#FFFFFF"), (0.45, "#CACBCF"), (0.5, "#8C8D92"), (0.78, "#DADBDF"), (1.0, "#9A9BA0"))


RED_CHROME_STOPS = ((0.0, "#FFB3AC"), (0.45, "#FF4A3D"), (0.5, "#B3140D"), (0.78, "#FF5D50"), (1.0, "#C8231A"))


def chrome_brush(top: float, bottom: float, tint: QColor | None = None, k: float = 0.0,
                 stops=CHROME_STOPS) -> QBrush:
    """Krom harf/ikon dolgusu: üstü parlak, ortadan keskin koyuya geçer."""
    g = QLinearGradient(0, top, 0, bottom)
    for pos, col in stops:
        g.setColorAt(pos, mix(QColor(col), tint, k) if tint is not None else QColor(col))
    return QBrush(g)


def draw_chrome_text(p: QPainter, pos: QPointF, font: QFont, text: str,
                     tint: QColor | None = None, k: float = 0.0, stops=CHROME_STOPS) -> QPainterPath:
    path = QPainterPath()
    path.addText(pos, font, text)
    br = path.boundingRect()
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 210))
    p.drawPath(path.translated(0, 1.2))
    p.setBrush(chrome_brush(br.top(), br.bottom(), tint, k, stops))
    p.drawPath(path)
    p.restore()
    return path


# "SHEOLWARE" — Michroma (SIL OFL) harf şekillerinden bir kez çıkarılmış vektör yol: 100 px, harf aralığı 24.
# Biçim: zlib + base64; içi "M x,y" / "L x,y" / "C x1,y1,x2,y2,x,y" (koordinatlar ×10).
SHEOLWARE_GLYPHS = (
    "eNpNl7lhRCEMRFvZAgg4JYg3Xfffjt8M30dgM0Z83Ze/ds+y5nm9DXotu68yT3LWMneF0KLMmGVXCKuXPBDmfL0zZ5kjSs7DWUs2"
    "HvT9esfugCgBcfZZVm7O8fqMykVDWB980nZpm0/aLG3Cqubr3aoAvEYZe6NQGTle79HKWFlaljE4ahkNzUbpe5ZaOs/43XhYeVPL"
    "Km3wA1/x7NIdMWXtEokmr/fpBXNbR4PgCz3kHRaLZYXZWKPU12cFnDGIh7UEwjAfHDK+l9ZgnEVOG+jL7V6nLG4xOFfZ+1wNTm1o"
    "dMrB/raHzz7hv1s3eAu0E/CTSoMTS2ZDzpGcUxKWrQ7YwmZxP5Ga+BzjRpHHN3bF4raVaD6k/W64HcM536P6umMb7zv+34RRCsGp"
    "4V/JGtIZjVpHZ2lTuTAeImLM8xanwYXDjtcpCzEsqjjg4Ljx7DZhlgFu/RA73reJx8Q2ghOWR7F1FDaAOBDHQRQH4eN8fYL0GlIg"
    "UHhM5QgvSZxMeK4mJwpgFV4YKf9wbpy1TyOrGn4nuzpKE7mppD9k1CRSB00Wxvo0QeAQKR4EuX0gxhKhKhEOsUVww3MhRSScxFQl"
    "7EqO4PjER5kYlIQ2Eza4PRUVEixvWLrBu1MFovT+xFm8k3A2LMxQwovfUk7lIJ8Qk9jK80DHJtVUdiU6WUu5hX63fH2Iik5FZ5FV"
    "+HgdhXTxVKFHtZiKLxeSgzcjYaUUjC1NJGKhGX8f1RJWxZFoVKiqk66TSpFuypsgdqJE6tNtJ8XNWH3aZJlLKcVbxa3GEk5Vznk7"
    "T/RUS+ICx7s14Z+fXvXVBmHJiNfHqAlMcv4XkBavT69n/0Mi9qZc/AHmYNofIj0eHn/oT5LQVw+S434RzmBC6e70A45Eqhv+AmtB"
    "Vtd/yPz7bZo/CJ+Lmu0f+pNk6bPGvmkzzpnOm3GGEibUMq+O77FVIEtXahqqFD3Ipu9yKYeXWiuCJo/S6a7vEnuXr9TuxdxAITYa"
    "lmykkk7C02lJQ42otymafSKBQ+1EHXwq50xjjqQE70CKmFHKx+qS/rpI9W7ucPaWieIt8YeUtukowmyZastzON/n0LSgoHEg38yJ"
    "2U1/H/OciwKRkCm7li7C7XmuPa9eM9RuUXVGu8oD8tozqRSbCEgbfYEq2Ei+eV+EuwDdDjQr+xTu180I7Hb8XOuJBQP1ODxo2x0w"
    "Ruu6MZxDmUnUpoaeAm3D3Tt+s+DJh/rjFtfgHMhWEc6hUB/NZ4lWGU7N20AYgm4aTBSkEmUrA59SnNLm1uJcVW1F3y1GZaiBLo90"
    "LwPU45DL11D/hOei+uX/C6yVkLPmoq4HPO8yTBz6jY28bA6eyONKbmrrVqapYqSeJok1vpGTEUc3GoT72qmWb8u1h8gVP6779ZzV"
    "qd0UvKzhyakvlpJOk5Gc2cfzjaTsT/7u9YwydXuphLhHy6H21by3qCYwBTCvdWPfeUjiqyXhggs8BYScQxfdmq12pznYw2Yqp1uM"
    "wmDJjoyVUbCsnsJnjR1R2+Bal1EKu810JthwJ4c84XT5yaUvpI/beYzU2lZ7Wq2B+9Mih/+hv/fuVKENzndR+23OcVcuAHHmSyEN"
    "Nl/tuCC1wpmWVNO9WnEu6OPp2zSqZwbEVutng/vEao/Wv7K/0suY7vZQagmQLRf80RIBF6EQdUuXxuXtIgLzvPvl9rVlyjKX+EVD"
    "1O297l59nT6vVUfzD/A+284oZzMhmeLnuMFAOOignlkrPZv9CECMtXWANPOXrvCSVrBaybXmKV6laFv+klC3nQ/qLFSfB87LRlCD"
    "HUT2dn+T2q6ryaF2bbI3cq19lcRhV5d+WqPY6c9Zah+sS9qGaGYWouYjF52Tz8g8CgwhlM3VfRPN0f0BP7Rkn7tXagkG7sAMxTPG"
    "+Ycu1/40yM+Pb79MdDWdvGPFIn2Hn5eLEuCZpxBovDCoMIBMGPLoUd0t0+SOKSvVHGhZAE070/ZdfewKFfQF+PZzkTZYo+ZX8jT/"
    "XQCI1cNdjUOuU7Z3SVZeeEk7o3rlPtpTtW+fHc82DgPYQCIBFf6TzI2Tj19+gSz/Yr2rT5Fc6LWoaT3/Q0prqOzrf8i7CWS2wn/w"
    "7kF+8A+66nmgjvMH/wnNiG9QeNv8"
)
_sheolware: QPainterPath | None = None


def sheolware_path() -> QPainterPath:
    global _sheolware
    if _sheolware is None:
        raw = zlib.decompress(base64.b64decode("".join(SHEOLWARE_GLYPHS))).decode()
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for tok in raw.split():
            v = [int(n) / 10 for n in tok[1:].split(",")]
            if tok[0] == "M":
                path.moveTo(*v)
            elif tok[0] == "L":
                path.lineTo(*v)
            else:
                path.cubicTo(*v)
        _sheolware = path
    return QPainterPath(_sheolware)


def draw_text_shadow(p: QPainter, pos: QPointF, text: str, color: QColor,
                     shadow: QColor = QColor(0, 0, 0, 170), dy: float = 1.0):
    p.setPen(shadow)
    p.drawText(pos + QPointF(0, dy), text)
    p.setPen(color)
    p.drawText(pos, text)


def ring_brush(c: QPointF, prog: float, ca: QColor, cb: QColor, scale: float = 1.0) -> QBrush:
    """Tepeden saat yönünde dolan yay için gradyan: başta `ca`, uçta `cb`. Gradyanın kesik
    noktası halkanın boş kısmının ortasında kalır, böylece yuvarlak uçlar doğru renkte olur."""
    prog = clamp(prog, 0.001, 1.0)
    s1 = (1 - prog) / 2
    g = QConicalGradient(c, 90 + 180 * (1 - prog))
    a, b = alpha(ca, ca.alpha() * scale), alpha(cb, cb.alpha() * scale)
    g.setColorAt(0.0, b)
    g.setColorAt(s1, b)
    g.setColorAt(1 - s1, a)
    g.setColorAt(1.0, a)
    return QBrush(g)


def paint_glass_dome(p: QPainter, c: QPointF, Rd: float, Wc: float, prog: float, ca: QColor, cb: QColor,
                     color: QColor, pulse: float = 0.0, lvl: float = 1.0, lv: float = 1.0,
                     glass_r: float | None = None):
    """Ana kubbenin minyatürü (mini pencere ve uygulama simgesi): kırmızı→turuncu dolum kanalı, siyah
    çerçeve ve alttan ışık alan cam. pulse: son dakika nabzı, lvl: dolum ışığı, lv: camın altındaki ışık."""
    r = Rd + Wc / 2 - 0.4  # iç kenar kubbenin altına biraz girer
    outer, inner = r + Wc / 2, r - Wc / 2
    channel = QPainterPath()
    channel.addEllipse(c, outer, outer)
    channel.addEllipse(c, inner, inner)  # çift-tek dolgu: halka biçimi
    rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
    span = int(-prog * 360 * 16)
    cap = Qt.PenCapStyle.RoundCap
    if prog > 0.001:  # kanal dışına sızan ışık
        p.setBrush(Qt.BrushStyle.NoBrush)
        for extra, k in ((Wc * 1.5, 0.12), (Wc * 0.76, 0.20)):
            p.setPen(QPen(ring_brush(c, prog, ca, cb, k * (1 + 0.9 * pulse) * lvl), Wc + extra,
                          Qt.PenStyle.SolidLine, cap))
            p.drawArc(rect, 90 * 16, span)
    floor = QRadialGradient(c, outer)
    floor.setColorAt(inner / outer, QColor("#000000"))
    floor.setColorAt(1.0, QColor("#141416"))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(channel, floor)
    p.save()
    p.setClipPath(channel)
    if prog > 0.001:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring_brush(c, prog, ca, cb, 0.45 * (1 + 0.6 * pulse) * lvl), Wc + 1.6, Qt.PenStyle.SolidLine, cap))
        p.drawArc(rect, 90 * 16, span)
        p.setPen(QPen(ring_brush(c, prog, ca, cb, lvl), Wc * 0.74, Qt.PenStyle.SolidLine, cap))
        p.drawArc(rect, 90 * 16, span)
        hr = r - Wc * 0.15  # dolumun üstünde ince parlaklık
        p.setPen(QPen(QColor(255, 255, 255, 70), 0.9, Qt.PenStyle.SolidLine, cap))
        p.drawArc(QRectF(c.x() - hr, c.y() - hr, 2 * hr, 2 * hr), 90 * 16, span)
        ang = math.radians(90 - prog * 360)  # yayın ucundaki parlak nokta
        pt = QPointF(c.x() + r * math.cos(ang), c.y() - r * math.sin(ang))
        halo = QRadialGradient(pt, Wc)
        halo.setColorAt(0, QColor(255, 255, 255, 160))
        halo.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(pt, Wc, Wc)
        p.setBrush(WHITE)
        p.drawEllipse(pt, 1.0, 1.0)
    og = QLinearGradient(c.x(), c.y() - outer, c.x(), c.y() + outer)  # kanalın iç gölgesi
    og.setColorAt(0, QColor(0, 0, 0, 220))
    og.setColorAt(1, QColor(0, 0, 0, 40))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QBrush(og), Wc * 0.48))
    p.drawEllipse(c, outer, outer)
    p.restore()
    lip = QLinearGradient(c.x(), c.y() - outer, c.x(), c.y() + outer)
    lip.setColorAt(0, QColor(255, 255, 255, 0))
    lip.setColorAt(1, QColor(255, 255, 255, 60))
    p.setPen(QPen(QBrush(lip), 0.8))
    p.drawEllipse(c, outer + 0.4, outer + 0.4)

    rg = QLinearGradient(c.x(), c.y() - Rd, c.x(), c.y() + Rd)  # siyah çerçeve, üstten ışık alır
    for pos, col in ((0, "#6E6E72"), (0.18, "#2A2A2C"), (0.5, "#0A0A0A"), (0.85, "#1D1D1F"), (1, "#4C4C50")):
        rg.setColorAt(pos, QColor(col))
    p.setPen(QPen(QColor(0, 0, 0), 0.9))
    p.setBrush(rg)
    p.drawEllipse(c, Rd, Rd)
    Ri = glass_r or Rd * 0.75  # cam; çevresinde kalın siyah çerçeve
    bevel = QLinearGradient(c.x(), c.y() - Ri, c.x(), c.y() + Ri)
    bevel.setColorAt(0, QColor("#000000"))
    bevel.setColorAt(1, QColor("#606064"))
    p.setPen(QPen(QBrush(bevel), 0.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(c, Ri + 0.45, Ri + 0.45)
    sphere = QPainterPath()
    sphere.addEllipse(c, Ri, Ri)
    sg = QRadialGradient(QPointF(c.x(), c.y() - Ri * 0.35), Ri * 1.35)
    sg.setColorAt(0, QColor("#303034"))
    sg.setColorAt(0.55, QColor("#0B0B0D"))
    sg.setColorAt(1, QColor("#000000"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(sg)
    p.drawPath(sphere)
    p.save()
    p.setClipPath(sphere)
    bounce = QRadialGradient(QPointF(c.x(), c.y() + Ri * 0.72), Ri * 1.08)
    bounce.setColorAt(0, alpha(mix(color, QColor(255, 120, 80), 0.25), 230 * lv))
    bounce.setColorAt(0.5, alpha(color.darker(125), 170 * lv))
    bounce.setColorAt(1, alpha(color.darker(200), 0))
    p.fillRect(QRectF(c.x() - Ri, c.y() - Ri, 2 * Ri, 2 * Ri), bounce)
    gloss = QRectF(c.x() - Ri * 0.78, c.y() - Ri * 0.97, Ri * 1.56, Ri * 0.80)
    gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
    gg.setColorAt(0, QColor(255, 255, 255, 130))
    gg.setColorAt(1, QColor(255, 255, 255, 5))
    p.setBrush(gg)
    p.drawEllipse(gloss)
    p.restore()


SEGMENTS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
            "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg"}


def seven_segment_paths(text: str, center: QPointF, H: float) -> tuple[QPainterPath, QPainterPath]:
    """Eski dijital saatlerdeki gibi 7 parçalı rakamlar: (yanan parçalar, sönük parçalar)."""
    W, t, gap, colw, skew = H * 0.54, H * 0.13, H * 0.17, H * 0.22, 0.09
    g = t * 0.16
    total = sum(colw if ch == ":" else W for ch in text) + gap * (len(text) - 1)
    x = center.x() - total / 2
    top = center.y() - H / 2
    lit, off = QPainterPath(), QPainterPath()
    lit.setFillRule(Qt.FillRule.WindingFill)
    off.setFillRule(Qt.FillRule.WindingFill)

    def poly(pts):  # hafif italik: eski LED ekranlar gibi
        return QPolygonF([QPointF(px + (center.y() - py) * skew, py) for px, py in pts])

    def hseg(x0, x1, y):
        return [(x0, y), (x0 + t / 2, y - t / 2), (x1 - t / 2, y - t / 2), (x1, y),
                (x1 - t / 2, y + t / 2), (x0 + t / 2, y + t / 2)]

    def vseg(xc, y0, y1):
        return [(xc, y0), (xc + t / 2, y0 + t / 2), (xc + t / 2, y1 - t / 2), (xc, y1),
                (xc - t / 2, y1 - t / 2), (xc - t / 2, y0 + t / 2)]

    for ch in text:
        if ch == ":":
            d = t * 0.5
            for cy in (top + H * 0.31, top + H * 0.71):
                cx = x + colw / 2
                lit.addPolygon(poly([(cx - d, cy - d), (cx + d, cy - d), (cx + d, cy + d), (cx - d, cy + d)]))
                lit.closeSubpath()
            x += colw + gap
            continue
        L, T = x, top
        segs = {"a": hseg(L + t / 2 + g, L + W - t / 2 - g, T + t / 2),
                "g": hseg(L + t / 2 + g, L + W - t / 2 - g, T + H / 2),
                "d": hseg(L + t / 2 + g, L + W - t / 2 - g, T + H - t / 2),
                "f": vseg(L + t / 2, T + t / 2 + g, T + H / 2 - g),
                "b": vseg(L + W - t / 2, T + t / 2 + g, T + H / 2 - g),
                "e": vseg(L + t / 2, T + H / 2 + g, T + H - t / 2 - g),
                "c": vseg(L + W - t / 2, T + H / 2 + g, T + H - t / 2 - g)}
        on = SEGMENTS.get(ch, "")
        for name, pts in segs.items():
            target = lit if name in on else off
            target.addPolygon(poly(pts))
            target.closeSubpath()
        x += W + gap
    return lit, off


def seven_segment_width(text: str, H: float) -> float:
    return sum(H * 0.22 if ch == ":" else H * 0.54 for ch in text) + H * 0.17 * (len(text) - 1)


def draw_icon(p: QPainter, name: str, r: QRectF, color: QColor, width: float = 2.0):
    p.save()
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx, cy = r.center().x(), r.center().y()
    s = min(r.width(), r.height())
    if name == "power":
        rad = s * 0.36
        p.drawArc(QRectF(cx - rad, cy - rad + s * 0.05, rad * 2, rad * 2), 125 * 16, 290 * 16)
        p.drawLine(QPointF(cx, cy - s * 0.44), QPointF(cx, cy - s * 0.02))
    elif name == "play":
        path = QPainterPath()
        path.moveTo(cx - s * 0.20, cy - s * 0.30)
        path.lineTo(cx + s * 0.30, cy)
        path.lineTo(cx - s * 0.20, cy + s * 0.30)
        path.closeSubpath()
        p.setBrush(color)
        p.drawPath(path)
    elif name == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        bw, bh = s * 0.21, s * 0.62
        p.drawRoundedRect(QRectF(cx - s * 0.25, cy - bh / 2, bw, bh), bw * 0.3, bw * 0.3)
        p.drawRoundedRect(QRectF(cx + s * 0.25 - bw, cy - bh / 2, bw, bh), bw * 0.3, bw * 0.3)
    elif name == "close":
        d = s * 0.27
        p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
    elif name == "dock":  # →|  sağ alt köşeye in
        p.drawLine(QPointF(cx - s * 0.36, cy), QPointF(cx + s * 0.12, cy))
        p.drawLine(QPointF(cx - s * 0.04, cy - s * 0.16), QPointF(cx + s * 0.12, cy))
        p.drawLine(QPointF(cx - s * 0.04, cy + s * 0.16), QPointF(cx + s * 0.12, cy))
        p.drawLine(QPointF(cx + s * 0.34, cy - s * 0.32), QPointF(cx + s * 0.34, cy + s * 0.32))
    elif name == "ban":  # ⊘ yasak işareti
        rad = s * 0.38
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        d = rad * 0.70
        p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
    elif name == "power_slash":  # üstü çizili güç: kapanmayı iptal et
        rad = s * 0.32
        p.drawArc(QRectF(cx - rad, cy - rad + s * 0.05, rad * 2, rad * 2), 125 * 16, 290 * 16)
        p.drawLine(QPointF(cx, cy - s * 0.40), QPointF(cx, cy - s * 0.02))
        p.drawLine(QPointF(cx - s * 0.42, cy - s * 0.42), QPointF(cx + s * 0.42, cy + s * 0.42))
    elif name == "stop":  # ■ durdur
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        h = s * 0.30
        p.drawRoundedRect(QRectF(cx - h, cy - h, 2 * h, 2 * h), s * 0.07, s * 0.07)
    elif name == "undo":  # ↺ geri al
        rad = s * 0.32
        p.drawArc(QRectF(cx - rad, cy - rad + s * 0.04, rad * 2, rad * 2), 150 * 16, -280 * 16)
        ax, ay = cx + rad * math.cos(math.radians(150)), cy + s * 0.04 - rad * math.sin(math.radians(150))
        p.drawPolyline([QPointF(ax - s * 0.02, ay - s * 0.22), QPointF(ax, ay), QPointF(ax + s * 0.21, ay - s * 0.06)])
    elif name == "plus":  # + süre ekle
        d = s * 0.30
        p.drawLine(QPointF(cx - d, cy), QPointF(cx + d, cy))
        p.drawLine(QPointF(cx, cy - d), QPointF(cx, cy + d))
    elif name == "expand":  # ⤢
        d, k = s * 0.32, s * 0.17
        p.drawLine(QPointF(cx + s * 0.06, cy - s * 0.06), QPointF(cx + d, cy - d))
        p.drawPolyline([QPointF(cx + d - k, cy - d), QPointF(cx + d, cy - d), QPointF(cx + d, cy - d + k)])
        p.drawLine(QPointF(cx - s * 0.06, cy + s * 0.06), QPointF(cx - d, cy + d))
        p.drawPolyline([QPointF(cx - d + k, cy + d), QPointF(cx - d, cy + d), QPointF(cx - d, cy + d - k)])
    p.restore()


class _XRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short),
                ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]


_x11 = None


def set_input_region(widget: QWidget, rect: QRectF):
    """X11'de pencerenin yalnızca görünen kısmı tıklama alsın; şeffaf gölge payına yapılan
    tıklamalar alttaki pencereye (ör. köşedeki panel saati / sistem tepsisi) geçsin."""
    global _x11
    if QGuiApplication.platformName() != "xcb":
        return
    try:
        if _x11 is None:
            xlib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
            xlib.XOpenDisplay.restype = ctypes.c_void_p
            xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            xlib.XFlush.argtypes = [ctypes.c_void_p]
            xext.XShapeCombineRectangles.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.POINTER(_XRect), ctypes.c_int, ctypes.c_int, ctypes.c_int]
            dpy = xlib.XOpenDisplay(None)
            _x11 = (xlib, xext, dpy) if dpy else False
        if not _x11:
            return
        xlib, xext, dpy = _x11
        dpr = widget.devicePixelRatioF()
        x0, y0 = math.floor(rect.left() * dpr), math.floor(rect.top() * dpr)
        x1, y1 = math.ceil(rect.right() * dpr), math.ceil(rect.bottom() * dpr)
        r = _XRect(x0, y0, x1 - x0, y1 - y0)
        shape_input, shape_set = 2, 0
        xext.XShapeCombineRectangles(dpy, int(widget.winId()), shape_input, 0, 0,
                                     ctypes.byref(r), 1, shape_set, 0)
        xlib.XFlush(dpy)
    except Exception:  # noqa: BLE001 — yalnızca bir incelik; olmazsa uygulama yine çalışır
        _x11 = False


def make_app_icon() -> QIcon:
    """Uygulama simgesi: ana penceredeki kubbenin yuvarlak küçüğü — dolum halkası (zamanlayıcı) ve camda krom
    güç simgesi (kapatma). 64 birimlik alanda çizilir, her boyuta ölçeklenir."""
    icon = QIcon()
    ca, cb = RING_COLORS["running"]
    c = QPointF(32, 32)
    for s in (16, 22, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(s / 64, s / 64)
        p.setPen(Qt.PenStyle.NoPen)
        for center, rad, stop, a in ((c + QPointF(0, 2), 31, 0.78, 150),       # simgenin gölgesi
                                     (c + QPointF(0, 2.5), 30.4, 0.72, 200)):  # kubbenin gölgesi
            sh = QRadialGradient(center, rad)
            sh.setColorAt(stop, QColor(0, 0, 0, a))
            sh.setColorAt(1, QColor(0, 0, 0, 0))
            p.setBrush(sh)
            p.drawEllipse(center, rad, rad)
        p.setBrush(QColor("#050505"))  # siyah dış kasa
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.8))
        p.drawEllipse(c, 29.5, 29.5)
        paint_glass_dome(p, c, 20, 6.8, 0.72, ca, cb, LED_COLORS["running"], glass_r=17)
        g = QRectF(24, 24.5, 16, 16)
        draw_icon(p, "power", g.translated(0, 0.8), QColor(0, 0, 0, 210), 2.4)
        draw_icon(p, "power", g, chrome_brush(g.top(), g.bottom()), 2.4)
        gloss = QRectF(c.x() - 11.7, c.y() - 14.55, 23.4, 12)  # camın üst parıltısı güç simgesinin üstünden geçer
        gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        gg.setColorAt(0, QColor(255, 255, 255, 70))
        gg.setColorAt(1, QColor(255, 255, 255, 4))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gg)
        p.drawEllipse(gloss)
        p.end()
        icon.addPixmap(pm)
    return icon


# Kapatmayı menüdeki "Shut Down" gibi masaüstü oturumu yapar: açık uygulamalar düzgünce kapanır.
# (oturumun açık olduğunu gösteren ad, servis, nesne yolu, arayüz, yöntem, argümanlar)
SESSION_SHUTDOWN = (
    ("org.kde.ksmserver", "org.kde.Shutdown", "/Shutdown", "org.kde.Shutdown", "logoutAndShutdown", []),
    ("org.xfce.SessionManager", "org.xfce.SessionManager", "/org/xfce/SessionManager",
     "org.xfce.SessionManager", "Shutdown", [True]),
    # GNOME/MATE: 60 sn sonra kendiliğinden onaylanan kapatma penceresi açar
    ("org.gnome.SessionManager", "org.gnome.SessionManager", "/org/gnome/SessionManager",
     "org.gnome.SessionManager", "Shutdown", []),
)


def dbus_call(bus, service: str, path: str, iface: str, method: str, args=(), timeout_ms: int = 3000):
    msg = QDBusMessage.createMethodCall(service, path, iface, method)
    if args:
        msg.setArguments(list(args))
    return bus.call(msg, QDBus.CallMode.Block, timeout_ms)


def dbus_has_owner(bus, name: str) -> bool:
    r = dbus_call(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", [name])
    return r.type() == QDBusMessage.MessageType.ReplyMessage and bool(r.arguments() and r.arguments()[0])


def power_off(dry_run: bool) -> tuple[bool, str]:
    if dry_run:
        return True, ""
    if QDBusConnection is None:
        return False, "Qt D-Bus module is missing"
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False, "no D-Bus session"
    for marker, *call in SESSION_SHUTDOWN:
        if not dbus_has_owner(bus, marker):
            continue
        r = dbus_call(bus, *call, timeout_ms=10000)
        if r.type() == QDBusMessage.MessageType.ReplyMessage or r.errorName() == "org.freedesktop.DBus.Error.NoReply":
            return True, ""  # yanıt gecikse bile oturum kapanmaya başlamıştır
        return False, r.errorMessage() or r.errorName() or "the desktop refused to shut down"
    return False, "no supported desktop session (KDE, Xfce, GNOME)"


class SleepInhibitor:
    """Geri sayım sürerken bilgisayarın uykuya geçmesini engeller: masaüstünün güç yöneticisinden kilit ister
    (KDE/Xfce: org.freedesktop.PowerManagement, GNOME vb.: org.freedesktop.ScreenSaver).
    Kilit bu sınıfa ait ayrı bir D-Bus bağlantısına bağlıdır; bağlantı kapanınca (bırakınca ya da uygulama
    çökünce) masaüstü kilidi kendiliğinden kaldırır."""

    CONN = "s-timer-sleep-lock"
    TARGETS = (
        ("org.freedesktop.PowerManagement", "/org/freedesktop/PowerManagement/Inhibit",
         "org.freedesktop.PowerManagement.Inhibit"),
        ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver"),
    )

    def __init__(self):
        self._held = False

    def acquire(self):
        if self._held or QDBusConnection is None:
            return
        bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, self.CONN)
        if bus.isConnected():
            for service, path, iface in self.TARGETS:
                r = dbus_call(bus, service, path, iface, "Inhibit", [APP_NAME, "Waiting for a scheduled shutdown"])
                if r.type() == QDBusMessage.MessageType.ReplyMessage:
                    self._held = True
                    return
        del bus
        QDBusConnection.disconnectFromBus(self.CONN)

    def release(self):
        if self._held:
            self._held = False
            QDBusConnection.disconnectFromBus(self.CONN)  # masaüstü bağlantının gittiğini görüp kilidi kaldırır

    @property
    def active(self) -> bool:
        return self._held


class Notifier(QObject):
    """Masaüstü bildirimi. Her Linux masaüstünün bildirim sunucusunun uyduğu freedesktop standardıyla
    (org.freedesktop.Notifications: KDE, GNOME, Xfce, MATE, Cinnamon, LXQt, Budgie, dunst, mako…) doğrudan
    konuşur; bu olmazsa notify-send'e düşer. Sunucu destekliyorsa bildirimde düğmeler olur; basılınca
    `actionInvoked` düğmenin anahtarını verir ("default": bildirimin kendisine tıklandı)."""
    SERVICE = "org.freedesktop.Notifications"
    PATH = "/org/freedesktop/Notifications"
    actionInvoked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._iface = None
        self._caps: list[str] | None = None
        self._id = 0  # ekrandaki bildirimimiz (0: yok)

    def _interface(self):
        if self._iface is None and QDBusConnection is not None:
            bus = QDBusConnection.sessionBus()
            if bus.isConnected():
                iface = QDBusInterface(self.SERVICE, self.PATH, self.SERVICE, bus, self)
                if iface.isValid():
                    iface.setTimeout(3000)
                    self._iface = iface
                    for name, slot in (("ActionInvoked", "_on_action(uint,QString)"),
                                       ("NotificationClosed", "_on_closed(uint,uint)")):
                        bus.connect("", self.PATH, self.SERVICE, name, self, SLOT(slot))
        return self._iface

    def supports_actions(self) -> bool:
        if self._caps is None:
            ok, caps = self._call("GetCapabilities", Q_RETURN_ARG("QStringList"))
            if not ok:
                return False  # sunucuya ulaşılamadı; sonra yeniden sorulur
            self._caps = list(caps or [])
        return "actions" in self._caps

    @Slot("uint", str)
    def _on_action(self, nid, key):
        if nid and nid == self._id:
            self.actionInvoked.emit(key)

    @Slot("uint", "uint")
    def _on_closed(self, nid, _reason):
        if nid == self._id:
            self._id = 0

    def _call(self, method: str, *args):
        """Yöntemi sunucunun kendi tanıttığı türlerle çağırır (ör. kimlik 32 bit işaretsiz olmalı;
        düz bir Python sayısı D-Bus'a işaretli gider ve sıkı sunucular çağrıyı reddeder)."""
        iface = self._interface()
        if iface is None:
            return False, None
        try:
            ret = QMetaObject.invokeMethod(iface, method, Qt.ConnectionType.DirectConnection, *args)
        except (RuntimeError, TypeError):
            return False, None
        return not iface.lastError().isValid(), ret

    def show(self, title: str, body: str, actions=()):
        """Bildirimi gösterir; önceki bildirimimiz hâlâ duruyorsa onun yerine geçer.
        actions: (anahtar, etiket) çiftleri; sunucu düğmeleri desteklemiyorsa gönderilmez."""
        flat = [x for key, label in actions for x in (key, label)] if actions and self.supports_actions() else []
        # aciliyet standartta bayttır; Qt'den bayt gönderilemediği için sayı gider. Bunu kabul etmeyen
        # sunucularda (ör. mako) ipucusuz yeniden denenir.
        for hints in ({"urgency": 2}, {}):
            ok, nid = self._call("Notify", Q_RETURN_ARG("uint"), Q_ARG(str, APP_NAME), Q_ARG("uint", self._id),
                                 Q_ARG(str, "system-shutdown"), Q_ARG(str, title), Q_ARG(str, body),
                                 Q_ARG("QStringList", flat), Q_ARG("QVariantMap", hints), Q_ARG(int, 0))
            if ok:
                self._id = int(nid or 0)
                return
        if shutil.which("notify-send"):  # Qt D-Bus yok ya da sunucuya ulaşılamadı
            subprocess.Popen(["notify-send", "-a", APP_NAME, "-u", "critical", "-i", "system-shutdown",
                              title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def close(self):
        """Ekrandaki bildirimimizi kaldırır (ör. sayım iptal edildi ya da süre uzatıldı)."""
        if self._id:
            self._call("CloseNotification", Q_ARG("uint", self._id))
            self._id = 0


# ── Animasyon yardımcısı ───────────────────────────────────────────────────
def spring(overshoot: float = 2.6) -> QEasingCurve:
    """Bırakınca hedefi biraz aşıp geri oturan (yaylanan) eğri."""
    c = QEasingCurve(QEasingCurve.Type.OutBack)
    c.setOvershoot(overshoot)
    return c


def heartbeat(u: float) -> float:
    """Kalp atışı: saniyenin başında güçlü, hemen ardından daha zayıf ikinci vuruş (0..1)."""
    return min(1.0, math.exp(-((u - 0.03) / 0.06) ** 2) + 0.6 * math.exp(-((u - 0.25) / 0.07) ** 2))


def danger_pulse(mode: str, deadline: float | None) -> tuple[float, float]:
    """Son dakika ışığı: (nabız 0..1, saniye vuruşu 0..1).
    Son 10 saniyede nabız kalp atışına döner ve her saniye değişiminde bir vuruş verir."""
    if mode != "danger":
        return 0.0, 0.0
    now = time.monotonic()
    if deadline is not None:
        rem = deadline - now
        if 0.0 < rem <= 10.0:
            u = math.ceil(rem) - rem  # son saniye değişiminden beri geçen süre
            return heartbeat(u), math.exp(-((u / 0.13) ** 2))
    return 0.5 + 0.5 * math.sin(now * math.tau * 1.1), 0.0


class Tween:
    """Bir değeri yumuşakça hedefe taşır ve widget'ı yeniden çizer.
    `region` verilirse yalnızca o bölge yeniden çizilir; `to(..., on_done=)` bitince haber verir."""

    def __init__(self, owner: QWidget, duration=180, value=0.0,
                 curve=QEasingCurve.Type.OutCubic, on_change=None, region=None, fps: int | None = None):
        self.value = float(value)
        self._owner = owner
        self._cb = on_change
        self._region = region
        self._min_dt = 1.0 / fps if fps else 0.0   # kare hızı sınırı (yalnızca yeniden çizim için)
        self._last_paint = 0.0
        self._duration, self._curve = duration, curve
        self._done = None
        self._anim = QVariantAnimation(owner)
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(curve)
        self._anim.valueChanged.connect(self._step)
        self._anim.finished.connect(self._finished)

    def _step(self, v):
        self.value = float(v)
        if self._min_dt:
            now = time.monotonic()
            if now - self._last_paint < self._min_dt:
                if self._cb:
                    self._cb()
                return
            self._last_paint = now
        self._repaint()
        if self._cb:
            self._cb()

    def _repaint(self):
        if self._region is not None:
            self._owner.update(self._region())
        else:
            self._owner.update()

    def _finished(self):
        if self._min_dt:
            self._repaint()  # sınırlı kare hızında son kare atlanmasın
        cb, self._done = self._done, None
        if cb:
            cb()

    def running(self) -> bool:
        return self._anim.state() == QAbstractAnimation.State.Running

    def to(self, target: float, duration: int | None = None, curve=None, on_done=None):
        target = float(target)
        self._done = on_done
        if self.running():
            if abs(float(self._anim.endValue()) - target) < 1e-6 and duration is None and curve is None:
                return
            self._anim.stop()
        elif abs(self.value - target) < 1e-6:
            self._done = None
            if on_done:
                QTimer.singleShot(0, on_done)
            return
        self._anim.setDuration(duration if duration is not None else self._duration)
        self._anim.setEasingCurve(curve if curve is not None else self._curve)
        self._anim.setStartValue(self.value)
        self._anim.setEndValue(target)
        self._anim.start()

    def retarget(self, target: float):
        """Animasyon sürüyorsa hedefini kaydır, sürmüyorsa doğrudan ata."""
        if self.running():
            self._anim.setEndValue(float(target))
        else:
            self.set(target)

    def set(self, v: float):
        self._done = None
        self._anim.stop()
        if abs(self.value - float(v)) > 1e-9:
            self._step(float(v))


class ModeFade:
    """Durum değişince (çalışıyor ↔ duraklatıldı ↔ son dakika…) renkler bir anda değil, kısa bir
    geçişle değişsin diye eski ve yeni durumun değerlerini karıştırır. Duraklatılmışken ışık eski
    saatlerdeki gibi yavaşça söner ve yanar."""
    BREATH_S = 2.2  # bir sönüp yanma süresi (sn)

    def __init__(self, owner: QWidget, region=None):
        self.t = Tween(owner, 360, 1.0, QEasingCurve.Type.InOutSine, region=region)
        self.prev: str | None = None
        self.mode = "idle"
        self._since = time.monotonic()
        self._from = 1.0  # durum değiştiği andaki ışık seviyesi

    def switch(self, mode: str):
        if mode != self.mode:
            self._from = self.level()
            self.prev, self.mode = self.mode, mode
            self._since = time.monotonic()
            self.t.set(0.0)
            self.t.to(1.0)

    def level(self) -> float:
        """Işık seviyesi (0..1): duraklatılmışken yavaşça söner ve yanar, başka durumlarda tam."""
        now = 1.0
        if self.mode == "paused":
            u = (time.monotonic() - self._since) / self.BREATH_S
            now = 0.35 + 0.65 * (0.5 + 0.5 * math.cos(u * math.tau))
        t = self.t.value
        return now if t >= 0.999 else self._from + (now - self._from) * t

    def color(self, fn) -> QColor:
        """fn(durum) → renk; geçiş sürerken eski ve yeni durumun rengi karışır."""
        cur = fn(self.mode)
        t = self.t.value
        return cur if self.prev is None or t >= 0.999 else mix(fn(self.prev), cur, t)

    def weight(self, mode: str) -> float:
        """Verilen durumun şu anki payı (0..1): geçişte yeni durum yavaşça gelir, eskisi yavaşça gider."""
        t = self.t.value
        return (t if self.mode == mode else 0.0) + ((1 - t) if self.prev == mode else 0.0)


def digit_tint(mode: str, bl: float = 1.0) -> tuple[QColor, float]:
    """Krom rakamların duruma göre boyası: (renk, karışım oranı). bl: son dakikadaki nabız ışığı."""
    if mode == "paused":
        return AMBER, 0.45
    if mode == "danger":
        return QColor("#FF9A93"), 0.5 * bl
    return WHITE, 0.0


def chrome_digit_stops(fade: ModeFade, bl: float):
    """Krom rakam dolgusunun renk durakları; durum değişirken eski ve yeni boya karışır."""
    return [(pos, fade.color(lambda m, c=QColor(col): mix(c, *digit_tint(m, bl)))) for pos, col in CHROME_STOPS]


# ── Butonlar ───────────────────────────────────────────────────────────────
class BaseButton(QAbstractButton):
    PRESS_K = 0.045   # basılıyken merkezine doğru küçülme oranı

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hover = Tween(self, 160)
        self.press = Tween(self, 80)
        self.enable = Tween(self, 240, 1.0)
        self.appear = Tween(self, 460, 1.0)
        # basınca hızla içe göçer; bırakınca hedefi biraz aşıp yaylanarak oturur
        self.pressed.connect(lambda: self.press.to(1.0, 80, QEasingCurve.Type.OutCubic))
        self.released.connect(lambda: self.press.to(0.0, 480, spring(2.8)))

    def prepare_appear(self):
        self.appear.set(0.0)

    def appear_in(self, delay: int = 0):
        QTimer.singleShot(delay, lambda: self.appear.to(1.0))

    def _motion(self, p: QPainter) -> float:
        """Belirme (aşağıdan süzülme) ve basma (merkeze doğru küçülme / yaylanma) dönüşümü."""
        a = self.appear.value
        if a < 0.999:
            p.translate(0, (1 - a) * 12)
        sc = 1 - self.PRESS_K * self.press.value
        if abs(sc - 1) > 1e-4:
            ctr = QRectF(self.rect()).center()
            p.translate(ctr)
            p.scale(sc, sc)
            p.translate(-ctr)
        return a

    def enterEvent(self, e):
        if self.isEnabled():
            self.hover.to(1)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover.to(0)
        super().leaveEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            on = self.isEnabled()
            self.enable.to(1.0 if on else 0.0)
            if not on:
                self.hover.to(0)
            self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)
        super().changeEvent(e)

    def _painter(self) -> QPainter:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        return p

    def _h(self) -> float:
        return self.hover.value * self.enable.value


class FlatButton(BaseButton):
    """Düz buton: koyu gri yüzey, komşusuyla arasında ince koyu çizgi. Üzerine gelince açılır, basınca
    merkezine doğru küçülür. Seçilince kırmızıya çalar ve altında kırmızı çizgi belirir; set_lit ile
    yakılan buton (ör. Start) tamamen kırmızıyla dolar."""

    def __init__(self, text: str = "", icon: str | None = None, checkable: bool = False,
                 fade_disabled: bool = True, text_color: QColor | None = None, font_px: int = 12, parent=None):
        super().__init__(parent)
        self._text, self._icon = text, icon
        self._fg = text_color
        self._fade_disabled = fade_disabled  # False: tıklanamazken bile soluklaşmaz (ör. Cancel)
        self._join = (False, False, False, False)  # sol, üst, sağ, alt kenar komşusuna yapışık mı
        self._outer = None  # (köşeler, yarıçap): pencere kenarına oturan butonun dış köşeleri
        self._font = make_font(font_px, QFont.Weight.Bold)
        self.setCheckable(checkable)
        self.chk = Tween(self, 340)
        self.toggled.connect(lambda on: self.chk.to(1.0 if on else 0.0))

    def set_content(self, text: str, icon: str | None):
        self._text, self._icon = text, icon
        self.update()

    def set_lit(self, on: bool):
        """İşaretlenebilir olmayan butonu kırmızıyla doldurur."""
        self.chk.to(1.0 if on else 0.0)

    def set_join(self, left=False, top=False, right=False, bottom=False):
        """Bitişik buton grubundaki yeri: yapışık kenarlarda yuvarlak köşe olmaz, komşusuyla arasında
        yalnızca ince koyu bir çizgi kalır."""
        self._join = (left, top, right, bottom)
        self.update()

    def set_outer_corners(self, corners, radius: float):
        """Pencerenin kenarına oturan buton (ör. mini pencere): verilen köşeler (sol-üst, sağ-üst,
        sağ-alt, sol-alt) pencereyle aynı yarıçapta yuvarlanır, diğerleri düz kalır."""
        self._outer = (corners, radius)
        self.update()

    def _corners(self):
        if self._outer:
            return self._outer[0]
        jl, jt, jr, jb = self._join
        return (not (jl or jt), not (jr or jt), not (jr or jb), not (jl or jb))

    def paintEvent(self, _):
        p = self._painter()
        h, c, en = self._h(), self.chk.value, self.enable.value
        prp = clamp(self.press.value, 0.0, 1.0)
        a = self._motion(p)
        p.setOpacity((0.45 + 0.55 * (en if self._fade_disabled else 1.0)) * a)
        cs = self._corners()
        rad = self._outer[1] if self._outer else 4
        r = QRectF(self.rect())
        p.fillPath(rounded(r, rad, cs), FLAT_SEAM)
        body = r.adjusted(0.5, 0.5, -0.5, -0.5)
        p.setClipPath(rounded(body, rad - 0.5, cs))
        p.fillRect(body, FLAT_SURFACE.lighter(int(100 + 50 * h)))
        if c > 0.001:
            if self.isCheckable():  # seçili: hafif kırmızı ton, altta kırmızı çizgi
                p.fillRect(body, alpha(RED, 28 * c))
                p.fillRect(QRectF(body.left(), body.bottom() - 3, body.width(), 3), alpha(RED, 255 * c))
            else:  # yanık: kırmızıyla dolar, basınca biraz kararır
                p.fillRect(body, alpha(RED, (235 - 30 * prp) * c))
        fg = self._fg or mix(QColor("#B8B8BE"), WHITE, c)

        fm = QFontMetricsF(self._font)
        tw = fm.horizontalAdvance(self._text) if self._text else 0
        icon_s = 12 if self._icon else 0
        gap = 7 if (self._icon and self._text) else 0
        x0 = body.center().x() - (icon_s + gap + tw) / 2
        cy = body.center().y()
        if self._icon:
            draw_icon(p, self._icon, QRectF(x0, cy - icon_s / 2, icon_s, icon_s), QBrush(fg), 2.0)
        if self._text:
            p.setFont(self._font)
            p.setPen(fg)
            p.drawText(QPointF(x0 + icon_s + gap, cy + fm.capHeight() / 2), self._text)


class NubButton(BaseButton):
    """Kapatma tuşu: ortadaki cam kubbenin minyatürü — kalın siyah çerçeve, alttan kırmızı ışık
    alan koyu cam ve üstte cam parıltısı. İkon yok."""
    PRESS_K = 0.08

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self.setToolTip("Quit (cancels the countdown)")

    def paintEvent(self, _):
        p = self._painter()
        h, pr = self._h(), clamp(self.press.value, 0.0, 1.0)
        c = QPointF(18, 18)
        R = 14.0                  # siyah çerçevenin dış yarıçapı
        a = self.appear.value
        p.setOpacity(a)
        p.setPen(Qt.PenStyle.NoPen)
        sh = QRadialGradient(c + QPointF(0, 0.6 * (1 - pr)), R + 2.5)
        sh.setColorAt(0.7, QColor(0, 0, 0, 170))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.setBrush(sh)
        p.drawEllipse(c + QPointF(0, 0.6 * (1 - pr)), R + 2.5 - 1.5 * pr, R + 2.5 - 1.5 * pr)

        p.save()
        sc = (1 - self.PRESS_K * self.press.value) * (0.6 + 0.4 * a)  # belirirken büyüyerek gelir
        p.translate(c)
        p.scale(sc, sc)
        p.translate(-c)
        # kalın siyah çerçeve, üstten ışık alır
        rg = QLinearGradient(c.x(), c.y() - R, c.x(), c.y() + R)
        rg.setColorAt(0, QColor("#6E6E72"))
        rg.setColorAt(0.18, QColor("#2A2A2C"))
        rg.setColorAt(0.5, QColor("#0A0A0A"))
        rg.setColorAt(0.85, QColor("#1D1D1F"))
        rg.setColorAt(1, QColor("#4C4C50"))
        p.setPen(QPen(QColor(0, 0, 0), 0.8))
        p.setBrush(rg)
        p.drawEllipse(c, R, R)
        Ri = R - 3.1
        bevel = QLinearGradient(c.x(), c.y() - Ri, c.x(), c.y() + Ri)
        bevel.setColorAt(0, QColor("#000000"))
        bevel.setColorAt(1, QColor("#606064"))
        p.setPen(QPen(QBrush(bevel), 0.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, Ri + 0.45, Ri + 0.45)

        # koyu cam; ortası alttan yükselen kırmızı ışıkla yanar
        sphere = QPainterPath()
        sphere.addEllipse(c, Ri, Ri)
        sg = QRadialGradient(QPointF(c.x(), c.y() - Ri * 0.35), Ri * 1.35)
        sg.setColorAt(0, QColor("#303034").darker(int(100 + 40 * pr)))
        sg.setColorAt(0.55, QColor("#0B0B0D"))
        sg.setColorAt(1, QColor("#000000"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sg)
        p.drawPath(sphere)
        p.setClipPath(sphere)
        bounce = QRadialGradient(QPointF(c.x(), c.y() + Ri * 0.72), Ri * 1.08)
        bounce.setColorAt(0, QColor(255, 70, 40, int(min(255, 225 + 30 * h))))
        bounce.setColorAt(0.5, QColor(200, 12, 6, int(170 + 40 * h)))
        bounce.setColorAt(1, QColor(120, 0, 0, 0))
        p.fillRect(QRectF(c.x() - Ri, c.y() - Ri, 2 * Ri, 2 * Ri), bounce)
        gloss = QRectF(c.x() - Ri * 0.78, c.y() - Ri * 0.97, Ri * 1.56, Ri * 0.80)
        gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        gg.setColorAt(0, QColor(255, 255, 255, int(clamp(130 + 30 * h - 60 * pr, 0, 255))))
        gg.setColorAt(1, QColor(255, 255, 255, 5))
        p.setBrush(gg)
        p.drawEllipse(gloss)
        p.restore()


# ── Cam kubbe: içinde geri sayım, çevresinde ilerleme halkası ───────────────────
class HeroDome(QWidget):
    R = 98          # kubbe yarıçapı
    DIGIT_STYLE = "krom"  # "krom" (metal), "led" (kırmızı 7 parçalı), "kalin" (kalın beyaz)
    CHANNEL_W = 16  # dolum kanalının genişliği

    def __init__(self, radius: float, parent=None):
        super().__init__(parent)
        self.setFixedHeight(270)
        self.radius = radius
        self.prog = Tween(self, 650, 0.0)
        self.mode = "idle"
        self.time_text = ""
        self.sub = ""
        self._wall = None
        self._layers: dict = {}      # durağan katmanlar (bir kez çizilir)
        self._digits_cache = None    # LED rakam şekilleri (metin değişince yeniden)
        self._layouts: dict = {}     # krom/kalın rakamların harf yerleşimi
        self._glyphs: dict = {}      # tek tek rakam çizimleri
        self._digits_box: QRectF | None = None
        self._prev_text: str | None = None
        self._target = 0.0
        self._intro = False
        self.deadline: float | None = None
        self.reveal = Tween(self, 700, 1.0)                                   # açılışta rakamların belirmesi
        self.roll = Tween(self, 280, 1.0, region=self._digits_region, fps=30)  # mekanik sayaç yuvarlanması
        self.crt = Tween(self, 1000, 0.0, QEasingCurve.Type.Linear, region=self._dome_rect)  # tüplü TV
        self.fade = ModeFade(self, region=self._dome_rect)  # durum değişince renkler yumuşakça geçer
        self.close_btn = NubButton(self)

    def resizeEvent(self, e):
        self.close_btn.move(self.width() - self.close_btn.width() - 6, 6)
        super().resizeEvent(e)

    def set_state(self, prog: float, time_text: str, sub: str, mode: str, animate: bool,
                  deadline: float | None = None):
        self._target = prog
        self.deadline = deadline
        changed = (time_text, sub, mode) != (self.time_text, self.sub, self.mode)
        if changed:
            if (time_text != self.time_text and self.time_text and not self._intro
                    and self.crt.value < 0.01 and self.DIGIT_STYLE != "led"):
                self._prev_text = self.time_text
                self.roll.set(0.0)
                self.roll.to(1.0, on_done=self._roll_done)
            self.time_text, self.sub, self.mode = time_text, sub, mode
            self.fade.switch(mode)
        if not self._intro:
            if animate:
                self.prog.to(prog)
            elif self.prog.running():
                self.prog.retarget(prog)
            elif changed or abs(prog - self.prog.value) * self._ring_len() >= 0.4:
                self.prog.set(prog)  # halka ucu en az ~yarım piksel ilerlemedikçe yeniden çizme
        if changed:
            self.update()

    def _roll_done(self):
        self._prev_text = None

    # açılış: halka bir tur dolup seçili süreye oturur, rakamlar belirir
    def prepare_intro(self):
        self._intro = True
        self.prog.set(0.0)
        self.reveal.set(0.0)
        self.close_btn.prepare_appear()

    def start_intro(self):
        self.prog.to(1.0, 900, QEasingCurve.Type.InOutCubic, on_done=self._intro_settle)
        QTimer.singleShot(380, lambda: self.reveal.to(1.0, 760, QEasingCurve.Type.OutCubic))
        self.close_btn.appear_in(1050)

    def _intro_settle(self):
        self.prog.to(self._target, 700, spring(1.2), on_done=self._intro_end)

    def _intro_end(self):
        self._intro = False

    # tüplü televizyon gibi kapanma / açılma
    def crt_off(self, ms: int = 1000):
        self.crt.to(1.0, ms, QEasingCurve.Type.Linear)

    def crt_on(self, ms: int = 850):
        self.crt.to(0.0, ms, QEasingCurve.Type.Linear)

    def _ring_len(self) -> float:
        return math.tau * (self.R + self.CHANNEL_W / 2)

    def _dome_rect(self) -> QRect:
        e = self.R + self.CHANNEL_W + 18
        c = self.rect().center()
        return QRect(c.x() - e, c.y() - e, 2 * e, 2 * e)

    def _digits_region(self) -> QRect:
        if self._digits_box is None:
            return self._dome_rect()
        b = self._digits_box
        return b.adjusted(-b.width() * 0.08 - 6, -16, b.width() * 0.08 + 6, 16).toAlignedRect()

    def update_dome(self):
        """Yalnızca kubbe + halka bölgesini yeniden çiz (yanıp sönme için)."""
        self.update(self._dome_rect())

    def _wallpaper(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr)
        if self._wall and self._wall[0] == key:
            return self._wall[1]
        w, h = self.width(), self.height()
        pm = QPixmap(int(math.ceil(w * dpr)), int(math.ceil(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor("#000000"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(w / 2, h / 2)
        g = QRadialGradient(c, max(w, h) * 0.70)
        g.setColorAt(0.0, QColor("#A10C06"))
        g.setColorAt(0.30, QColor("#690200"))
        g.setColorAt(0.64, QColor("#240000"))
        g.setColorAt(1.0, QColor("#040000"))
        p.fillRect(QRectF(0, 0, w, h), g)
        # silik karbon fiber örgüsü: kırmızının içinden zor seçilir
        tile, cell = self._carbon_tile(dpr)
        T = 2 * cell
        off = QPointF((cell / 2 - c.x()) % T, (cell / 2 - c.y()) % T)  # bir hücrenin ortası tam merkezde
        p.setOpacity(0.55)
        p.drawTiledPixmap(QRectF(0, 0, w, h), tile, off)
        p.setOpacity(1.0)
        # oval vinyet: köşeler belirgin kararır, kontur yuvarlak kalır (kare çerçeve gibi durmasın)
        p.save()
        p.translate(c)
        p.scale(w / 2, h / 2)
        vg = QRadialGradient(QPointF(0, 0), 1.42)
        vg.setColorAt(0.0, QColor(0, 0, 0, 0))
        vg.setColorAt(0.52, QColor(0, 0, 0, 0))
        vg.setColorAt(0.78, QColor(0, 0, 0, 120))
        vg.setColorAt(1.0, QColor(0, 0, 0, 250))
        p.fillRect(QRectF(-1, -1, 2, 2), vg)
        p.restore()
        e = 20  # dört kenarda ince geçiş
        for a, b, area in ((QPointF(0, 0), QPointF(0, e), QRectF(0, 0, w, e)),
                           (QPointF(0, h), QPointF(0, h - e), QRectF(0, h - e, w, e)),
                           (QPointF(0, 0), QPointF(e, 0), QRectF(0, 0, e, h)),
                           (QPointF(w, 0), QPointF(w - e, 0), QRectF(w - e, 0, e, h))):
            eg = QLinearGradient(a, b)
            eg.setColorAt(0, QColor(0, 0, 0, 170))
            eg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(area, eg)
        p.end()
        self._wall = (key, pm)
        return pm

    @staticmethod
    def _carbon_tile(dpr: float) -> tuple[QPixmap, float]:
        """2x2 örgü: yatay ve dikey lif demetleri dama gibi dizilir; her demetin ortası ışık alır.
        Hücreler tam cihaz pikseline oturur (kesirli ölçekte düzensiz görünmesin)."""
        cell = max(4, int(round(5 * dpr)))
        T = cell * 2
        pm = QPixmap(T, T)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(QRectF(0, 0, T, T), QColor(0, 0, 0, 120))  # demetler arası boşluk
        inset = max(0.5, cell * 0.07)
        p.setPen(Qt.PenStyle.NoPen)
        for ix, iy, horiz in ((0, 0, True), (1, 0, False), (0, 1, False), (1, 1, True)):
            r = QRectF(ix * cell, iy * cell, cell, cell).adjusted(inset, inset, -inset, -inset)
            g = QLinearGradient(r.topLeft(), r.bottomLeft() if horiz else r.topRight())
            g.setColorAt(0.0, QColor(0, 0, 0, 110))
            g.setColorAt(0.5, QColor(255, 255, 255, 20))
            g.setColorAt(1.0, QColor(0, 0, 0, 110))
            p.setBrush(g)
            p.drawRoundedRect(r, cell * 0.15, cell * 0.15)
        p.end()
        pm.setDevicePixelRatio(dpr)
        return pm, cell / dpr

    def _layout(self, text: str, center: QPointF, max_w: float):
        """Rakamları tek tek yerleştirir: (yazı tipi, [(x, harf, genişlik)], taban çizgisi, kutu)."""
        key = (self.DIGIT_STYLE, text, round(center.x(), 2), round(center.y(), 2), round(max_w, 2))
        hit = self._layouts.get(key)
        if hit is not None:
            return hit
        weight = QFont.Weight.DemiBold if self.DIGIT_STYLE == "kalin" else QFont.Weight.Bold
        f = fitted_font(text, max_w, 45, weight)
        fm = QFontMetricsF(f)
        advs = [fm.horizontalAdvance(ch) for ch in text]
        total = sum(advs)
        x = center.x() - total / 2
        base = center.y() + fm.capHeight() / 2
        items = []
        for ch, adv in zip(text, advs):
            items.append((x, ch, adv))
            x += adv
        lay = (f, items, base, QRectF(center.x() - total / 2, base - fm.capHeight(), total, fm.capHeight()))
        if len(self._layouts) > 12:
            self._layouts.clear()
        self._layouts[key] = lay
        return lay

    def _glyph(self, font: QFont, ch: str) -> QPainterPath:
        key = (font.key(), font.pixelSize(), ch)
        path = self._glyphs.get(key)
        if path is None:
            path = QPainterPath()
            path.addText(QPointF(0, 0), font, ch)
            if len(self._glyphs) > 200:
                self._glyphs.clear()
            self._glyphs[key] = path
        return path

    def _draw_glyph(self, p: QPainter, font: QFont, ch: str, x: float, base: float, band: QRectF,
                    dy: float, fill):
        path = self._glyph(font, ch).translated(x, base + dy)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 230))  # gölge
        p.drawPath(path.translated(0, 1.8))
        if self.DIGIT_STYLE == "kalin":
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(alpha(fill, 40), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
        else:  # krom: parlaklık bandı harfle birlikte kayar
            g = QLinearGradient(0, band.top() + dy, 0, band.bottom() + dy)
            for pos, col in fill:
                g.setColorAt(pos, col)
            p.setPen(QPen(QColor(0, 0, 0, 200), 1))
            p.setBrush(g)
        p.drawPath(path)

    def _paint_digits(self, p: QPainter, center: QPointF, max_w: float, bl: float, sc: float = 1.0) -> float:
        """Geri sayımı seçili stilde çizer; rakamların alt kenarını döndürür. Saniye değişince
        değişen rakam, eski mekanik sayaçlar gibi yukarıdan inerek yerine gelir."""
        text = self.time_text
        if self.DIGIT_STYLE == "led":
            key = ("led", text, center.x(), center.y(), round(max_w, 2))
            if self._digits_cache is None or self._digits_cache[0] != key:
                H = min(42.0, max_w / max(1.0, seven_segment_width(text, 1.0)))
                self._digits_cache = (key, (H, *seven_segment_paths(text, center, H)))
            H, lit, off = self._digits_cache[1]
            p.save()
            if abs(sc - 1) > 1e-4:
                p.translate(center)
                p.scale(sc, sc)
                p.translate(-center)
            color = self.fade.color(LED_COLORS.get)
            lv = 1 - (1 - bl) * self.fade.weight("danger")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha(color, 26))  # sönük parçalar hafifçe görünür
            p.drawPath(off)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for wpx, a in ((H * 0.22, 34), (H * 0.11, 70)):  # ışıma
                p.setPen(QPen(alpha(color, a * lv), wpx, Qt.PenStyle.SolidLine,
                              Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPath(lit)
            core = QLinearGradient(0, center.y() - H / 2, 0, center.y() + H / 2)
            core.setColorAt(0, mix(color, WHITE, 0.55 * lv))
            core.setColorAt(0.5, mix(color.darker(160), color, lv))
            core.setColorAt(1, mix(color, WHITE, 0.30 * lv))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(core)
            p.drawPath(lit)
            p.restore()
            self._digits_box = QRectF(center.x() - max_w / 2, center.y() - H / 2, max_w, H)
            return center.y() + H / 2

        f, items, base, band = self._layout(text, center, max_w)
        self._digits_box = band
        if self.DIGIT_STYLE == "kalin":
            fill = self.fade.color(lambda m: mix(WHITE, QColor("#FF9A93"), bl * 0.7) if m == "danger"
                                   else mix(WHITE, AMBER, 0.55) if m == "paused" else WHITE)
        else:
            fill = chrome_digit_stops(self.fade, bl)

        p.save()
        if abs(sc - 1) > 1e-4:  # açılışta büyüyerek belirme ve son saniyelerde vuruş
            ctr = band.center()
            p.translate(ctr)
            p.scale(sc, sc)
            p.translate(-ctr)
        op = p.opacity()
        roll = self.roll.value
        prev = self._layout(self._prev_text, center, max_w) if (self._prev_text and roll < 1.0) else None
        if prev is not None and len(prev[1]) == len(items) and prev[0].pixelSize() == f.pixelSize():
            H = band.height() + 10
            for (x, ch, adv), (_, pch, _) in zip(items, prev[1]):
                if ch == pch:
                    self._draw_glyph(p, f, ch, x, base, band, 0.0, fill)
                    continue
                p.save()  # rakam penceresi: yalnızca bu hanenin içinde kayar
                p.setClipRect(QRectF(x - 3, band.top() - 5, adv + 6, band.height() + 11))
                p.setOpacity(op * (1 - roll))
                self._draw_glyph(p, f, pch, x, base, band, roll * H, fill)          # eski aşağı kayıp çıkar
                p.setOpacity(op * min(1.0, roll * 1.4))
                self._draw_glyph(p, f, ch, x, base, band, -(1 - roll) * H, fill)    # yeni yukarıdan iner
                p.restore()
        else:
            if prev is not None:  # hane sayısı değişti (ör. 1:00:00 → 59:59): yumuşak geçiş
                pf, pitems, pbase, pband = prev
                p.setOpacity(op * (1 - roll))
                for x, ch, _ in pitems:
                    self._draw_glyph(p, pf, ch, x, pbase, pband, 0.0, fill)
                p.setOpacity(op * roll)
            for x, ch, _ in items:
                self._draw_glyph(p, f, ch, x, base, band, 0.0, fill)
        p.restore()
        return band.bottom()

    def _paint_crt(self, p: QPainter, c: QPointF, Ri: float, t: float):
        """Tüplü televizyon kapanışı: görüntü yatay bir çizgiye sıkışır, çizgi noktaya
        küçülür, nokta söner. Ters oynatılınca (t: 1→0) aynı şekilde açılır."""
        if t <= 0.001:
            return
        squash = clamp(t / 0.42, 0.0, 1.0)
        line = clamp((t - 0.42) / 0.33, 0.0, 1.0)
        dot = clamp((t - 0.75) / 0.25, 0.0, 1.0)
        sphere = QPainterPath()
        sphere.addEllipse(c, Ri, Ri)
        p.save()
        p.setClipPath(sphere)
        p.setPen(Qt.PenStyle.NoPen)
        bh = max(2.2, 2 * Ri * (1 - squash ** 3))
        bw = 2 * Ri * (1 - 0.985 * line ** 3) if line > 0 else 2 * Ri
        band = QRectF(c.x() - bw / 2, c.y() - bh / 2, bw, bh)
        outside = QPainterPath(sphere)
        if dot < 1.0 and line < 1.0:
            bp = QPainterPath()
            bp.addRect(band)
            outside = sphere.subtracted(bp)
        p.fillPath(outside, QColor(0, 0, 0, int(255 * clamp(squash * 3.0, 0.0, 1.0))))  # ekranın geri kalanı söner
        if line < 1.0:  # parlayan bant / çizgi: parlama asıl bant inceldikçe artar
            wa = 20 + 235 * squash ** 2.2
            if bh < 14:
                for grow, ga in ((7, 0.12), (3.5, 0.28)):
                    p.setBrush(QColor(255, 235, 230, int(wa * ga)))
                    p.drawRoundedRect(band.adjusted(-grow, -grow, grow, grow), grow + 1, grow + 1)
            g = QLinearGradient(band.topLeft(), band.bottomLeft())
            g.setColorAt(0, QColor(255, 240, 236, int(wa * 0.55)))
            g.setColorAt(0.5, QColor(255, 255, 255, int(wa)))
            g.setColorAt(1, QColor(255, 240, 236, int(wa * 0.55)))
            p.setBrush(g)
            p.drawRect(band)
        elif dot < 1.0:  # son nokta
            r = 0.6 + 3.2 * (1 - dot)
            halo = QRadialGradient(c, r * 5)
            halo.setColorAt(0, QColor(255, 245, 240, int(200 * (1 - dot))))
            halo.setColorAt(1, QColor(255, 120, 100, 0))
            p.setBrush(halo)
            p.drawEllipse(c, r * 5, r * 5)
            p.setBrush(QColor(255, 255, 255, int(255 * (1 - dot))))
            p.drawEllipse(c, r, r)
        p.restore()

    def _geom(self, c: QPointF):
        Wc = self.CHANNEL_W
        r = self.R + Wc / 2 - 1          # iç kenar kubbenin altına 1 px girer: arada boşluk kalmaz
        outer, inner = r + Wc / 2, r - Wc / 2
        channel = QPainterPath()
        channel.addEllipse(c, outer, outer)
        channel.addEllipse(c, inner, inner)  # çift-tek dolgu: halka biçimi
        return r, outer, inner, channel

    def _cached(self, name: str, variant, draw) -> QPixmap:
        """Durağan bir katmanı bir kez çizer ve saklar; boyut/ölçek değişince yeniden çizer."""
        dpr = self.devicePixelRatioF()
        size_key = (self.width(), self.height(), dpr)
        hit = self._layers.get((name, variant))
        if hit and hit[0] == size_key:
            return hit[1]
        pm = QPixmap(int(math.ceil(self.width() * dpr)), int(math.ceil(self.height() * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(q, QPointF(self.width() / 2, self.height() / 2))
        q.end()
        self._layers[(name, variant)] = (size_key, pm)
        return pm

    def _draw_back(self, p: QPainter, c: QPointF):
        """Katman 1: karbon zemin ve kubbenin altına düşen gölge."""
        full = QRectF(self.rect())
        p.save()
        p.setClipPath(rounded(full.adjusted(0, 0, 0, self.radius + 1), self.radius))  # pencerenin üst köşeleri
        p.drawPixmap(0, 0, self._wallpaper())
        p.restore()
        sr = self.R + self.CHANNEL_W + 14
        sh = QRadialGradient(c + QPointF(0, 9), sr)
        sh.setColorAt(0.80, QColor(0, 0, 0, 200))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sh)
        p.drawEllipse(c + QPointF(0, 9), sr, sr)

    def _draw_over(self, p: QPainter, c: QPointF, color: QColor):
        """Katman 2 (dolumun üstü): kanalın iç gölgeleri ve dudağı, siyah çerçeve, cam ve alttan yansıyan ışık."""
        r, outer, inner, channel = self._geom(c)
        p.save()
        p.setClipPath(channel)
        p.setBrush(Qt.BrushStyle.NoBrush)
        og = QLinearGradient(c.x(), c.y() - outer, c.x(), c.y() + outer)
        og.setColorAt(0, QColor(0, 0, 0, 220))
        og.setColorAt(0.5, QColor(0, 0, 0, 110))
        og.setColorAt(1, QColor(0, 0, 0, 30))
        p.setPen(QPen(QBrush(og), 7))
        p.drawEllipse(c, outer, outer)
        ig = QLinearGradient(c.x(), c.y() - inner, c.x(), c.y() + inner)
        ig.setColorAt(0, QColor(0, 0, 0, 40))
        ig.setColorAt(0.5, QColor(0, 0, 0, 100))
        ig.setColorAt(1, QColor(0, 0, 0, 210))
        p.setPen(QPen(QBrush(ig), 6))
        p.drawEllipse(c, inner, inner)
        p.restore()
        lip = QLinearGradient(c.x(), c.y() - outer, c.x(), c.y() + outer)
        lip.setColorAt(0, QColor(255, 255, 255, 0))
        lip.setColorAt(0.55, QColor(255, 255, 255, 10))
        lip.setColorAt(1, QColor(255, 255, 255, 60))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(lip), 1.2))
        p.drawEllipse(c, outer + 0.6, outer + 0.6)

        R = self.R
        ring = QLinearGradient(c.x(), c.y() - R, c.x(), c.y() + R)
        ring.setColorAt(0, QColor("#6E6E72"))
        ring.setColorAt(0.18, QColor("#2A2A2C"))
        ring.setColorAt(0.5, QColor("#0A0A0A"))
        ring.setColorAt(0.85, QColor("#1D1D1F"))
        ring.setColorAt(1, QColor("#4C4C50"))
        p.setPen(QPen(QColor(0, 0, 0), 1.5))
        p.setBrush(ring)
        p.drawEllipse(c, R, R)
        Ri = R - 14
        bevel = QLinearGradient(c.x(), c.y() - Ri, c.x(), c.y() + Ri)
        bevel.setColorAt(0, QColor("#000000"))
        bevel.setColorAt(1, QColor("#606064"))
        p.setPen(QPen(QBrush(bevel), 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, Ri + 1.6, Ri + 1.6)
        sphere = QPainterPath()
        sphere.addEllipse(c, Ri, Ri)
        sg = QRadialGradient(QPointF(c.x(), c.y() - Ri * 0.35), Ri * 1.35)
        sg.setColorAt(0, QColor("#303034"))
        sg.setColorAt(0.55, QColor("#0B0B0D"))
        sg.setColorAt(1, QColor("#000000"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sg)
        p.drawPath(sphere)
        p.save()
        p.setClipPath(sphere)
        bounce = QRadialGradient(QPointF(c.x(), c.y() + Ri * 0.98), Ri * 0.95)
        bounce.setColorAt(0, alpha(color, 120))
        bounce.setColorAt(1, alpha(color, 0))
        p.fillRect(QRectF(c.x() - Ri, c.y() - Ri, 2 * Ri, 2 * Ri), bounce)
        p.restore()

    def _draw_over_layer(self, p: QPainter, color: QColor):
        p.drawPixmap(0, 0, self._cached("over", color.name(), lambda q, cc: self._draw_over(q, cc, color)))

    def _draw_gloss(self, p: QPainter, c: QPointF):
        """Katman 3 (rakamların üstü): camın üst parıltısı."""
        Ri = self.R - 14
        gloss = QRectF(c.x() - Ri * 0.78, c.y() - Ri * 0.97, Ri * 1.56, Ri * 0.80)
        gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        gg.setColorAt(0, QColor(255, 255, 255, 95))
        gg.setColorAt(1, QColor(255, 255, 255, 4))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gg)
        p.drawEllipse(gloss)

    def _paint_ring(self, p: QPainter, c: QPointF, pulse: float = 0.0):
        """Her karede değişen kısım: kanal tabanı ve içinden akan dolum ışığı."""
        Wc = self.CHANNEL_W
        r, outer, inner, channel = self._geom(c)
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        ca = self.fade.color(lambda m: RING_COLORS[m][0])
        cb = self.fade.color(lambda m: RING_COLORS[m][1])
        lvl = 0.5 + 0.5 * self.fade.level()  # duraklatılmışken dolum ışığı söner ve yanar
        prog = clamp(self.prog.value, 0.0, 1.0)
        span = int(-prog * 360 * 16)
        cap = Qt.PenCapStyle.RoundCap

        if prog > 0.001:  # kanal dışına hafifçe sızan ışık
            p.setBrush(Qt.BrushStyle.NoBrush)
            for extra, k in ((16, 0.10), (8, 0.16)):
                p.setPen(QPen(ring_brush(c, prog, ca, cb, k * (1 + 0.9 * pulse) * lvl), Wc + extra,
                              Qt.PenStyle.SolidLine, cap))
                p.drawArc(rect, 90 * 16, span)
        floor = QRadialGradient(c, outer)
        floor.setColorAt(inner / outer, QColor("#000000"))
        floor.setColorAt(1.0, QColor("#141416"))
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(channel, floor)
        if prog <= 0.001:
            return
        p.save()
        p.setClipPath(channel)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring_brush(c, prog, ca, cb, 0.45 * (1 + 0.6 * pulse) * lvl), Wc + 6, Qt.PenStyle.SolidLine, cap))
        p.drawArc(rect, 90 * 16, span)
        p.setPen(QPen(ring_brush(c, prog, ca, cb, lvl), Wc - 4, Qt.PenStyle.SolidLine, cap))
        p.drawArc(rect, 90 * 16, span)
        hr = r - Wc * 0.12  # dolumun üstünde ince parlaklık
        p.setPen(QPen(QColor(255, 255, 255, 60), 2, Qt.PenStyle.SolidLine, cap))
        p.drawArc(QRectF(c.x() - hr, c.y() - hr, 2 * hr, 2 * hr), 90 * 16, span)
        ang = math.radians(90 - prog * 360)  # yayın ucundaki parlak nokta
        pt = QPointF(c.x() + r * math.cos(ang), c.y() - r * math.sin(ang))
        halo = QRadialGradient(pt, Wc * 0.9)
        halo.setColorAt(0, QColor(255, 255, 255, 150))
        halo.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(pt, Wc * 0.9, Wc * 0.9)
        p.setBrush(WHITE)
        p.drawEllipse(pt, 2.6, 2.6)
        p.restore()

    def _inside_dome(self, r: QRect) -> bool:
        """Yeniden çizilen bölge tamamen kubbenin içindeyse (ör. yuvarlanan rakamlar) halkaya dokunmaz."""
        c = self.rect().center()
        lim = (self.R - 2) ** 2
        return all((pt.x() - c.x()) ** 2 + (pt.y() - c.y()) ** 2 < lim
                   for pt in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        color = self.fade.color(LED_COLORS.get)
        pulse, tick = danger_pulse(self.mode, self.deadline)
        pulse *= self.fade.weight("danger")  # son dakikaya girerken nabız yavaşça başlar
        p.drawPixmap(0, 0, self._cached("back", None, self._draw_back))
        if not self._inside_dome(e.rect()):
            self._paint_ring(p, c, pulse)
        self._draw_over_layer(p, LED_COLORS[self.mode])
        t, prev = self.fade.t.value, self.fade.prev
        if prev is not None and t < 0.999 and LED_COLORS[prev] != LED_COLORS[self.mode]:
            p.save()  # camın altındaki ışık eski renkten yeni renge geçer (yalnızca camın içi farklıdır)
            glass = QPainterPath()
            glass.addEllipse(c, self.R - 14, self.R - 14)
            p.setClipPath(glass)
            p.setOpacity(1 - t)
            self._draw_over_layer(p, LED_COLORS[prev])
            p.restore()
        Ri = self.R - 14
        if pulse > 0.01:  # son dakika: cam alttan nabızla kızarır
            sphere = QPainterPath()
            sphere.addEllipse(c, Ri, Ri)
            glow = QRadialGradient(QPointF(c.x(), c.y() + Ri * 0.8), Ri * 1.1)
            glow.setColorAt(0, alpha(color, 110 * pulse))
            glow.setColorAt(1, alpha(color, 0))
            p.save()
            p.setClipPath(sphere)
            p.fillRect(QRectF(c.x() - Ri, c.y() - Ri, 2 * Ri, 2 * Ri), glow)
            p.restore()
        crt = self.crt.value
        rv = self.reveal.value
        if rv > 0.001 and crt < 0.76:
            p.save()
            if crt > 0.001:  # tüplü TV: görüntü dikeyde sıkışır
                sy = max(0.02, 1 - clamp(crt / 0.42, 0.0, 1.0) ** 3)
                p.translate(c)
                p.scale(1, sy)
                p.translate(-c)
            p.setOpacity(rv * self.fade.level())  # duraklatılmışken rakamlar söner ve yanar
            bl = 0.35 + 0.65 * pulse if self.mode == "danger" else 1.0
            sc = (0.9 + 0.1 * rv) * (1 + 0.11 * tick)
            digits_bottom = self._paint_digits(p, QPointF(c.x(), c.y() - 7), Ri * 1.58, bl, sc)
            p.setOpacity(clamp((rv - 0.3) / 0.7, 0.0, 1.0))
            sf = make_font(12, QFont.Weight.DemiBold)
            sfm = QFontMetricsF(sf)
            p.setFont(sf)
            sub = sfm.elidedText(self.sub, Qt.TextElideMode.ElideRight, Ri * 1.5)
            draw_text_shadow(p, QPointF(c.x() - sfm.horizontalAdvance(sub) / 2, digits_bottom + 8 + sfm.capHeight()),
                             sub, QColor("#D4D4D8"), QColor(0, 0, 0, 230), 1.0)
            p.restore()
        self._paint_crt(p, c, Ri, crt)
        p.drawPixmap(0, 0, self._cached("gloss", None, self._draw_gloss))


# ── Kaydırak ("kilidi açmak için kaydır" şeridi) ───────────────────────────
class SlideTrack(QWidget):
    valueChanged = Signal(int)
    KNOB_W = 70

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(53)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._value = 60
        self._dragging = False
        self._grab = 0.0
        self.pos_t = Tween(self, 340, 60.0)
        self.drag = Tween(self, 140)
        self.hover = Tween(self, 160)
        self.enable = Tween(self, 240, 1.0)
        self.appear = Tween(self, 460, 1.0)

    def value(self) -> int:
        return self._value

    def prepare_appear(self):
        self.appear.set(0.0)

    def appear_in(self, delay: int = 0):
        QTimer.singleShot(delay, lambda: self.appear.to(1.0))

    def setValue(self, v: int, animate: bool = True):
        self._value = int(clamp(v, 1, CUSTOM_MAX))  # yazı gerçek süreyi gösterir
        (self.pos_t.to if animate else self.pos_t.set)(min(self._value, SLIDER_MAX))  # topuz 3 saatte durur
        self.update()

    def _track(self) -> QRectF:
        return QRectF(self.rect()).adjusted(12, 8, -12, -10)

    def _knob(self, v: float) -> QRectF:
        inner = self._track().adjusted(3, 3, -3, -3)
        frac = clamp((v - SLIDER_MIN) / (SLIDER_MAX - SLIDER_MIN), 0.0, 1.0)
        x = inner.left() + (inner.width() - self.KNOB_W) * frac
        return QRectF(x, inner.top(), self.KNOB_W, inner.height())

    def _raw_at(self, knob_left: float) -> float:
        inner = self._track().adjusted(3, 3, -3, -3)
        frac = clamp((knob_left - inner.left()) / max(1.0, inner.width() - self.KNOB_W), 0.0, 1.0)
        return SLIDER_MIN + frac * (SLIDER_MAX - SLIDER_MIN)

    def _v_at(self, knob_left: float) -> int:
        raw = self._raw_at(knob_left)
        return int(clamp(round(raw / SLIDER_STEP) * SLIDER_STEP, SLIDER_MIN, SLIDER_MAX))

    def _user(self, v: int, animate: bool):
        v = int(clamp(v, SLIDER_MIN, SLIDER_MAX))
        if v == self._value:
            return
        self._value = v
        (self.pos_t.to if animate else self.pos_t.set)(v)
        self.valueChanged.emit(v)

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            e.ignore()
            return
        x = e.position().x()
        kr = self._knob(self.pos_t.value)
        if kr.contains(e.position()):
            self._grab = x - kr.left()
        elif self._track().contains(e.position()):
            self._grab = self.KNOB_W / 2
            self._user(self._v_at(x - self._grab), animate=True)
        else:
            e.ignore()
            return
        self._dragging = True
        self.drag.to(1.0, 80, QEasingCurve.Type.OutCubic)

    def mouseMoveEvent(self, e):
        if self._dragging:
            # topuz parmağı serbestçe izler; süre 5 dakikalık adımlarla değişir
            left = e.position().x() - self._grab
            self.pos_t.set(self._raw_at(left))
            v = self._v_at(left)
            if v != self._value:
                self._value = v
                self.valueChanged.emit(v)
        else:
            on = self.isEnabled() and self._track().contains(e.position())
            self.hover.to(1 if on else 0)
            self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _):
        if self._dragging:  # bırakınca en yakın adıma yaylanarak oturur
            self.pos_t.to(min(self._value, SLIDER_MAX), 460, spring(1.8))
        self._dragging = False
        self.drag.to(0.0, 520, spring(2.6))

    def leaveEvent(self, e):
        self.hover.to(0)
        super().leaveEvent(e)

    def wheelEvent(self, e):
        if self.isEnabled():
            base = min(self._value, SLIDER_MAX)
            self._user(base + (WHEEL_STEP if e.angleDelta().y() > 0 else -WHEEL_STEP), animate=True)

    def keyPressEvent(self, e):
        steps = {Qt.Key.Key_Right: SLIDER_STEP, Qt.Key.Key_Up: SLIDER_STEP,
                 Qt.Key.Key_Left: -SLIDER_STEP, Qt.Key.Key_Down: -SLIDER_STEP,
                 Qt.Key.Key_PageUp: 30, Qt.Key.Key_PageDown: -30}
        if e.key() in steps and self.isEnabled():
            self._user(min(self._value, SLIDER_MAX) + steps[e.key()], animate=True)
        else:
            super().keyPressEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.enable.to(1.0 if self.isEnabled() else 0.0)
        super().changeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        en = self.enable.value
        a = self.appear.value
        p.setOpacity(a)
        bar = QRectF(self.rect())
        p.fillRect(bar, FLAT_SURFACE)
        p.fillRect(QRectF(0, bar.bottom() - 1, bar.width(), 1), FLAT_SEAM)
        if a < 0.999:
            p.translate(0, (1 - a) * 10)

        # oluk: seçilen süre kadarı soluk kırmızıyla dolar
        tr = self._track()
        groove = rounded(tr, 6)
        p.fillPath(groove, FLAT_WELL)
        x = self._knob(self.pos_t.value).center().x()
        p.save()
        p.setClipPath(groove)
        p.fillRect(QRectF(tr.left(), tr.top(), x - tr.left(), tr.height()), alpha(RED, 70 * en))

        # süre yazısı: çubuğun boş kalan tarafında; ortadan geçerken öbür yana süzülür
        text = fmt_human(self._value)
        f = make_font(17, QFont.Weight.DemiBold)
        fm = QFontMetricsF(f)
        tw = fm.horizontalAdvance(text)
        frac = (x - tr.left()) / tr.width()
        sides = ((QRectF(x, tr.top(), tr.right() - x, tr.height()), clamp((0.61 - frac) / 0.06, 0, 1)),
                 (QRectF(tr.left(), tr.top(), x - tr.left(), tr.height()), clamp((frac - 0.55) / 0.06, 0, 1)))
        p.setFont(f)
        p.setPen(mix(QColor("#6C6C72"), QColor("#F2F2F4"), en))
        for region, o in sides:
            if o <= 0.01 or region.width() < tw * 0.6:
                continue
            p.setOpacity(a * o)
            p.drawText(QPointF(region.center().x() - tw / 2, region.center().y() + fm.capHeight() / 2), text)
        p.setOpacity(a)

        # tutamak: dolumun ucunda ince kırmızı çubuk; üzerine gelince ve tutunca ışığı genişler
        h, d = self.hover.value * en, clamp(self.drag.value, 0.0, 1.0)
        for w, al in ((10 + 4 * d, 40 + 30 * h), (6 + 2 * d, 80 + 40 * h)):
            p.fillRect(QRectF(x - w / 2, tr.top() + 2, w, tr.height() - 4), alpha(RED, al * en))
        p.fillRect(QRectF(x - 1.5, tr.top() + 2, 3, tr.height() - 4), mix(QColor("#5A2A28"), QColor("#FF6B61"), en))
        p.restore()
        p.setPen(QPen(FLAT_EDGE, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(groove)


# ── Özel süre kutusu (içe gömülü) ──────────────────────────────────────────
class RecessedInput(QWidget):
    """Özel süre kutusu. Sağdaki küçük yazıya ("min") tıklayınca saat moduna geçer: süre yerine
    kapanma saati yazılır (ör. 23:30)."""
    submitted = Signal()
    textChanged = Signal(str)
    modeChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.edit = QLineEdit(self)
        self.edit.setFrame(False)
        self.edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.edit.setPlaceholderText("Custom")
        self.edit.setFont(make_font(14, QFont.Weight.Bold, tnum=True))
        self.edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,4}(:\d{0,2})?$"), self))
        self.edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #F2F2F4;"
            f" selection-background-color: {css_rgba(alpha(RED, 170))}; selection-color: white; }}"
            "QLineEdit:disabled { color: #5A5A5F; }")
        pal = self.edit.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6C6C72"))
        self.edit.setPalette(pal)
        self.unit = QLabel("min", self)
        self.unit.setFont(make_font(10, QFont.Weight.Bold))
        self.unit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unit.installEventFilter(self)
        self.clock = False  # True: süre değil kapanma saati yazılır
        self._mode_texts()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(19, 8, 17, 9)  # yazı ortadaki çukur yuvanın içinde
        lay.setSpacing(4)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.unit)
        self._lay = lay
        self._dx = 0  # titreme: yuvanın ve yazının yatay kayması
        self.focus = Tween(self, 200)
        self.shake_t = Tween(self, 480, 1.0, QEasingCurve.Type.Linear, on_change=self._shake_step)
        self.err = Tween(self, 900, 0.0)  # geçersiz süre: kenar bir an kızarır
        self.enable = Tween(self, 240, 1.0)
        self.appear = Tween(self, 460, 1.0, on_change=self._appear_step)
        self.edit.installEventFilter(self)
        self.edit.returnPressed.connect(self.submitted)
        self.edit.textChanged.connect(self._changed)

    def _changed(self, text: str):
        self._mode_texts()
        self.textChanged.emit(text)

    def toggle_clock(self):
        self.clock = not self.clock
        self.edit.blockSignals(True)
        self.edit.clear()  # yazılanın anlamı değişti (süre ⇄ saat): baştan yazılsın
        self.edit.blockSignals(False)
        self._mode_texts()
        self.edit.setFocus()
        self.modeChanged.emit()

    def _mode_texts(self):
        if self.clock:
            self.unit.setText("clock")
            self.unit.setStyleSheet("color: #FF7A70; background: transparent;")
            self.unit.setToolTip("Switch back to a duration")
            self.edit.setPlaceholderText("e.g. 23:30")
            self.edit.setToolTip("Type the time to shut down (e.g. 23:30).\n"
                                 "Click \u201cclock\u201d to type a duration instead.\nPress Enter to start.")
        else:
            self.unit.setText("h:min" if ":" in self.edit.text() else "min")
            self.unit.setStyleSheet("color: #8E8E93; background: transparent;")
            self.unit.setToolTip("Switch to a clock time (e.g. 23:30)")
            self.edit.setPlaceholderText("Custom")
            self.edit.setToolTip("Type minutes (e.g. 75) or hours:minutes (e.g. 2:15).\n"
                                 "Click \u201cmin\u201d to type a clock time instead.\nPress Enter to start.")

    def prepare_appear(self):
        self.appear.set(0.0)
        for w in (self.edit, self.unit):
            eff = QGraphicsOpacityEffect(w)
            eff.setOpacity(0.0)
            w.setGraphicsEffect(eff)

    def appear_in(self, delay: int = 0):
        QTimer.singleShot(delay, lambda: self.appear.to(1.0))

    def _appear_step(self):
        a = self.appear.value
        for w in (self.edit, self.unit):
            eff = w.graphicsEffect()
            if eff is None:
                continue
            if a >= 0.999:
                w.setGraphicsEffect(None)  # belirme bitti: efekt gereksiz yük olmasın
            else:
                eff.setOpacity(a)

    def shake(self):
        """Geçersiz süre: yuva "hayır" der gibi sağa sola titrer, kenarı bir an kızarır."""
        self.shake_t.set(0.0)
        self.shake_t.to(1.0)
        self.err.set(1.0)
        self.err.to(0.0)

    def _shake_step(self):
        u = self.shake_t.value
        dx = round(6 * math.sin(u * math.tau * 3) * (1 - u) ** 1.3) if u < 1.0 else 0
        if dx != self._dx:
            self._dx = dx
            self._lay.setContentsMargins(19 + dx, 8, 17 - dx, 9)

    def text(self) -> str:
        return self.edit.text()

    def clear(self):
        self.edit.blockSignals(True)
        self.edit.clear()
        self.edit.blockSignals(False)
        self._mode_texts()

    def mousePressEvent(self, e):
        self.edit.setFocus()
        super().mousePressEvent(e)

    def eventFilter(self, obj, e):
        if obj is self.unit and e.type() == QEvent.Type.MouseButtonPress and self.isEnabled():
            self.toggle_clock()  # "min" ⇄ "clock"
            return True
        if obj is self.edit:
            if e.type() == QEvent.Type.FocusIn:
                self.focus.to(1)
            elif e.type() == QEvent.Type.FocusOut:
                self.focus.to(0)
        return super().eventFilter(obj, e)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.enable.to(1.0 if self.isEnabled() else 0.0)
        super().changeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f, en = self.focus.value, self.enable.value
        p.setOpacity((0.5 + 0.5 * en) * self.appear.value)
        r = QRectF(self.rect())
        p.fillRect(r, FLAT_SEAM)
        p.fillRect(r.adjusted(0.5, 0.5, -0.5, -0.5), FLAT_SURFACE)
        # ortadaki kutu: odakta / hatada kenarı kızarır
        slot = r.adjusted(9, 8, -9, -9).translated(self._dx, 0)
        path = rounded(slot, 6)
        p.fillPath(path, FLAT_WELL)
        p.setPen(QPen(mix(FLAT_EDGE, RED, max(f, self.err.value)), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)


class LowerPanel(QWidget):
    """Hazır süreler ve alt butonların durduğu koyu zemin."""

    def __init__(self, radius: float, parent=None):
        super().__init__(parent)
        self.radius = radius

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#08080A"))
        g.setColorAt(1, QColor("#000000"))
        p.save()
        p.setClipPath(rounded(r.adjusted(0, -self.radius - 1, 0, 0), self.radius))
        p.fillRect(r, g)
        p.restore()
        p.setPen(QColor(255, 255, 255, 14))
        p.drawLine(QPointF(0, 0.5), QPointF(r.right(), 0.5))


class BrandPlate(QWidget):
    """Butonların altındaki siyah şeritte, tam ortada duran gölgeli kırmızı SHEOLWARE yazısı
    (Michroma harf şekilleri, gömülü vektör)."""
    CAP_H = 9.5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        self.appear = Tween(self, 700, 1.0)

    def prepare_appear(self):
        self.appear.set(0.0)

    def appear_in(self, delay: int = 0):
        QTimer.singleShot(delay, lambda: self.appear.to(1.0))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        a = self.appear.value
        p.setOpacity(a)
        path = sheolware_path()
        br = path.boundingRect()
        sc = self.CAP_H / br.height()
        tr = QTransform()
        tr.translate((self.width() - br.width() * sc) / 2, (self.height() - self.CAP_H) / 2 + (1 - a) * 4)
        tr.scale(sc, sc)
        glyphs = tr.map(path)
        gb = glyphs.boundingRect()
        # gölge: harflerin altına yumuşak koyu gölge
        shadow = glyphs.translated(0, 1.6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 110), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPath(shadow)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 230))
        p.drawPath(shadow)
        # kırmızı krom (Cancel butonundaki kırmızı ile aynı)
        p.setBrush(chrome_brush(gb.top(), gb.bottom(), stops=RED_CHROME_STOPS))
        p.drawPath(glyphs)


class FrameOverlay(QWidget):
    """Pencerenin yuvarlak kenarına ince koyu çizgi ve üstte hafif ışık (tıklamaları engellemez)."""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.owner.content_rect()
        R = self.owner.RADIUS
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), R, R)
        hl = QLinearGradient(r.topLeft(), r.bottomLeft())
        hl.setColorAt(0, QColor(255, 255, 255, 60))
        hl.setColorAt(0.08, QColor(255, 255, 255, 10))
        hl.setColorAt(1, QColor(255, 255, 255, 6))
        p.setPen(QPen(QBrush(hl), 1))
        p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), R - 1, R - 1)


# ── Mini pencere (ekranın sağ alt köşesi) ──────────────────────────────────
class MiniDock(QWidget):
    """Ana penceredeki kubbeden bir şerit: kırmızı karbon zemin, dolum halkalı küçük cam kubbe ve
    krom rakamlar; sağda pencere kenarına dayanan iki tonlu Expand butonu."""
    expandRequested = Signal()
    BODY_W, BODY_H = 230, 33
    M_L, M_T, M_R, M_B = 30, 20, 16, 34
    RADIUS = 9                     # ana pencerenin 14 px köşesinin ince gövdedeki karşılığı
    BTN_W = 78
    DOME_R, CHANNEL_W = 9.0, 3.6   # küçük kubbe ve çevresindeki dolum kanalı

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(f"{APP_NAME} — mini")
        self.setFixedSize(self.BODY_W + self.M_L + self.M_R, self.BODY_H + self.M_T + self.M_B)
        self.time_text = ""
        self.mode = "idle"
        self.deadline = None
        self._wall = None
        self._layouts: dict = {}  # rakam yerleşimleri
        self._glyphs: dict = {}   # tek tek rakam şekilleri
        self._prev_text: str | None = None
        self.roll = Tween(self, 280, 1.0, region=self._digits_region, fps=30)  # mekanik sayaç yuvarlanması
        self.fade = ModeFade(self)  # durum değişince renkler yumuşakça geçer
        self.ring = Tween(self, 650, 0.0)                  # halkanın gösterilen doluluğu
        self.intro = Tween(self, 760, 1.0, spring(1.3))    # belirirken halka sıfırdan dolup oturur
        self.reveal = Tween(self, 480, 1.0)                # belirirken rakamlar ve cam ışığı gelir
        self._drag = None
        self._anim = None
        self._nudge = None  # (animasyon, asıl konum): son dakikadaki sallanma
        body = self.body()
        self.btn = FlatButton("Expand", "expand", font_px=11, parent=self)
        self.btn.set_join(left=True, top=True, right=True, bottom=True)  # gövdenin sağ ucunu baştan sona kaplar
        self.btn.set_outer_corners((False, True, True, False), self.RADIUS)
        self.btn.setGeometry(int(body.right()) - self.BTN_W, int(body.top()), self.BTN_W, int(body.height()))
        self.btn.setToolTip("Open the main window")
        self.btn.clicked.connect(self.expandRequested)
        self.frame = FrameOverlay(self, self)  # kenar çizgisi butonun da üstünden geçer
        self.frame.setGeometry(self.rect())
        self.frame.raise_()

    def body(self) -> QRectF:
        return QRectF(self.M_L, self.M_T, self.BODY_W, self.BODY_H)

    def content_rect(self) -> QRectF:  # FrameOverlay için
        return self.body()

    def _strip(self) -> QRectF:
        """Karbon zeminli kısım: gövdenin Expand butonuna kadar olan bölümü."""
        b = self.body()
        return QRectF(b.left(), b.top(), self.btn.x() - 0.5 - b.left(), b.height())

    def _dome_center(self) -> QPointF:
        b = self.body()
        return QPointF(b.left() + 20, b.center().y())

    def _ring_r(self) -> float:
        return self.DOME_R + self.CHANNEL_W / 2 - 0.4  # iç kenar kubbenin altına biraz girer

    def set_state(self, prog, time_text, mode, deadline=None, animate=False):
        self.deadline = deadline
        if animate:  # ör. son dakikaya girerken halka baştan dolar
            self.ring.to(prog)
        elif self.ring.running():
            self.ring.retarget(prog)
        elif abs(prog - self.ring.value) * math.tau * self._ring_r() >= 0.5:  # halkanın ucu en az yarım piksel
            self.ring.set(prog)
        if time_text != self.time_text and self.time_text and self.isVisible():
            self._prev_text = self.time_text
            self.roll.set(0.0)
            self.roll.to(1.0, on_done=self._roll_done)
        if (time_text, mode) != (self.time_text, self.mode):
            self.time_text, self.mode = time_text, mode
            self.fade.switch(mode)
            if self.isVisible():
                self.update()

    # konum: gövde (gölge payı hariç) ekranın kullanılabilir alanı içinde kalır
    def _clamp(self, pos: QPoint, ag) -> QPoint:
        x = clamp(pos.x(), ag.x() - self.M_L, ag.x() + ag.width() - self.M_L - self.BODY_W)
        y = clamp(pos.y(), ag.y() - self.M_T, ag.y() + ag.height() - self.M_T - self.BODY_H)
        return QPoint(int(x), int(y))

    def corner_pos(self, screen) -> QPoint:
        """Gövdenin sağ alt köşesi, ekranın (panel hariç) sağ alt köşesine oturur."""
        ag = screen.availableGeometry()
        return QPoint(ag.x() + ag.width() - self.M_L - self.BODY_W,
                      ag.y() + ag.height() - self.M_T - self.BODY_H)

    def _run(self, start: QPoint, end: QPoint, op0, op1, ms, curve, done=None):
        self._stop_nudge()
        if self._anim:
            self._anim.stop()
        grp = QParallelAnimationGroup(self)
        pa = QPropertyAnimation(self, b"pos", grp)
        pa.setStartValue(start)
        pa.setEndValue(end)
        pa.setDuration(ms)
        pa.setEasingCurve(curve)
        oa = QPropertyAnimation(self, b"windowOpacity", grp)
        oa.setStartValue(op0)
        oa.setEndValue(op1)
        oa.setDuration(int(ms * 0.8))
        grp.addAnimation(pa)
        grp.addAnimation(oa)
        if done:
            grp.finished.connect(done)
        self._anim = grp
        grp.start()

    def slide_in(self, screen):
        end = self.corner_pos(screen)
        start = QPoint(end.x() + 120, end.y())
        self.intro.set(0.0)
        self.reveal.set(0.0)
        self.setWindowOpacity(0.0)
        self.move(start)
        self.show()
        self.raise_()
        self._run(start, end, 0.0, 1.0, 620, spring(1.5))
        QTimer.singleShot(120, lambda: self.intro.to(1.0))   # kayarken halka sıfırdan dolar
        QTimer.singleShot(200, lambda: self.reveal.to(1.0))

    def slide_out(self, done):
        start = self.pos()
        end = QPoint(start.x() + 120, start.y())

        def finish():
            self.hide()
            done()
        self._run(start, end, self.windowOpacity(), 0.0, 260, QEasingCurve.Type.InCubic, finish)

    def nudge(self):
        """Son dakika: başka işle uğraşırken gözden kaçmasın diye kısa bir kez sağa sola sallanır."""
        busy = self._anim is not None and self._anim.state() == QAbstractAnimation.State.Running
        if not self.isVisible() or self._drag is not None or busy:
            return
        self._stop_nudge()
        base = self.pos()
        a = QVariantAnimation(self)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setDuration(620)
        a.valueChanged.connect(lambda u: self.move(
            base.x() + round(7 * math.sin(u * math.tau * 3.5) * (1 - u) ** 1.3), base.y()))
        a.finished.connect(lambda: self.move(base))
        self._nudge = (a, base)
        a.start()

    def _stop_nudge(self):
        if self._nudge:
            a, base = self._nudge
            self._nudge = None
            if a.state() == QAbstractAnimation.State.Running:
                a.stop()
                self.move(base)

    # sürükleme: her yöne serbest, ekran dışına taşmaz
    def mousePressEvent(self, e):
        self._stop_nudge()
        if e.button() == Qt.MouseButton.LeftButton and self.body().contains(e.position()):
            self._drag = e.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            gp = e.globalPosition().toPoint()
            screen = QGuiApplication.screenAt(gp) or self.screen()
            self.move(self._clamp(gp - self._drag, screen.availableGeometry()))

    def mouseReleaseEvent(self, _):
        if self._drag is not None:
            self._drag = None
            self.unsetCursor()

    def mouseDoubleClickEvent(self, _):
        self.expandRequested.emit()

    def showEvent(self, e):
        super().showEvent(e)
        set_input_region(self, self.body())

    def _background(self) -> QPixmap:
        """Durağan katman: gölge, siyah gövde, kubbenin arkasındaki kırmızı karbon zemin ve kubbenin gölgesi."""
        dpr = self.devicePixelRatioF()
        if self._wall and self._wall[0] == dpr:
            return self._wall[1]
        pm = QPixmap(int(math.ceil(self.width() * dpr)), int(math.ceil(self.height() * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body, rad = self.body(), self.RADIUS
        s1, pad1 = soft_shadow(body.width(), body.height(), rad, 14, QColor(0, 0, 0, 190), dpr)
        s2, pad2 = soft_shadow(body.width(), body.height(), rad, 3, QColor(0, 0, 0, 150), dpr)
        p.drawImage(QPointF(body.x() - pad1, body.y() - pad1 + 8), s1)
        p.drawImage(QPointF(body.x() - pad2, body.y() - pad2 + 2), s2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))  # butonun arkası ve aradaki ince çizgi siyah kalır
        p.drawRoundedRect(body, rad, rad)

        strip, c = self._strip(), self._dome_center()
        p.setClipPath(rounded(body, rad))
        p.setClipRect(strip, Qt.ClipOperation.IntersectClip)
        p.save()  # kubbedeki kırmızı ışık, şeritte yatay yayılır
        p.translate(c)
        p.scale(1.0, 0.42)
        g = QRadialGradient(QPointF(0, 0), 190)
        g.setColorAt(0.0, QColor("#A10C06"))
        g.setColorAt(0.30, QColor("#690200"))
        g.setColorAt(0.64, QColor("#240000"))
        g.setColorAt(1.0, QColor("#040000"))
        p.fillRect(QRectF(-380, -570, 760, 1140), g)
        p.restore()
        tile, cell = HeroDome._carbon_tile(dpr)
        T = 2 * cell
        p.setOpacity(0.55)
        p.drawTiledPixmap(strip, tile, QPointF((cell / 2 - c.x()) % T, (cell / 2 - c.y()) % T))
        p.setOpacity(1.0)
        e = 7  # üst ve alt kenarda koyulaşma
        for a, b, area in ((strip.topLeft(), QPointF(strip.left(), strip.top() + e),
                            QRectF(strip.left(), strip.top(), strip.width(), e)),
                           (strip.bottomLeft(), QPointF(strip.left(), strip.bottom() - e),
                            QRectF(strip.left(), strip.bottom() - e, strip.width(), e))):
            eg = QLinearGradient(a, b)
            eg.setColorAt(0, QColor(0, 0, 0, 150))
            eg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(area, eg)
        outer = self._ring_r() + self.CHANNEL_W / 2
        sh = QRadialGradient(c + QPointF(0, 2), outer + 3)
        sh.setColorAt(0.72, QColor(0, 0, 0, 200))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.setBrush(sh)
        p.drawEllipse(c + QPointF(0, 2), outer + 3, outer + 3)
        p.end()
        self._wall = (dpr, pm)
        return pm

    def _paint_dome(self, p: QPainter, c: QPointF, color: QColor, pulse: float):
        lv = 1 - 0.45 * (1 - pulse) * self.fade.weight("danger")  # son dakika: cam nabızla kızarır
        lv *= 0.25 + 0.75 * self.reveal.value  # belirirken cam ışığı yanar
        paint_glass_dome(p, c, self.DOME_R, self.CHANNEL_W, clamp(self.ring.value * self.intro.value, 0.0, 1.0),
                         self.fade.color(lambda m: RING_COLORS[m][0]), self.fade.color(lambda m: RING_COLORS[m][1]),
                         color, pulse, 0.5 + 0.5 * self.fade.level(), lv)  # duraklatılmışken dolum söner ve yanar

    def _time_left(self) -> float:
        """Rakam alanının sol sınırı: halkanın dış kenarı."""
        return self._dome_center().x() + self._ring_r() + self.CHANNEL_W / 2

    def _digits_region(self) -> QRect:
        s, left = self._strip(), self._time_left()
        return QRectF(left, s.top(), s.right() - left, s.height()).toAlignedRect()

    def _roll_done(self):
        self._prev_text = None

    def _layout(self, text: str):
        """Rakamları tek tek yerleştirir, halka ile Expand arasında ortada:
        (yazı tipi, [(x, harf, genişlik)], taban çizgisi, kutu)."""
        strip, left = self._strip(), self._time_left()
        key = (text, left, strip.right())
        hit = self._layouts.get(key)
        if hit is not None:
            return hit
        f = fitted_font(text, strip.right() - left - 20, 19, QFont.Weight.Bold, min_px=11)
        fm = QFontMetricsF(f)
        advs = [fm.horizontalAdvance(ch) for ch in text]
        total = sum(advs)
        x0 = x = (left + strip.right() - total) / 2  # eşit genişlikli rakamlar: her saniye kıpırdamaz
        base = strip.center().y() - 0.5 + fm.capHeight() / 2
        items = []
        for ch, adv in zip(text, advs):
            items.append((x, ch, adv))
            x += adv
        lay = (f, items, base, QRectF(x0, base - fm.capHeight(), total, fm.capHeight()))
        if len(self._layouts) > 8:
            self._layouts.clear()
        self._layouts[key] = lay
        return lay

    def _glyph(self, font: QFont, ch: str) -> QPainterPath:
        key = (font.key(), ch)
        path = self._glyphs.get(key)
        if path is None:
            path = QPainterPath()
            path.addText(QPointF(0, 0), font, ch)
            if len(self._glyphs) > 60:
                self._glyphs.clear()
            self._glyphs[key] = path
        return path

    def _draw_glyph(self, p: QPainter, font: QFont, ch: str, x: float, base: float, band: QRectF,
                    dy: float, stops):
        path = self._glyph(font, ch).translated(x, base + dy)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 230))  # gölge
        p.drawPath(path.translated(0, 1.4))
        g = QLinearGradient(0, band.top() + dy, 0, band.bottom() + dy)  # parlaklık bandı harfle birlikte kayar
        for pos, col in stops:
            g.setColorAt(pos, col)
        p.setPen(QPen(QColor(0, 0, 0, 200), 0.8))
        p.setBrush(g)
        p.drawPath(path)

    def _paint_time(self, p: QPainter, pulse: float, tick: float):
        """Kubbedeki krom rakamların küçüğü. Saniye değişince değişen rakam yukarıdan iner (mekanik
        sayaç); son 10 saniyede her saniye değişiminde rakamlar vurur."""
        f, items, base, band = self._layout(self.time_text)
        stops = chrome_digit_stops(self.fade, 0.35 + 0.65 * pulse)
        p.save()
        p.setOpacity(p.opacity() * self.fade.level())  # duraklatılmışken rakamlar söner ve yanar
        rv = self.reveal.value
        if rv < 0.999:  # belirirken rakamlar hafifçe yukarı süzülerek gelir
            p.setOpacity(p.opacity() * rv)
            p.translate(0, (1 - rv) * 4)
        sc = 1 + 0.11 * tick
        if abs(sc - 1) > 1e-4:
            ctr = band.center()
            p.translate(ctr)
            p.scale(sc, sc)
            p.translate(-ctr)
        op = p.opacity()
        roll = self.roll.value
        prev = self._layout(self._prev_text) if (self._prev_text and roll < 1.0) else None
        if prev is not None and len(prev[1]) == len(items) and prev[0].pixelSize() == f.pixelSize():
            H = band.height() + 6
            for (x, ch, adv), (_, pch, _) in zip(items, prev[1]):
                if ch == pch:
                    self._draw_glyph(p, f, ch, x, base, band, 0.0, stops)
                    continue
                p.save()  # rakam penceresi: yalnızca bu hanenin içinde kayar
                p.setClipRect(QRectF(x - 2, band.top() - 4, adv + 4, band.height() + 9),
                              Qt.ClipOperation.IntersectClip)
                p.setOpacity(op * (1 - roll))
                self._draw_glyph(p, f, pch, x, base, band, roll * H, stops)          # eski aşağı kayıp çıkar
                p.setOpacity(op * min(1.0, roll * 1.4))
                self._draw_glyph(p, f, ch, x, base, band, -(1 - roll) * H, stops)    # yeni yukarıdan iner
                p.restore()
        else:
            if prev is not None:  # hane sayısı değişti (ör. 1:00:00 → 59:59): yumuşak geçiş
                pf, pitems, pbase, pband = prev
                p.setOpacity(op * (1 - roll))
                for x, ch, _ in pitems:
                    self._draw_glyph(p, pf, ch, x, pbase, pband, 0.0, stops)
                p.setOpacity(op * roll)
            for x, ch, _ in items:
                self._draw_glyph(p, f, ch, x, base, band, 0.0, stops)
        p.restore()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.drawPixmap(0, 0, self._background())
        pulse, tick = danger_pulse(self.mode, self.deadline)  # son 10 sn: kalp atışı ve saniye vuruşu
        pulse *= self.fade.weight("danger")  # son dakikaya girerken nabız yavaşça başlar
        p.setClipPath(rounded(self._strip(), self.RADIUS, (True, False, False, True)))
        self._paint_dome(p, self._dome_center(), self.fade.color(LED_COLORS.get), pulse)
        self._paint_time(p, pulse, tick)


# ── Ana pencere ──────────────────────────────────────────────────────────
class MainWindow(QWidget):
    M_L, M_T, M_R, M_B = 34, 26, 34, 48
    CONTENT_W = 364
    RADIUS = 14

    def __init__(self, dry_run: bool = False):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_NAME)
        self.dry_run = dry_run
        self.settings = QSettings(APP_NAME, APP_NAME)  # ~/.config/S-Timer/S-Timer.conf
        self.state = "idle"  # idle | running | paused | done
        try:
            saved = int(self.settings.value("minutes", 60))
        except (TypeError, ValueError):
            saved = 60
        self.selected = int(clamp(saved, 1, CUSTOM_MAX))
        self.total = 0.0
        self.deadline = 0.0
        self.remaining = 0.0
        self.wall_deadline: datetime | None = None
        self._warned = False
        self._override: tuple[str, str] | None = None
        self._shadow = None
        self._fade_anim = None
        self._saved_pos: QPoint | None = None
        self._last_idle_refresh = 0.0
        self._quitting = False
        self._requested = False  # kapatma masaüstünden istendi (ya da istek başarısız): Cancel başa döndürür
        self._clock: tuple[int, int] | None = None  # Custom kutusuna yazılan kapanma saati (saat, dakika)
        self.notifier = Notifier(self)
        self.notifier.actionInvoked.connect(self._on_notification_action)
        self.inhibitor = SleepInhibitor()

        self._build_ui()
        self.dock = MiniDock()
        self.dock.expandRequested.connect(self.restore_from_dock)

        self._set_selected(self.selected, "init")
        self._apply_state()

        self.ticker = QTimer(self)
        self.ticker.setInterval(100)
        self.ticker.timeout.connect(self._tick)
        self.ticker.start()
        self._stall_timer = QTimer(self)  # kapatma istendi ama bilgisayar kapanmadıysa başa dön
        self._stall_timer.setSingleShot(True)
        self._stall_timer.setInterval(SHUTDOWN_STALL_SECONDS * 1000)
        self._stall_timer.timeout.connect(self._shutdown_stalled)

        QShortcut(QKeySequence(Qt.Key.Key_Escape), self).activated.connect(self.minimize_to_dock)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self).activated.connect(self._on_primary)  # başlat / duraklat

    # ---------- arayüz ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(self.M_L, self.M_T, self.M_R, self.M_B)
        root.setSpacing(0)

        self.hero = HeroDome(self.RADIUS)
        self.hero.close_btn.clicked.connect(self.quit_app)
        root.addWidget(self.hero)
        self.slider = SlideTrack()
        self.slider.valueChanged.connect(lambda v: self._set_selected(v, "slider"))
        root.addWidget(self.slider)

        lower = LowerPanel(self.RADIUS)
        lay = QVBoxLayout(lower)
        lay.setContentsMargins(0, 0, 0, 0)  # hiç kenar boşluğu yok: butonlar kaydırağın altındaki çizgiye dayanır
        lay.setSpacing(0)  # sıralar arasında da boşluk yok: tek buton bloğu
        grid = QGridLayout()  # hazır süreler: tek blok, aralarında yalnızca ince çizgi
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(0)
        self.chips: list[FlatButton] = []
        for i, m in enumerate(PRESETS):
            chip = FlatButton(preset_label(m), checkable=True)
            chip.setFixedHeight(34)
            chip.minutes = m
            chip.clicked.connect(partial(self._set_selected, m, "chip"))
            row_i, col_i = divmod(i, 4)
            chip.set_join(left=True, top=True, right=True, bottom=True)  # her yanda komşuya/kenara dayanır
            grid.addWidget(chip, row_i, col_i)
            self.chips.append(chip)
        lay.addLayout(grid)
        act = QHBoxLayout()
        act.setSpacing(0)
        self.btn_primary = FlatButton("Start", "play", font_px=14)
        self.btn_primary.setFixedHeight(46)
        self.btn_primary.setToolTip("Start, pause or resume (Space)")
        self.btn_primary.clicked.connect(self._on_primary)
        self.input = RecessedInput()
        self.input.textChanged.connect(self._on_input)
        self.input.modeChanged.connect(lambda: self._on_input(self.input.text()))
        self.input.submitted.connect(self._on_submit)
        self.btn_min = FlatButton("Minimize", "dock")
        self.btn_min.setFixedHeight(42)
        self.btn_min.setToolTip("Continue in a small window at the bottom-right corner (Esc)")
        self.btn_min.clicked.connect(self.minimize_to_dock)
        self.btn_cancel = FlatButton("Cancel", "stop", fade_disabled=False, text_color=QColor("#FF6B61"))
        self.btn_cancel.setFixedHeight(42)
        self.btn_cancel.setToolTip("Cancel the countdown")
        self.btn_cancel.clicked.connect(self.cancel)
        self.input.setFixedHeight(46)
        self.btn_add = FlatButton("5 min", "plus", font_px=13)  # sayım sürerken Custom kutusunun yerinde
        self.btn_add.setFixedHeight(46)
        self.btn_add.setToolTip("Add 5 minutes to the countdown")
        self.btn_add.clicked.connect(lambda: self.add_time(5))
        self.btn_add.hide()
        self.btn_primary.set_join(left=True, top=True, right=True, bottom=True)
        self.btn_add.set_join(left=True, top=True, right=True, bottom=True)
        act.addWidget(self.btn_primary, 1)  # eşit: Start üstteki iki butonla aynı genişlikte
        act.addWidget(self.input, 1)
        act.addWidget(self.btn_add, 1)
        lay.addLayout(act)
        row = QHBoxLayout()
        row.setSpacing(0)
        self.btn_min.set_join(left=True, top=True, right=True)
        self.btn_cancel.set_join(left=True, top=True, right=True)
        row.addWidget(self.btn_min, 1)
        row.addWidget(self.btn_cancel, 1)
        lay.addLayout(row)
        self.brand = BrandPlate()  # butonların altındaki siyah şeridin tamamı; yazı tam ortada
        lay.addWidget(self.brand)
        root.addWidget(lower)

        self.frame = FrameOverlay(self, self)

        self.setFixedWidth(self.CONTENT_W + self.M_L + self.M_R)
        self.setFixedHeight(self.sizeHint().height())

    def content_rect(self) -> QRectF:
        return QRectF(self.M_L, self.M_T, self.width() - self.M_L - self.M_R,
                      self.height() - self.M_T - self.M_B)

    def resizeEvent(self, e):
        self.frame.setGeometry(self.rect())
        self.frame.raise_()
        super().resizeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.content_rect()
        R = self.RADIUS
        dpr = self.devicePixelRatioF()
        key = (r.width(), r.height(), dpr)
        if self._shadow is None or self._shadow[0] != key:
            self._shadow = (key,
                            soft_shadow(r.width(), r.height(), R, 24, QColor(0, 0, 0, 200), dpr),
                            soft_shadow(r.width(), r.height(), R, 4, QColor(0, 0, 0, 150), dpr))
        _, (s1, pad1), (s2, pad2) = self._shadow
        p.drawImage(QPointF(r.x() - pad1, r.y() - pad1 + 16), s1)
        p.drawImage(QPointF(r.x() - pad2, r.y() - pad2 + 3), s2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(r, R, R)

    def showEvent(self, e):
        super().showEvent(e)
        set_input_region(self, self.content_rect())

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.content_rect().contains(e.position()):
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()

    # ---------- seçim ----------
    def _set_selected(self, minutes: int, source: str):
        minutes = int(clamp(minutes, 1, CUSTOM_MAX))
        self.selected = minutes
        if source != "slider":
            self.slider.setValue(minutes, animate=source != "init")
        for chip in self.chips:
            chip.setChecked(chip.minutes == minutes)
        if source in ("slider", "chip"):
            self._clock = None
            if self.input.text():
                self.input.clear()
        self.settings.setValue("minutes", minutes)
        self._refresh(animate=source != "init")

    def _on_input(self, text: str):
        if self.input.clock:  # kapanma saati: kalan süre her an yeniden hesaplanır
            self._clock = parse_clock(text)
            for chip in self.chips:
                chip.setChecked(not self._clock and chip.minutes == self.selected)
            if not self._clock:
                self.slider.setValue(self.selected)  # saat silindi: seçili süreye dön
            self._refresh(animate=True)
            return
        if self._clock is not None:  # saatten süreye dönüldü
            self._clock = None
            self.slider.setValue(self.selected)
            for chip in self.chips:
                chip.setChecked(chip.minutes == self.selected)
            self._refresh(animate=True)
        m = parse_custom(text)
        if m:
            self._set_selected(m, "input")

    def _clock_seconds(self) -> float:
        now = datetime.now()
        return (next_clock(self._clock, now) - now).total_seconds()

    def _on_submit(self):
        text = self.input.text().strip()
        if text:
            if self.input.clock:
                self._clock = parse_clock(text)
                if not self._clock:
                    self.input.shake()  # "25:00", "23:" gibi geçersiz saat
                    return
            else:
                m = parse_custom(text)
                if not m:
                    self.input.shake()  # "0", ":" gibi geçersiz süre: başlatma, kutu titresin
                    return
                self._set_selected(m, "input")
        if self.state == "idle":
            self.start()

    # ---------- zamanlayıcı ----------
    def _on_primary(self):
        {"idle": self.start, "running": self.pause, "paused": self.resume}.get(self.state, lambda: None)()

    def start(self):
        self.total = float(self._clock_seconds() if self._clock else self.selected * 60)
        self.deadline = time.monotonic() + self.total
        self.wall_deadline = datetime.now() + timedelta(seconds=self.total)
        self._warned = self.total <= WARN_SECONDS
        self.state = "running"
        self.inhibitor.acquire()
        self._apply_state()
        self._refresh(animate=True)

    def pause(self):
        self.remaining = max(0.0, self.deadline - time.monotonic())
        self.state = "paused"
        self.inhibitor.release()
        self._apply_state()
        self._refresh(animate=True)

    def resume(self):
        self.deadline = time.monotonic() + self.remaining
        self.wall_deadline = datetime.now() + timedelta(seconds=self.remaining)
        self.state = "running"
        self.inhibitor.acquire()
        self._apply_state()
        self._refresh(animate=True)

    def cancel(self):
        if self.state in ("running", "paused"):
            self.notifier.close()
            self.state = "idle"
            self._override = None
            self.inhibitor.release()
            self._apply_state()
            self._refresh(animate=True)
        elif self.state == "done" and self._requested:  # kapatma olmadı ya da durduruldu: hemen başa dön
            self._reset_after_done()

    def add_time(self, minutes: int = 5):
        """Sayım sürerken süre ekler (ör. son dakikada kapatmayı ertelemek için)."""
        if self.state not in ("running", "paused"):
            return
        rem = self._remaining()
        extra = min(minutes * 60, max(0.0, CUSTOM_MAX * 60 - rem))
        if extra <= 0:
            return
        if self.state == "running":
            self.deadline += extra
            self.wall_deadline += timedelta(seconds=extra)
        else:
            self.remaining += extra
        self.total += extra
        self._warned = rem + extra <= WARN_SECONDS  # son dakikadan çıktıysa uyarı yeniden gelsin
        if not self._warned:
            self.notifier.close()
        self._refresh(animate=True)

    def _on_notification_action(self, key: str):
        """Son dakika bildirimindeki düğmeler; bildirimin kendisine tıklamak pencereyi açar."""
        if key == "cancel":
            self.cancel()
        elif key == "add5":
            self.add_time(5)
        elif key == "default":
            self.bring_to_front()

    def _show_in_slot(self, w: QWidget):
        """Start'ın yanındaki yer: boştayken Custom kutusu, sayım sürerken +5 min butonu."""
        if not w.isHidden():
            return
        (self.btn_add if w is self.input else self.input).hide()
        w.show()
        if self.isVisible():
            w.prepare_appear()
            w.appear_in(0)

    def _apply_state(self):
        idle = self.state == "idle"
        self._show_in_slot(self.btn_add if self.state in ("running", "paused") else self.input)
        for w in (self.slider, self.input, *self.chips):
            w.setEnabled(idle)
        self.btn_cancel.setEnabled(self.state in ("running", "paused") or (self.state == "done" and self._requested))
        self.btn_primary.setEnabled(self.state != "done")
        if self.state == "running":
            self.btn_primary.set_content("Pause", "pause")
            self.btn_primary.set_lit(False)
        elif self.state == "paused":
            self.btn_primary.set_content("Resume", "play")
            self.btn_primary.set_lit(True)
        else:
            self.btn_primary.set_content("Start", "play")
            self.btn_primary.set_lit(True)

    def _remaining(self) -> float:
        if self.state == "running":
            return max(0.0, self.deadline - time.monotonic())
        if self.state == "paused":
            return self.remaining
        return 0.0

    def _refresh(self, animate: bool = False):
        now = datetime.now()
        if self.state == "idle" and self._clock:  # kapanma saati yazıldı: o saate kalan süre
            target = next_clock(self._clock, now)
            secs = (target - now).total_seconds()
            minutes = max(1, math.ceil(secs / 60))
            prog = min(minutes, SLIDER_MAX) / SLIDER_MAX
            if self.slider.value() != minutes:
                self.slider.setValue(minutes, animate=animate)
            mode = "idle"
            sub = f"Shutdown at {target:%H:%M}"
        elif self.state == "idle":
            secs = self.selected * 60
            prog = min(self.selected, SLIDER_MAX) / SLIDER_MAX
            mode = "idle"
            sub = f"Shutdown ≈ {(now + timedelta(seconds=secs)):%H:%M}"
        elif self.state in ("running", "paused"):
            secs = self._remaining()
            prog = secs / self.total if self.total else 0.0
            if self.state == "paused":
                mode, sub = "paused", "Paused"
            elif secs <= WARN_SECONDS:
                mode = "danger"
                prog = secs / min(WARN_SECONDS, self.total)  # son dakika halkayı baştan doldurur
                sub = f"Shutdown at {self.wall_deadline:%H:%M:%S}"  # son dakikayı kırmızı nabız anlatır
            else:
                mode, sub = "running", f"Shutdown at {self.wall_deadline:%H:%M}"
        else:  # done
            secs, prog = 0, 0.0
            mode, sub = self._override or ("done", "Shutting down…")
        text = fmt_clock(secs)
        dl = self.deadline if self.state == "running" else None
        self.hero.set_state(prog, text, sub, mode, animate, dl)
        self.dock.set_state(prog, text, mode, dl, animate)

    def _tick(self):
        if self.state == "running":
            rem = self._remaining()
            if rem <= 0:
                self._finish()
                return
            expected = datetime.now() + timedelta(seconds=rem)
            if self.wall_deadline is None or abs((expected - self.wall_deadline).total_seconds()) > 2:
                self.wall_deadline = expected  # uyku ya da saat değişikliği sonrası kapanış saati kaymasın
            if rem <= WARN_SECONDS and not self._warned:
                self._warned = True
                self.dock.nudge()  # mini açıksa dikkat çeksin
                if self.notifier.supports_actions():
                    self.notifier.show("Your computer will shut down in 1 minute",
                                       "Cancel it or add 5 more minutes.",
                                       (("cancel", "Cancel shutdown"), ("add5", "+5 min"), ("default", "Open")))
                else:
                    self.notifier.show("Your computer will shut down in 1 minute",
                                       f"Open the {APP_NAME} window to cancel.")
            self._refresh(animate=self.hero.mode != "danger" and rem <= WARN_SECONDS)
            danger = rem <= WARN_SECONDS
            self._set_tick(33 if rem <= 10 else 66 if danger else 100)
            if danger:
                self.hero.update_dome()
                if self.dock.isVisible():
                    self.dock.update()
        elif self.state == "paused":
            self._set_tick(50)  # duraklatılmışken ışık yavaşça söner ve yanar
            if self.isVisible():
                self.hero.update_dome()
            if self.dock.isVisible():
                self.dock.update()
        elif self.state == "idle":
            self._set_tick(100)
            now = time.monotonic()
            if now - self._last_idle_refresh > 1.0:
                self._last_idle_refresh = now
                self._refresh()

    def _set_tick(self, ms: int):
        if self.ticker.interval() != ms:  # aynı aralıkla çağırınca sayaç baştan kurulmasın
            self.ticker.setInterval(ms)

    def _finish(self):
        self.notifier.close()
        self.state = "done"
        self.inhibitor.release()
        self._set_tick(100)
        if self.dry_run:
            self._override = ("test", "Skipped (test mode)")
        else:
            self._override = ("done", "Shutting down…")
        self._apply_state()
        self._refresh(animate=True)
        QTimer.singleShot(700, self.hero.crt_off)      # mesaj okunduktan sonra ekran söner
        QTimer.singleShot(1900, self._power_off)

    def _power_off(self):
        if self._quitting:  # kullanıcı son anda çıktı: kapatma iptal (kapanış animasyonu sürerken de)
            return
        ok, err = power_off(self.dry_run)
        if self.dry_run:
            QTimer.singleShot(1300, self._reset_after_done)
            return
        self._requested = True
        self._apply_state()  # Cancel ile hemen başa dönülebilsin
        if ok:  # istek iletildi; ama bir uygulama (ör. kaydedilmemiş belge) kapatmayı durdurabilir
            self._stall_timer.start()
        else:
            self._override = ("done", f"Shutdown failed: {err}")
            self._refresh()
            self.hero.crt_on()
            QTimer.singleShot(6000, self._reset_after_done)

    def _shutdown_stalled(self):
        """Kapatma istendi ama bilgisayar hâlâ açık: masaüstü ya da bir uygulama kapatmayı durdurmuş."""
        if self.state != "done" or self._quitting:
            return
        self._override = ("done", "Shutdown stopped")
        self._refresh()
        self.hero.crt_on()
        QTimer.singleShot(6000, self._reset_after_done)

    def _reset_after_done(self):
        if self.state != "done":  # Cancel ile zaten başa dönüldü (ya da yeni sayım başladı)
            return
        self._requested = False
        self._stall_timer.stop()
        self._override = None
        self.state = "idle"
        self._apply_state()
        self._refresh(animate=True)
        self.hero.crt_on()  # test modunda ekran tüplü TV gibi yeniden açılır

    # ---------- pencere geçişleri ----------
    def _fade(self, start: float, end: float, ms: int, done=None):
        if self._fade_anim:
            self._fade_anim.stop()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setStartValue(start)
        a.setEndValue(end)
        a.setDuration(ms)
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        if done:
            a.finished.connect(done)
        self._fade_anim = a
        a.start()

    def _intro_cascade(self):
        """Açılışta belirecek parçalar ve gecikmeleri (ms): yukarıdan aşağıya, soldan sağa."""
        steps = [(self.slider, 320)]
        steps += [(chip, 420 + 45 * (i % 4) + (190 if i >= 4 else 0)) for i, chip in enumerate(self.chips)]
        steps += [(self.btn_primary, 800), (self.input, 850), (self.btn_min, 910), (self.btn_cancel, 960),
                  (self.brand, 1150)]
        return steps

    def show_centered(self):
        ag = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        self.move(ag.center() - self.rect().center())
        self.hero.prepare_intro()
        cascade = self._intro_cascade()
        for w, _ in cascade:
            w.prepare_appear()
        self.setWindowOpacity(0.0)
        self.show()
        self._fade(0.0, 1.0, 320)
        self.hero.start_intro()
        for w, delay in cascade:
            w.appear_in(delay)

    def minimize_to_dock(self):
        if self.dock.isVisible():
            return
        self._saved_pos = self.pos()
        screen = self.screen() or QGuiApplication.primaryScreen()
        self._refresh()

        def after():
            self.hide()
            self.dock.slide_in(screen)
        self._fade(self.windowOpacity(), 0.0, 170, after)

    def restore_from_dock(self):
        def after():
            if self._saved_pos is not None:
                self.move(self._saved_pos)
            self.setWindowOpacity(0.0)
            self.show()
            self.raise_()
            self.activateWindow()
            self._fade(0.0, 1.0, 240)
        self.dock.slide_out(after)

    def bring_to_front(self):
        """İkinci kez açılmaya çalışılınca var olan pencereyi öne getir."""
        if self.dock.isVisible():
            self.restore_from_dock()
            return
        self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        """Çıkış: kubbe tüplü TV gibi hızla söner, pencere solar, sonra uygulama kapanır."""
        if self._quitting:
            return
        self._quitting = True
        self.ticker.stop()  # kapanış sürerken geri sayım bitip bilgisayarı kapatmasın
        self.inhibitor.release()
        self.notifier.close()
        self.dock.hide()
        if not self.isVisible() or self.windowOpacity() < 0.05:
            QApplication.quit()
            return
        self.hero.crt_off(480)
        QTimer.singleShot(220, lambda: self._fade(self.windowOpacity(), 0.0, 340, QApplication.quit))

    def closeEvent(self, e):
        if self._quitting:  # kapanış animasyonu bitti, uygulama çıkıyor
            e.accept()
            return
        e.ignore()  # Alt+F4 vb.: önce kapanış animasyonu
        self.quit_app()


def _prefer_xcb():
    """Wayland'da pencereler kendini konumlayamaz; mini pencerenin ekranın köşesine
    yerleşebilmesi için mümkünse XWayland (xcb) kullan."""
    if os.environ.get("QT_QPA_PLATFORM"):
        return
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" and os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb;wayland"


def main():
    dry_run = any(a in ("--test", "--dry-run", "-t") for a in sys.argv[1:])
    _prefer_xcb()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setApplicationName(APP_NAME)
    if QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, f"{DESKTOP_ID}.desktop"):
        QApplication.setDesktopFileName(DESKTOP_ID)  # kuruluysa görev çubuğu menüdeki simgeyi kullanır
    app = QApplication(sys.argv)
    # tek kopya: zaten açıksa onu öne getir ve çık
    server_name = f"{DESKTOP_ID}-{os.getuid()}"
    probe = QLocalSocket()
    probe.connectToServer(server_name)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return
    QLocalServer.removeServer(server_name)  # çökmüş bir kopyadan kalan soket dosyası
    server = QLocalServer()
    server.listen(server_name)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_app_icon())
    app.setFont(make_font(13))
    app.setStyleSheet(
        "QToolTip { background-color: #1C1C1E; color: #EDEDF0; border: 1px solid #3A3A3D;"
        " border-radius: 6px; padding: 5px 8px; }")
    win = MainWindow(dry_run=dry_run)

    def on_second_launch():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.disconnected.connect(conn.deleteLater)
            win.bring_to_front()
    server.newConnection.connect(on_second_launch)
    win.show_centered()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
