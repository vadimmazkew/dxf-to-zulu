import math
import os
import re
import ezdxf
from shapely.geometry import LineString, Point

import config


def match_layer(
    layer_name: str,
    patterns: list[str],
    exclude_patterns: list[str] | None = None,
) -> bool:
    name = layer_name.lower().strip()
    if exclude_patterns and any(re.search(p, name) for p in exclude_patterns):
        return False
    return any(re.search(p, name) for p in patterns)


def parse_pipe_text(text: str) -> tuple[str, int]:
    """Извлекает материал и диаметр из строки вида 'ст. 150', 'ПЭ Ø110', 'd=200 чуг'."""
    clean = text.replace("\n", " ").strip()
    material = ""
    diameter = 0

    for pattern, norm_name in config.MATERIAL_MAP.items():
        if re.search(pattern, clean, flags=re.IGNORECASE):
            material = norm_name
            break

    diam_match = re.search(
        r"(?:d|д|ду|ø|ф|%%c)?\s*=?\s*(\d{2,4})\b", clean, flags=re.IGNORECASE
    )
    if diam_match:
        val = int(diam_match.group(1))
        if 15 <= val <= 2000:
            diameter = val

    return material, diameter


def parse_well_elevations(text: str) -> tuple[float, float]:
    """Ищет отметки люка и лотка (числа формата 142.35 / 139.80)."""
    nums = [float(x) for x in re.findall(r"\b\d{2,3}\.\d{2}\b", text)]
    if len(nums) >= 2:
        return max(nums), min(nums)
    if len(nums) == 1:
        return nums[0], 0.0
    return 0.0, 0.0


def extract_texts(msp) -> list[dict]:
    texts = []
    for e in msp.query("TEXT MTEXT"):
        try:
            content = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
            content = content.strip()
            if not content:
                continue
            pos = e.dxf.insert
            texts.append({
                "text": content,
                "geom": Point(float(pos.x), float(pos.y)),
                "layer": e.dxf.layer,
            })
        except Exception:
            continue
    return texts


def _extract_insert_attrib_text(entity) -> str:
    parts = []
    try:
        for attrib in entity.attribs:
            txt = (attrib.dxf.text or "").strip()
            if txt:
                parts.append(txt)
    except Exception:
        pass
    return " ".join(parts)


def _lwpolyline_circle_center(e) -> tuple[float, float] | None:
    """Определяет центр мелкого замкнутого контура колодца с дуговыми сегментами."""
    if not e.closed:
        return None
    pts = list(e.get_points("xyb"))
    if len(pts) < 2 or len(pts) > 6:
        return None
    if not any(abs(p[2]) > 0.2 for p in pts):
        return None

    xs = [float(p[0]) for p in pts]
    ys = [float(p[1]) for p in pts]
    if len(pts) == 2:
        d = math.hypot(xs[1] - xs[0], ys[1] - ys[0])
        if 0.1 <= d <= 2.5 and abs(pts[0][2]) > 0.8 and abs(pts[1][2]) > 0.8:
            return ((xs[0] + xs[1]) / 2.0, (ys[0] + ys[1]) / 2.0)
        return None

    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    if 0.1 <= max(w, h) <= 2.5 and min(w, h) > 0 and 0.65 <= w / h <= 1.55:
        return ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)
    return None


def extract_network_from_dxf(
    dxf_path: str, layer_patterns: list[str]
) -> tuple[list[dict], list[dict]]:
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    filename = os.path.basename(dxf_path)
    exclude_patterns = getattr(config, "EXCLUDE_LAYER_PATTERNS", [])

    all_texts = extract_texts(msp)
    pipes = []
    wells = []

    # 1. Трубы
    for e in msp.query("LINE LWPOLYLINE POLYLINE"):
        layer = e.dxf.layer
        if not match_layer(layer, layer_patterns, exclude_patterns):
            continue

        if e.dxftype() == "LWPOLYLINE" and _lwpolyline_circle_center(e) is not None:
            continue

        coords: list[tuple[float, float]] = []
        if e.dxftype() == "LINE":
            coords = [
                (float(e.dxf.start.x), float(e.dxf.start.y)),
                (float(e.dxf.end.x), float(e.dxf.end.y)),
            ]
        elif e.dxftype() == "LWPOLYLINE":
            coords = [(float(p[0]), float(p[1])) for p in e.get_points("xy")]
            if e.closed and len(coords) >= 2 and coords[0] != coords[-1]:
                coords.append(coords[0])
        elif e.dxftype() == "POLYLINE":
            coords = [
                (float(v.dxf.location.x), float(v.dxf.location.y))
                for v in e.vertices
            ]
            if e.is_closed and len(coords) >= 2 and coords[0] != coords[-1]:
                coords.append(coords[0])

        if len(coords) < 2:
            continue

        line = LineString(coords)
        if line.length < config.MIN_PIPE_LENGTH:
            continue

        best_mat, best_diam, best_raw = "", 0, ""
        min_dist = config.SEARCH_RADIUS_PIPE

        for t in all_texts:
            d = line.distance(t["geom"])
            if d < min_dist:
                mat, diam = parse_pipe_text(t["text"])
                if mat or diam > 0:
                    min_dist = d
                    best_mat, best_diam, best_raw = mat, diam, t["text"]

        pipes.append({
            "coords": coords,
            "source": filename[:50],
            "layer": layer[:40],
            "material": best_mat,
            "diameter": best_diam,
            "length": round(line.length, 2),
            "node_a": 0,
            "node_b": 0,
            "snapped": "",
            "raw_text": best_raw[:80],
        })

    # 2. Колодцы (блоки INSERT, окружности CIRCLE, точки POINT, круглые LWPOLYLINE)
    for e in msp.query("INSERT CIRCLE POINT LWPOLYLINE"):
        layer = e.dxf.layer
        if not match_layer(layer, layer_patterns, exclude_patterns):
            continue

        attrib_text = ""
        if e.dxftype() == "INSERT":
            pt = (float(e.dxf.insert.x), float(e.dxf.insert.y))
            attrib_text = _extract_insert_attrib_text(e)
        elif e.dxftype() == "CIRCLE":
            pt = (float(e.dxf.center.x), float(e.dxf.center.y))
        elif e.dxftype() == "POINT":
            pt = (float(e.dxf.location.x), float(e.dxf.location.y))
        else:
            center = _lwpolyline_circle_center(e)
            if center is None:
                continue
            pt = center

        z_top, z_bot, best_raw = 0.0, 0.0, ""
        if attrib_text:
            z_top, z_bot = parse_well_elevations(attrib_text)
            if z_top > 0:
                best_raw = attrib_text

        if z_top == 0.0:
            p_geom = Point(pt)
            min_dist = config.SEARCH_RADIUS_WELL
            for t in all_texts:
                d = p_geom.distance(t["geom"])
                if d < min_dist:
                    zt, zb = parse_well_elevations(t["text"])
                    if zt > 0:
                        min_dist = d
                        z_top, z_bot, best_raw = zt, zb, t["text"]

        wells.append({
            "well_id": 0,
            "coord": pt,
            "source": filename[:50],
            "layer": layer[:40],
            "z_top": z_top,
            "z_bot": z_bot,
            "raw_text": best_raw[:80],
        })

    return pipes, wells
