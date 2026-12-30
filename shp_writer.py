import os
import shapefile


def save_pipes_shp(pipes: list[dict], out_path: str) -> None:
    if not pipes:
        return
    with shapefile.Writer(out_path, shapeType=shapefile.POLYLINE, encoding="cp1251") as w:
        w.field("SOURCE", "C", 50)
        w.field("LAYER", "C", 40)
        w.field("MATERIAL", "C", 20)
        w.field("DIAMETER", "N", 6, 0)
        w.field("LENGTH_M", "N", 10, 2)
        w.field("NODE_A", "N", 8, 0)
        w.field("NODE_B", "N", 8, 0)
        w.field("SNAPPED", "C", 16)
        w.field("RAW_TEXT", "C", 80)

        for p in pipes:
            w.line([p["coords"]])
            w.record(
                p["source"],
                p["layer"],
                p["material"],
                p["diameter"],
                p["length"],
                p["node_a"],
                p["node_b"],
                p["snapped"],
                p["raw_text"],
            )
    with open(out_path + ".cpg", "w", encoding="ascii") as f:
        f.write("cp1251")


def save_wells_shp(wells: list[dict], out_path: str) -> None:
    if not wells:
        return
    with shapefile.Writer(out_path, shapeType=shapefile.POINT, encoding="cp1251") as w:
        w.field("WELL_ID", "N", 8, 0)
        w.field("SOURCE", "C", 50)
        w.field("LAYER", "C", 40)
        w.field("Z_LUK", "N", 8, 2)
        w.field("Z_LOTOK", "N", 8, 2)
        w.field("RAW_TEXT", "C", 80)

        for well in wells:
            w.point(well["coord"][0], well["coord"][1])
            w.record(
                well["well_id"],
                well["source"],
                well["layer"],
                well["z_top"],
                well["z_bot"],
                well["raw_text"],
            )
    with open(out_path + ".cpg", "w", encoding="ascii") as f:
        f.write("cp1251")


def save_report(file_count: int, report_data: dict[str, dict], out_dir: str) -> None:
    lines = [
        "### Отчёт конвертации DXF в SHP (ZuluGIS)",
        "",
        f"Обработано DXF-файлов: **{file_count}**",
        "",
        "| Сеть | Колодцев (слито дублей) | Участков было / стало | К колодцам | Разрезок по колодцам | Т-сшивок / разрезок | Висячих концов |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for title, s in report_data.items():
        lines.append(
            f"| {title} | {s['wells_total']} ({s['wells_merged']}) "
            f"| {s['pipes_input']} / {s['pipes_output']} "
            f"| {s['snapped_to_wells']} | {s['split_by_wells']} "
            f"| {s['t_junction_snaps']} / {s['t_junction_splits']} "
            f"| {s['open_ends']} |"
        )
    lines.append("")
    lines.append("Метки в поле `SNAPPED`: `W` — конец притянут к колодцу, `SW` — разрезка колодцем, `T` — Т-сшивка, `ST` — разрезка врезкой.")

    report_path = os.path.join(out_dir, "report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
