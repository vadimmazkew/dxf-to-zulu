import os
import sys
from collections import Counter, defaultdict
import ezdxf

def audit_dxf(path: str, out_txt: str = "dxf_audit.txt") -> None:
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    layer_types: dict[str, Counter] = defaultdict(Counter)
    layer_samples: dict[str, list[str]] = defaultdict(list)
    blocks = Counter()
    arc_circles = Counter()

    for e in msp:
        layer = e.dxf.layer
        etype = e.dxftype()
        layer_types[layer][etype] += 1

        if etype == "INSERT":
            blocks[(layer, e.dxf.name)] += 1
        elif etype in ("TEXT", "MTEXT") and len(layer_samples[layer]) < 5:
            try:
                txt = e.plain_text() if etype == "MTEXT" else e.dxf.text
                txt = " ".join(txt.split())
                if txt:
                    layer_samples[layer].append(txt[:60])
            except Exception:
                pass
        elif etype == "CIRCLE":
            arc_circles[layer] += 1
        elif etype == "LWPOLYLINE" and e.closed:
            # Проверка, не нарисован ли колодец замкнутой полилинией с дугами (bulge)
            pts = list(e.get_points("xyb"))
            if any(abs(p[2]) > 0.2 for p in pts) and len(pts) <= 6:
                arc_circles[f"{layer} [poly-circle]"] += 1

    lines = [f"Файл: {os.path.basename(path)}", ""]
    lines.append("=== СЛОИ И ТИПЫ ПРИМИТИВОВ ===")
    for layer in sorted(layer_types):
        cnt = ", ".join(f"{k}:{v}" for k, v in layer_types[layer].most_common())
        lines.append(f"- {layer} -> {cnt}")
        if layer_samples[layer]:
            lines.append(f"    тексты: {' | '.join(layer_samples[layer])}")

    lines.append("\n=== БЛОКИ INSERT (слой, имя блока: кол-во) ===")
    for (layer, bname), count in blocks.most_common(40):
        lines.append(f"- [{layer}] {bname}: {count}")

    lines.append("\n=== КРУГЛЫЕ ОБЪЕКТЫ (возможные колодцы) ===")
    for layer, count in arc_circles.most_common(30):
        lines.append(f"- {layer}: {count}")

    report = "\n".join(lines)
    print(report)
    with open(out_txt, "w", encoding="utf-8") as f:
        f.write(report + "\n")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Использование: python inspect_dxf.py путь_к_файлу.dxf")
    else:
        audit_dxf(sys.argv[1])
