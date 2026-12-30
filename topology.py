import math
from shapely.geometry import LineString, Point
from shapely.ops import substring

from config import (
    MIN_PIPE_LENGTH,
    MIN_SPLIT_GAP,
    SNAP_TO_PIPE_TOL,
    SNAP_TO_WELL_TOL,
    SPLIT_AT_WELL_TOL,
    WELL_DEDUP_TOL,
)


def _clean_coords(
    coords: list[tuple[float, float]], eps: float = 1e-6
) -> list[tuple[float, float]]:
    if not coords:
        return []
    out = [coords[0]]
    for pt in coords[1:]:
        if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > eps:
            out.append(pt)
    return out


def _add_flag(pipe: dict, flag: str) -> None:
    existing = [f for f in pipe.get("snapped", "").split(",") if f]
    if flag not in existing:
        existing.append(flag)
    pipe["snapped"] = ",".join(existing)[:16]


def deduplicate_wells(wells: list[dict], tol: float) -> tuple[list[dict], int]:
    unique: list[dict] = []
    merged = 0

    for w in wells:
        wx, wy = w["coord"]
        found = None
        for u in unique:
            ux, uy = u["coord"]
            if abs(wx - ux) <= tol and abs(wy - uy) <= tol:
                if math.hypot(wx - ux, wy - uy) <= tol:
                    found = u
                    break
        if found is None:
            unique.append(dict(w))
        else:
            merged += 1
            if found["z_top"] == 0.0 and w["z_top"] > 0.0:
                found["z_top"] = w["z_top"]
                found["z_bot"] = w["z_bot"]
                found["raw_text"] = w["raw_text"]

    for idx, u in enumerate(unique, start=1):
        u["well_id"] = idx

    return unique, merged


def _find_nearest_well(
    pt: tuple[float, float], wells: list[dict], tol: float
) -> tuple[dict | None, float]:
    px, py = pt
    best_well = None
    best_d = tol

    for w in wells:
        wx, wy = w["coord"]
        if abs(wx - px) > best_d or abs(wy - py) > best_d:
            continue
        d = math.hypot(wx - px, wy - py)
        if d < best_d or (d == best_d and best_well is None):
            best_d = d
            best_well = w

    return best_well, best_d


def snap_pipe_ends_to_wells(
    pipes: list[dict], wells: list[dict], snap_tol: float, min_pipe_len: float
) -> tuple[list[dict], int]:
    snapped_count = 0
    result = []

    for p in pipes:
        coords = list(p["coords"])
        w_start, d_start = _find_nearest_well(coords[0], wells, snap_tol)
        w_end, d_end = _find_nearest_well(coords[-1], wells, snap_tol)

        # Короткий отрезок не схлопываем в один и тот же колодец
        if w_start is not None and w_end is not None and w_start["well_id"] == w_end["well_id"]:
            if d_start <= d_end:
                w_end = None
            else:
                w_start = None

        pipe_copy = dict(p)
        if w_start is not None:
            if d_start > 1e-4:
                snapped_count += 1
                _add_flag(pipe_copy, "W")
            coords[0] = w_start["coord"]
            pipe_copy["node_a"] = w_start["well_id"]

        if w_end is not None:
            if d_end > 1e-4:
                snapped_count += 1
                _add_flag(pipe_copy, "W")
            coords[-1] = w_end["coord"]
            pipe_copy["node_b"] = w_end["well_id"]

        coords = _clean_coords(coords)
        if len(coords) < 2:
            continue

        line = LineString(coords)
        if line.length < min_pipe_len:
            continue

        pipe_copy["coords"] = coords
        pipe_copy["length"] = round(line.length, 2)
        result.append(pipe_copy)

    return result, snapped_count


def _filter_split_nodes(
    raw_splits: list[tuple[float, int, tuple[float, float], float]],
    min_gap: float,
) -> list[tuple[float, int, tuple[float, float]]]:
    """Сортирует точки разрезки вдоль линии и убирает слишком близкие."""
    if not raw_splits:
        return []

    raw_splits.sort(key=lambda item: item[0])
    filtered: list[tuple[float, int, tuple[float, float], float]] = []

    for item in raw_splits:
        if not filtered or item[0] - filtered[-1][0] >= min_gap:
            filtered.append(item)
        elif item[3] < filtered[-1][3]:
            filtered[-1] = item

    return [(p, wid, c) for p, wid, c, _ in filtered]


def split_pipes_at_wells(
    pipes: list[dict],
    wells: list[dict],
    split_tol: float,
    min_split_gap: float,
    min_pipe_len: float,
) -> tuple[list[dict], int]:
    result = []
    split_count = 0

    for p in pipes:
        line = LineString(p["coords"])
        minx, miny, maxx, maxy = line.bounds
        raw_splits = []

        for w in wells:
            wid = w["well_id"]
            if wid in (p["node_a"], p["node_b"]):
                continue
            wx, wy = w["coord"]
            if (
                wx < minx - split_tol
                or wx > maxx + split_tol
                or wy < miny - split_tol
                or wy > maxy + split_tol
            ):
                continue
            pt = Point(wx, wy)
            dist = line.distance(pt)
            if dist <= split_tol:
                proj = line.project(pt)
                if min_split_gap < proj < line.length - min_split_gap:
                    raw_splits.append((proj, wid, w["coord"], dist))

        nodes_mid = _filter_split_nodes(raw_splits, min_split_gap)
        if not nodes_mid:
            result.append(p)
            continue

        split_count += len(nodes_mid)
        nodes = (
            [(0.0, p["node_a"], p["coords"][0])]
            + nodes_mid
            + [(line.length, p["node_b"], p["coords"][-1])]
        )

        for i in range(len(nodes) - 1):
            d0, id0, c0 = nodes[i]
            d1, id1, c1 = nodes[i + 1]
            if d1 - d0 < min_pipe_len:
                continue

            seg = substring(line, d0, d1)
            if not isinstance(seg, LineString):
                continue

            seg_coords = [(float(x), float(y)) for x, y in seg.coords]
            if len(seg_coords) < 2:
                continue
            if id0 != 0:
                seg_coords[0] = c0
            if id1 != 0:
                seg_coords[-1] = c1

            seg_coords = _clean_coords(seg_coords)
            if len(seg_coords) < 2:
                continue
            seg_line = LineString(seg_coords)
            if seg_line.length < min_pipe_len:
                continue

            seg_pipe = dict(p)
            seg_pipe["coords"] = seg_coords
            seg_pipe["node_a"] = id0
            seg_pipe["node_b"] = id1
            seg_pipe["length"] = round(seg_line.length, 2)
            _add_flag(seg_pipe, "SW")
            result.append(seg_pipe)

    return result, split_count


def snap_and_split_t_junctions(
    pipes: list[dict],
    snap_tol: float,
    min_split_gap: float,
    min_pipe_len: float,
) -> tuple[list[dict], int, int]:
    """Сшивает свободные концы (без колодца) с ближайшими трубами."""
    pipe_lines = [LineString(p["coords"]) for p in pipes]
    pipe_bounds = [ln.bounds for ln in pipe_lines]

    end_updates: dict[tuple[int, int], tuple[float, float]] = {}
    moved_ends: set[tuple[int, int]] = set()
    anchored_ends: set[tuple[int, int]] = set()
    tee_splits: dict[int, list[tuple[float, float]]] = {}
    t_snaps = 0

    for i, p in enumerate(pipes):
        for end_idx, node_key in ((0, "node_a"), (-1, "node_b")):
            if p[node_key] != 0:
                continue
            if (i, end_idx) in anchored_ends:
                continue

            px, py = p["coords"][end_idx]
            pt = Point(px, py)
            best_j = -1
            best_d = snap_tol

            for j, ln in enumerate(pipe_lines):
                if j == i:
                    continue
                minx, miny, maxx, maxy = pipe_bounds[j]
                if (
                    px < minx - best_d
                    or px > maxx + best_d
                    or py < miny - best_d
                    or py > maxy + best_d
                ):
                    continue
                d = ln.distance(pt)
                if d < best_d:
                    best_d = d
                    best_j = j

            # Уже соприкасается с другой трубой или далеко
            if best_j == -1 or best_d <= 1e-4:
                continue

            target_line = pipe_lines[best_j]
            proj = target_line.project(pt)

            if proj <= min_split_gap:
                target_key = (best_j, 0)
                if target_key in moved_ends:
                    snap_coord = end_updates[target_key]
                else:
                    snap_coord = pipes[best_j]["coords"][0]
                    anchored_ends.add(target_key)
            elif proj >= target_line.length - min_split_gap:
                target_key = (best_j, -1)
                if target_key in moved_ends:
                    snap_coord = end_updates[target_key]
                else:
                    snap_coord = pipes[best_j]["coords"][-1]
                    anchored_ends.add(target_key)
            else:
                snap_pt = target_line.interpolate(proj)
                snap_coord = (float(snap_pt.x), float(snap_pt.y))
                tee_splits.setdefault(best_j, []).append(snap_coord)

            end_updates[(i, end_idx)] = snap_coord
            moved_ends.add((i, end_idx))
            t_snaps += 1

    # Применяем сдвиги концов
    for (i, end_idx), coord in end_updates.items():
        new_coords = list(pipes[i]["coords"])
        new_coords[end_idx] = coord
        cleaned = _clean_coords(new_coords)
        if len(cleaned) >= 2 and LineString(cleaned).length >= min_pipe_len:
            pipes[i]["coords"] = cleaned
            pipes[i]["length"] = round(LineString(cleaned).length, 2)
            _add_flag(pipes[i], "T")

    # Применяем Т-образные разрезки на пересчитанных линиях
    result = []
    t_splits = 0
    for j, p in enumerate(pipes):
        pts = tee_splits.get(j)
        if not pts:
            result.append(p)
            continue

        line = LineString(p["coords"])
        raw_splits = []
        for coord in pts:
            pt = Point(coord)
            proj = line.project(pt)
            if min_split_gap < proj < line.length - min_split_gap:
                raw_splits.append((proj, 0, coord, line.distance(pt)))

        nodes_mid = _filter_split_nodes(raw_splits, min_split_gap)
        if not nodes_mid:
            result.append(p)
            continue

        t_splits += len(nodes_mid)
        nodes = (
            [(0.0, p["node_a"], p["coords"][0])]
            + nodes_mid
            + [(line.length, p["node_b"], p["coords"][-1])]
        )

        for k in range(len(nodes) - 1):
            d0, id0, c0 = nodes[k]
            d1, id1, c1 = nodes[k + 1]
            if d1 - d0 < min_pipe_len:
                continue

            seg = substring(line, d0, d1)
            if not isinstance(seg, LineString):
                continue

            seg_coords = [(float(x), float(y)) for x, y in seg.coords]
            if len(seg_coords) < 2:
                continue
            seg_coords[0] = c0
            seg_coords[-1] = c1
            seg_coords = _clean_coords(seg_coords)
            if len(seg_coords) < 2:
                continue

            seg_line = LineString(seg_coords)
            if seg_line.length < min_pipe_len:
                continue

            seg_pipe = dict(p)
            seg_pipe["coords"] = seg_coords
            seg_pipe["node_a"] = id0
            seg_pipe["node_b"] = id1
            seg_pipe["length"] = round(seg_line.length, 2)
            _add_flag(seg_pipe, "ST")
            result.append(seg_pipe)

    return result, t_snaps, t_splits


def count_open_ends(pipes: list[dict], touch_tol: float = 1e-3) -> int:
    pipe_lines = [LineString(p["coords"]) for p in pipes]
    pipe_bounds = [ln.bounds for ln in pipe_lines]
    open_ends = 0

    for i, p in enumerate(pipes):
        for end_idx, node_key in ((0, "node_a"), (-1, "node_b")):
            if p[node_key] != 0:
                continue
            px, py = p["coords"][end_idx]
            pt = Point(px, py)
            connected = False
            for j, ln in enumerate(pipe_lines):
                if j == i:
                    continue
                minx, miny, maxx, maxy = pipe_bounds[j]
                if (
                    px < minx - touch_tol
                    or px > maxx + touch_tol
                    or py < miny - touch_tol
                    or py > maxy + touch_tol
                ):
                    continue
                if ln.distance(pt) <= touch_tol:
                    connected = True
                    break
            if not connected:
                open_ends += 1

    return open_ends


def build_topology(
    pipes: list[dict], wells: list[dict]
) -> tuple[list[dict], list[dict], dict]:
    clean_wells, dedup_wells = deduplicate_wells(wells, WELL_DEDUP_TOL)
    pipes_step1, snapped_to_wells = snap_pipe_ends_to_wells(
        pipes, clean_wells, SNAP_TO_WELL_TOL, MIN_PIPE_LENGTH
    )
    pipes_step2, split_by_wells = split_pipes_at_wells(
        pipes_step1, clean_wells, SPLIT_AT_WELL_TOL, MIN_SPLIT_GAP, MIN_PIPE_LENGTH
    )
    pipes_final, t_snaps, t_splits = snap_and_split_t_junctions(
        pipes_step2, SNAP_TO_PIPE_TOL, MIN_SPLIT_GAP, MIN_PIPE_LENGTH
    )
    open_ends = count_open_ends(pipes_final)

    stats = {
        "wells_total": len(clean_wells),
        "wells_merged": dedup_wells,
        "pipes_input": len(pipes),
        "pipes_output": len(pipes_final),
        "snapped_to_wells": snapped_to_wells,
        "split_by_wells": split_by_wells,
        "t_junction_snaps": t_snaps,
        "t_junction_splits": t_splits,
        "open_ends": open_ends,
    }
    return pipes_final, clean_wells, stats
