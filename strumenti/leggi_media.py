#!/usr/bin/env python3
"""Legge la linea "LT MEAN 1991-2020" da uno screenshot del grafico 850 hPa di Wetterzentrale
e aggiunge a CLIMA850_6H (index.html) i giorni che mancano. I valori già presenti non cambiano mai.

uso: python3 strumenti/leggi_media.py immagine --init 2026-12-26T00 --alto 10 --basso -10 [--utc 1] [--scrivi]
  --init   corsa scritta nel grafico (Init), in UTC
  --alto / --basso   etichette in cima e in fondo all'asse delle temperature
  --utc    scarto dell'asse dei tempi ("Local time (UTC+1)" = 1, d'estate 2)
"""
import argparse, datetime as dt, re, sys
from pathlib import Path
import numpy as np
from PIL import Image

p = argparse.ArgumentParser()
p.add_argument("img"); p.add_argument("--init", required=True)
p.add_argument("--alto", type=float, required=True); p.add_argument("--basso", type=float, required=True)
p.add_argument("--utc", type=int, default=1); p.add_argument("--scrivi", action="store_true")
o = p.parse_args()
html = Path(__file__).resolve().parent.parent / "index.html"
stop = lambda m: sys.exit("NIENTE SALVATO: " + m)

a = np.asarray(Image.open(o.img).convert("RGB")).astype(int); g = a.mean(2); H, W = g.shape
# cornice del grafico: righe e colonne chiare quasi continue, dentro la parte nera
def runs(ok):
    out, s = [], None
    for i, v in enumerate(list(ok) + [False]):
        if v and s is None: s = i
        if not v and s is not None: out.append((s + i - 1) / 2); s = None
    return out
x1 = int(W * .3); part = g[:, x1:int(W * .97)]
nero = (part < 60).mean(1) > .3
righe = [r for r in runs((part > 130).mean(1) > .85) if nero[max(0, int(r) - 4)] and nero[min(H - 1, int(r) + 4)]]
if len(righe) < 2: stop("non trovo la cornice del grafico")
larga = lambda v: max(zip(v, v[1:]), key=lambda c: c[1] - c[0])      # i due bordi più lontani fra loro
top, bot = larga(righe)
t0, b0 = int(top) + 3, int(bot) - 2
cols = runs((g[t0:b0] > 130).mean(0) > .85)
cols = [c for c in cols if c > W * .2]
if len(cols) < 2: stop("non trovo i bordi laterali del grafico")
sx, dx = larga(cols)
grado = (bot - top) / (o.alto - o.basso)
# mezzanotti: pettine di righe tratteggiate, cerco passo e origine che danno più luce
luce = np.clip(g[t0:b0], 0, 110).mean(0); luce = luce - np.convolve(luce, np.ones(9) / 9, "same")
init = dt.datetime.fromisoformat(o.init + ":00" if len(o.init) == 13 else o.init)
primo = init + dt.timedelta(hours=6 + o.utc)
mezz = dt.datetime.combine(primo.date() + dt.timedelta(days=1), dt.time())
best = (-1, 0, 0)
for px in np.arange((dx - sx) / 17.5, (dx - sx) / 14, .05):
    base = sx + (mezz - primo).total_seconds() / 86400 * px
    for x0 in np.arange(base, base + px * .35, .5):
        xs = np.round(np.arange(x0, dx - 4, px)).astype(int)
        s = np.maximum(luce[xs], np.maximum(luce[xs - 1], luce[xs + 1])).mean()
        if s > best[0]: best = (s, px, x0)
_, px, x0 = best
R, G, B = a[..., 0], a[..., 1], a[..., 2]; rosso = (R > 170) & (np.maximum(G, B) < 125)
src = html.read_text(encoding="utf-8")
i0 = src.index("const CLIMA850_6H={"); i1 = src.index("\n};", i0); blocco = src[i0:i1]
tab = {k: [None if v.strip() == "null" else float(v) for v in r.split(",")] for k, r in re.findall(r"'(\d\d-\d\d)':\[([^\]]+)\]", blocco)}
slot = lambda t: ((t - dt.timedelta(hours=o.utc - 1)).strftime("%m-%d"), ((t - dt.timedelta(hours=o.utc - 1)).hour - 1) // 6)
nuovi, prev = {}, None
for k in range(70):
    t = primo + dt.timedelta(hours=6 * k); x = x0 + px * (t - mezz).total_seconds() / 86400
    if x > dx - 6: break
    if prev is None:                                    # si parte dal valore già noto, se c'è
        d, i = slot(t); v = tab.get(d, [None] * 4)[i]; prev = top + (o.alto - (v if v is not None else 0)) * grado
    ys = []
    for xi in (int(round(x)) - 1, int(round(x)), int(round(x)) + 1):
        y = np.arange(t0, b0); ys += list(y[rosso[t0:b0, xi] & (np.abs(y - prev) < grado * 1.4)])
    if not ys: continue
    prev = float(np.mean(ys)); d, i = slot(t)
    nuovi.setdefault(d, [None] * 4)[i] = round(o.alto - (prev - top) / grado, 1) + 0.0
diff = [(d, i, nuovi[d][i] - tab[d][i]) for d in nuovi if d in tab for i in range(4) if nuovi[d][i] is not None and tab[d][i] is not None]
if len(diff) < 12: stop(f"solo {len(diff)} valori in comune con quelli già salvati, troppo pochi per controllare")
e = np.abs([x[2] for x in diff]); print(f"controllo: {len(diff)} valori in comune, differenza media {e.mean():.2f}°, massima {e.max():.2f}°")
if e.mean() > .15 or e.max() > .5: stop("la lettura non torna con i valori già salvati")
agg = []
for d, r in nuovi.items():
    old = tab.get(d)
    if old is None: tab[d] = r; agg.append(d)
    else:
        m = [n if v is None else v for v, n in zip(old, r)]
        if m != old: tab[d] = m; agg.append(d)
print("giorni nuovi o completati:", ", ".join(agg) or "nessuno")
for d in agg: print("  ", d, tab[d])
if agg and o.scrivi:
    f = lambda v: "null" if v is None else f"{v:.1f}"
    righe = "".join(f"\n  '{d}':[{','.join(map(f, v))}]," for d, v in tab.items())
    html.write_text(src[:i0] + "const CLIMA850_6H={" + righe + src[i1:], encoding="utf-8"); print("index.html aggiornato")
