"""Compara duas pastas de screenshot pixel a pixel e reporta o que mudou."""
import sys, pathlib
from PIL import Image, ImageChops

a_dir, b_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
salvar = len(sys.argv) > 3
total_dif = 0
for a in sorted(a_dir.glob("*.png")):
    b = b_dir / a.name
    if not b.exists():
        print(f"  FALTA     {a.stem}"); continue
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if ia.size != ib.size:
        print(f"  TAMANHO   {a.stem}: {ia.size} -> {ib.size}"); total_dif += 1; continue
    dif = ImageChops.difference(ia, ib)
    caixa = dif.getbbox()
    if caixa is None:
        print(f"  idêntica  {a.stem}")
    else:
        px = sum(1 for p in dif.getdata() if p != (0, 0, 0))
        pct = px / (ia.size[0] * ia.size[1]) * 100
        print(f"  MUDOU     {a.stem}: {px} px ({pct:.2f}%) na região {caixa}")
        total_dif += 1
        if salvar:
            ImageChops.invert(dif.convert("L")).save(b_dir / f"_diff_{a.stem}.png")
print(f"\n  telas alteradas: {total_dif}")
