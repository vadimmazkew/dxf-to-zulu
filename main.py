import os
from config import (
    INPUT_DIR,
    OUTPUT_DIR,
    SEWER_LAYER_PATTERNS,
    WATER_LAYER_PATTERNS,
)
from dxf_parser import extract_network_from_dxf
from shp_writer import save_pipes_shp, save_report, save_wells_shp
from topology import build_topology


def find_dxf_files(folder: str) -> list[str]:
    if not os.path.isdir(folder):
        return []
    files = []
    for root, _, names in os.walk(folder):
        for name in sorted(names):
            if name.lower().endswith(".dxf"):
                files.append(os.path.join(root, name))
    return files


def main() -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    dxf_files = find_dxf_files(INPUT_DIR)

    if not dxf_files:
        msg = f"DXF-файлы не найдены в папке `{INPUT_DIR}`."
        print(msg)
        with open(os.path.join(OUTPUT_DIR, "report.md"), "w", encoding="utf-8") as f:
            f.write(msg + "\n")
        return

    w_pipes_raw, w_wells_raw = [], []
    s_pipes_raw, s_wells_raw = [], []

    for path in dxf_files:
        print(f"Чтение: {os.path.relpath(path, INPUT_DIR)}")
        try:
            wp, ww = extract_network_from_dxf(path, WATER_LAYER_PATTERNS)
            sp, sw = extract_network_from_dxf(path, SEWER_LAYER_PATTERNS)
            w_pipes_raw.extend(wp)
            w_wells_raw.extend(ww)
            s_pipes_raw.extend(sp)
            s_wells_raw.extend(sw)
        except Exception as exc:
            print(f"  Ошибка в {path}: {exc}")

    w_pipes, w_wells, w_stats = build_topology(w_pipes_raw, w_wells_raw)
    s_pipes, s_wells, s_stats = build_topology(s_pipes_raw, s_wells_raw)

    save_pipes_shp(w_pipes, os.path.join(OUTPUT_DIR, "water_pipes"))
    save_wells_shp(w_wells, os.path.join(OUTPUT_DIR, "water_wells"))
    save_pipes_shp(s_pipes, os.path.join(OUTPUT_DIR, "sewer_pipes"))
    save_wells_shp(s_wells, os.path.join(OUTPUT_DIR, "sewer_wells"))

    save_report(
        len(dxf_files),
        {"Водопровод": w_stats, "Канализация": s_stats},
        OUTPUT_DIR,
    )

    print(f"\nГотово. Файлы сохранены в {OUTPUT_DIR}/")
    print(f"Водопровод: {w_stats}")
    print(f"Канализация: {s_stats}")


if __name__ == "__main__":
    main()
