import os
import re
import ezdxf
from shapely.geometry import LineString, Point

from config import (
    MATERIAL_MAP,
    MIN_PIPE_LENGTH,
    SEARCH_RADIUS_PIPE,
    SEARCH_RADIUS_WELL,
)


def match_layer(layer_name: str, patterns: list[str]) -> bool:
    name = layer_name.lower().strip()
    return any(re.search(p, name) for p in patterns)


def parse_pipe_text(text: str) -> tuple[str, int]:
    """Извлекает материал и диаметр из строки вида 'ст. 150', 'ПЭ Ø110', 'd=200 чуг'."""
    clean = text.replace("\n", " ").strip()
    material = ""
    diameter = 0

    for pattern, norm_name in MATERIAL_MAP.items():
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


def extract_network_from_dxf(
    dxf_path: str, layer_patterns: list[str]
) -> tuple[list[dict], list[dict]]:
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    filename = os.path.basename(dxf_path)

    all_texts = extract_texts(msp)
    pipes = []
    wells = []

    # 1. Трубы
    for e in msp.query("LINE LWPOLYLINE POLYLINE"):
        layer = e.dxf.layer
        if not match_layer(layer, layer_patterns):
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
        if line.length < MIN_PIPE_LENGTH:
            continue

        best_mat, best_diam, best_raw = "", 0, ""
        min_dist = SEARCH_RADIUS_PIPE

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

    # 2. Колодцы
    for e in msp.query("INSERT CIRCLE POINT"):
        layer = e.dxf.layer
        if not match_layer(layer, layer_patterns):
            continue

        if e.dxftype() == "INSERT":
            pt = (float(e.dxf.insert.x), float(e.dxf.insert.y))
            attrib_text = _extract_insert_attrib_text(e)
        elif e.dxftype() == "CIRCLE":
            pt = (float(e.dxf.center.x), float(e.dxf.center.y))
            attrib_text = ""
        else:
            pt = (float(e.dxf.location.x), float(e.dxf.location.y))
            attrib_text = ""

        z_top, z_bot, best_raw = 0.0, 0.0, ""
        if attrib_text:
            z_top, z_bot = parse_well_elevations(attrib_text)
            if z_top > 0:
                best_raw = attrib_text

        if z_top == 0.0:
            p_geom = Point(pt)
            min_dist = SEARCH_RADIUS_WELL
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
