from datetime import datetime
import shapefile

def build_kk_records(wells: list[dict], pipes: list[dict], defaults: dict, latlon_fn=None) -> list[dict]:
    """Собирает записи колодцев с привязкой входящих/исходящих труб по NODE_A/NODE_B."""
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    incoming_by_well: dict[int, list[dict]] = {}
    outgoing_by_well: dict[int, list[dict]] = {}

    for p in pipes:
        if p.get("node_a"):
            outgoing_by_well.setdefault(p["node_a"], []).append(p)
        if p.get("node_b"):
            incoming_by_well.setdefault(p["node_b"], []).append(p)

    records = []
    for idx, w in enumerate(wells, start=1):
        z_luk = float(w.get("z_top") or 0.0)
        z_lot = float(w.get("z_bot") or 0.0)
        depth = round(z_luk - z_lot, 2) if (z_luk > 0 and z_lot > 0 and z_luk >= z_lot) else 0.0

        inc = incoming_by_well.get(w["well_id"], [])
        out = outgoing_by_well.get(w["well_id"], [])

        def diam_m(pipe: dict) -> float:
            d_mm = int(pipe.get("diameter") or 0)
            return round(d_mm / 1000.0, 3) if d_mm > 0 else 0.0

        lat, lon = (latlon_fn(w["coord"][0], w["coord"][1]) if latlon_fn else (0.0, 0.0))

        rec = {
            "NAME": w.get("name") or f"К{idx}",
            "SYS_WASTE": defaults["SYSTEM_TYPE"],
            "OWNER": defaults["OWNER"],
            "INFO_SRC": defaults["INFO_SOURCE"],
            "NOTE_KK": w.get("source", "")[:80],
            "LAT": round(lat, 8),
            "LON": round(lon, 8),
            "W_DIAM_MM": int(w.get("well_diam_mm") or defaults["WELL_DIAM_MM"]),
            "W_TYPE": defaults["WELL_TYPE"],
            "W_MAT": defaults["WELL_MATERIAL"],
            "Z_LUK": round(z_luk, 4),
            "Z_LOTOK": round(z_lot, 4),
            "DEPTH_M": depth,
            "OUT_D_M": diam_m(out[0]) if out else 0.0,
            "OUT_MAT": (out[0].get("material") or "") if out else "",
            "IN1_D_M": diam_m(inc[0]) if len(inc) > 0 else 0.0,
            "IN1_MAT": (inc[0].get("material") or "") if len(inc) > 0 else "",
            "IN2_D_M": diam_m(inc[1]) if len(inc) > 1 else 0.0,
            "IN2_MAT": (inc[1].get("material") or "") if len(inc) > 1 else "",
            "IN3_D_M": diam_m(inc[2]) if len(inc) > 2 else 0.0,
            "IN3_MAT": (inc[2].get("material") or "") if len(inc) > 2 else "",
            "UPD_DATE": now_str,
            "RAW_TEXT": (w.get("raw_text") or "")[:80],
            "coord": w["coord"],
        }
        records.append(rec)
    return records


def save_kk_shp(records: list[dict], out_path: str) -> None:
    if not records:
        return
    with shapefile.Writer(out_path, shapeType=shapefile.POINT, encoding="cp1251") as w:
        # Имена полей строго <= 10 символов DBF
        w.field("NAME", "C", 20)
        w.field("SYS_WASTE", "C", 24)
        w.field("OWNER", "C", 40)
        w.field("INFO_SRC", "C", 24)
        w.field("NOTE_KK", "C", 80)
        w.field("LAT", "N", 12, 8)
        w.field("LON", "N", 12, 8)
        w.field("W_DIAM_MM", "N", 6, 0)
        w.field("W_TYPE", "C", 20)
        w.field("W_MAT", "C", 24)
        w.field("Z_LUK", "N", 10, 4)
        w.field("Z_LOTOK", "N", 10, 4)
        w.field("DEPTH_M", "N", 8, 2)
        w.field("OUT_D_M", "N", 6, 3)
        w.field("OUT_MAT", "C", 20)
        w.field("IN1_D_M", "N", 6, 3)
        w.field("IN1_MAT", "C", 20)
        w.field("IN2_D_M", "N", 6, 3)
        w.field("IN2_MAT", "C", 20)
        w.field("IN3_D_M", "N", 6, 3)
        w.field("IN3_MAT", "C", 20)
        w.field("UPD_DATE", "C", 20)
        w.field("RAW_TEXT", "C", 80)

        for r in records:
            w.point(r["coord"][0], r["coord"][1])
            w.record(
                r["NAME"], r["SYS_WASTE"], r["OWNER"], r["INFO_SRC"], r["NOTE_KK"],
                r["LAT"], r["LON"], r["W_DIAM_MM"], r["W_TYPE"], r["W_MAT"],
                r["Z_LUK"], r["Z_LOTOK"], r["DEPTH_M"],
                r["OUT_D_M"], r["OUT_MAT"],
                r["IN1_D_M"], r["IN1_MAT"],
                r["IN2_D_M"], r["IN2_MAT"],
                r["IN3_D_M"], r["IN3_MAT"],
                r["UPD_DATE"], r["RAW_TEXT"],
            )
    with open(out_path + ".cpg", "w", encoding="ascii") as f:
        f.write("cp1251")
