# -*- coding: utf-8 -*-
"""Table and chart as plain HTML and SVG. Every text goes through ``Markup.format``/``%`` and is escaped."""
from markupsafe import Markup, escape

COLOR = "#5146e5"
PALETTE = ["#5146e5", "#148f84", "#e9a62b", "#d9534f", "#5b8def", "#9b59b6", "#6c757d", "#2f9e44"]
MAX_BARS, MAX_COLUMNS, MAX_POINTS, MAX_SLICES = 15, 31, 120, 8
NUMBERS = (int, float)


def _short(text, size):
    text = str(text)
    return text if len(text) <= size else text[:size - 1] + "\u2026"


def table(headers, rows, totals=None, total_label="", numeric=()):
    """``numeric`` holds the positions of right-aligned columns."""
    def cells(values, tag, extra=""):
        return Markup("").join(
            Markup("<%s class='%s'>%s</%s>") % (Markup(tag), "text-end" if i in numeric else "text-start", v, Markup(tag))
            for i, v in enumerate(values))
    head = Markup("<thead><tr>%s</tr></thead>") % cells(headers, "th")
    body = Markup("<tbody>%s</tbody>") % Markup("").join(
        Markup("<tr>%s</tr>") % cells([c["text"] for c in row], "td") for row in rows)
    foot = Markup("")
    if totals:
        blanks = [""] * (len(headers) - len(totals) - 1)
        foot = Markup("<tfoot><tr class='fw-bold border-top'>%s</tr></tfoot>") % cells(
            [total_label] + blanks + [c["text"] for c in totals], "td")
    return Markup("<div class='table-responsive'><table class='table table-sm table-hover mb-2'>%s%s%s</table></div>") % (head, body, foot)


def cards(items):
    """Single figures: ``[(label, text)]``."""
    return Markup("<div class='d-flex flex-wrap'>%s</div>") % Markup("").join(
        Markup("<div class='border rounded p-3 me-3 mb-3'><div class='text-muted'>%s</div><div class='h2 mb-0'>%s</div></div>")
        % (label, text) for label, text in items)


def _svg(width, height, label, parts):
    return Markup("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %d %d' role='img' aria-label='%s' "
                  "style='width:100%%;max-width:%dpx;height:auto;' font-family='inherit' font-size='13'>%s</svg>") % (
        width, height, label, width, Markup("").join(parts))


def _text(x, y, text, anchor="start", opacity=1):
    return Markup("<text x='%.1f' y='%.1f' text-anchor='%s' fill='currentColor' fill-opacity='%s'>%s</text>") % (x, y, anchor, opacity, text)


def bars(points, label):
    """Horizontal bars for comparisons; ``points`` is ``[(name, value, text)]``."""
    width, left, right, row = 820, 230, 130, 30
    low, high = min(0, min(p[1] for p in points)), max(0, max(p[1] for p in points))
    scale = (width - left - right) / ((high - low) or 1)
    zero = left - low * scale
    parts = []
    for i, (name, value, text) in enumerate(points):
        y = i * row + 4
        size = abs(value) * scale
        x = zero if value >= 0 else zero - size
        parts.append(_text(left - 10, y + 16, _short(name, 30), "end"))
        parts.append(Markup("<rect x='%.1f' y='%.1f' width='%.1f' height='%d' rx='3' fill='%s'><title>%s: %s</title></rect>") % (
            x, y, max(size, 1), row - 8, COLOR if value >= 0 else "#d9534f", name, text))
        parts.append(_text(max(zero, x + size) + 8, y + 16, text, opacity=0.8))
    return _svg(width, len(points) * row + 8, label, parts)


def over_time(points, label, kind="line", low_text="", high_text=""):
    """Line or columns along a time axis."""
    # In a dip of the line the figure goes below the point, where nothing crosses it.
    show_values = len(points) <= 13
    around = [[points[j][1] for j in (i - 1, i + 1) if 0 <= j < len(points)] for i in range(len(points))]
    dips = {i for i, p in enumerate(points) if kind == "line" and show_values and around[i] and p[1] < min(around[i])}
    width, height, left, right, top, bottom = 820, 300, 20, 20, 30, 52 if dips else 34
    low, high = min(0, min(p[1] for p in points)), max(0, max(p[1] for p in points))
    scale = (height - top - bottom) / ((high - low) or 1)
    step = (width - left - right) / len(points)

    def at(i, value):
        return left + step * (i + 0.5), height - bottom - (value - low) * scale

    zero = at(0, 0)[1]
    parts = [Markup("<line x1='%d' x2='%d' y1='%.1f' y2='%.1f' stroke='currentColor' stroke-opacity='0.3'/>") % (left, width - right, zero, zero)]
    if kind == "line":
        path = " ".join("%.1f,%.1f" % at(i, p[1]) for i, p in enumerate(points))
        parts.append(Markup("<polyline points='%s' fill='none' stroke='%s' stroke-width='2.5' stroke-linejoin='round'/>") % (path, COLOR))
    every = max(1, -(-len(points) // 12))
    for i, (name, value, text) in enumerate(points):
        x, y = at(i, value)
        if kind == "line":
            parts.append(Markup("<circle cx='%.1f' cy='%.1f' r='4' fill='%s'><title>%s: %s</title></circle>") % (x, y, COLOR, name, text))
        else:
            parts.append(Markup("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' rx='2' fill='%s'><title>%s: %s</title></rect>") % (
                x - step * 0.35, min(y, zero), step * 0.7, max(abs(y - zero), 1), COLOR if value >= 0 else "#d9534f", name, text))
        if show_values:
            short = _compact(value)
            below = zero + 17 if y <= zero <= y + 24 else y + 20
            # On a slope it goes to the side where the line falls away from it.
            falls, rises = (kind == "line" and i not in dips and 0 < i < len(points) - 1 and test
                            for test in (points[i - 1][1] > value, points[min(i + 1, len(points) - 1)][1] > value))
            side, shift = ("start", -4) if falls else ("end", 4) if rises else ("middle", 0)
            parts.append(_text(x + shift, below if i in dips else min(y, zero) - 9, short, side, 0.8))
        if i % every == 0:
            parts.append(_text(x, height - 10, name, "middle", 0.8))
    return _svg(width, height, label, parts)


def _compact(value):
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(value) >= size:
            return ("%.1f" % (value / size)).rstrip("0").rstrip(".") + unit
    return ("%.2f" % value).rstrip("0").rstrip(".")


def pie(points, label):
    """Ring of shares with a legend; only for positive values."""
    total = sum(p[1] for p in points)
    radius, around = 80, 2 * 3.14159265 * 80
    parts, offset = [], 0.0
    height = max(240, len(points) * 26 + 30)
    for i, (name, value, text) in enumerate(points):
        share = value / total
        color = PALETTE[i % len(PALETTE)]
        parts.append(Markup("<circle cx='130' cy='120' r='%d' fill='none' stroke='%s' stroke-width='46' stroke-dasharray='%.2f %.2f' "
                            "stroke-dashoffset='%.2f' transform='rotate(-90 130 120)'><title>%s: %s</title></circle>") % (
            radius, color, share * around, around, -offset * around, name, text))
        y = 30 + i * 26
        parts.append(Markup("<rect x='290' y='%d' width='14' height='14' rx='3' fill='%s'/>") % (y - 11, color))
        parts.append(_text(314, y, "%s: %s (%.1f%%)" % (_short(name, 40), text, share * 100)))
        offset += share
    return _svg(820, height, label, parts)


def chart(kind, points, label, is_time):
    """Return ``(svg, shown)``: the best chart for the data and how many rows it covers."""
    points = [(name, float(value), text) for name, value, text in points if isinstance(value, NUMBERS)]
    if kind == "none" or len(points) < 2 or not any(p[1] for p in points):
        return Markup(""), 0
    if is_time and kind != "pie":
        points = points[:MAX_POINTS if kind == "line" else MAX_COLUMNS]
        return over_time(points, escape(label), kind), len(points)
    if kind == "pie" and len(points) <= MAX_SLICES and all(p[1] >= 0 for p in points):
        return pie(points, escape(label)), len(points)
    points = points[:MAX_BARS]
    return bars(points, escape(label)), len(points)
