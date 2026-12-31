"""Scarica il grafico ECMWF dei regimi euroatlantici e ne ricava le percentuali.

Uso:  leggi_regimi.py regimi.json            scarica l'ultima corsa
      leggi_regimi.py regimi.json file.png AAAA-MM-GG   legge un file locale (prova)

Fonte: (c) ECMWF, licenza CC BY 4.0. Se il sito risponde con un controllo
anti-bot lo script si ferma: non va aggirato.
"""
import colorsys, io, json, os, re, sys, urllib.request
from collections import Counter
from datetime import date, timedelta
from PIL import Image

API = 'https://charts.ecmwf.int/opencharts-api/v1/products/extended-regime-probabilities/'
NOMI = ['naop', 'block', 'naom', 'atr', 'none']   # dal basso verso l'alto
GIORNI = 45


def scarica(url):
    r = urllib.request.Request(url, headers={'User-Agent': 'spaghi-850 (github.com/manu-bit-cdm/spaghi-850)'})
    with urllib.request.urlopen(r, timeout=60) as f:
        return f.headers.get('Content-Type', ''), f.read()


def colore(p):
    h, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in p])
    h *= 360
    if s < .12:
        return 'none' if .5 < v < .8 else None
    if s < .45:
        return None
    for nome, a, b in (('naom', 80, 140), ('naop', 225, 250), ('atr', 255, 290)):
        if a < h < b:
            return nome
    return 'block' if h < 15 or h > 345 else None


def cornice(im):
    """Bordi del riquadro: le righe e colonne scure più lunghe."""
    g = im.convert('L'); W, H = g.size; px = g.load()
    righe = [y for y in range(H) if sum(px[x, y] < 130 for x in range(0, W, 2)) > W / 2 * .8]
    if not righe:
        sys.exit('Cornice non trovata: la grafica ECMWF è cambiata?')
    def gruppi(v):
        out = [[v[0]]]
        for a in v[1:]:
            out[-1].append(a) if a - out[-1][-1] <= 2 else out.append([a])
        return [sum(q) / len(q) for q in out]
    r = gruppi(righe); alto, basso = r[0], r[-1]
    if basso - alto < H * .3:
        sys.exit('Cornice non valida: la grafica ECMWF è cambiata?')
    m = [x for x in range(W) if sum(px[x, y] < 130 for y in range(int(alto), int(basso))) > (basso - alto) * .9]
    c = gruppi(m)
    return c[0], c[-1], alto, basso


def leggi(im, base):
    x0, x1, y100, ym10 = cornice(im)           # asse verticale da 100 a -10
    y0 = y100 + (ym10 - y100) * 100 / 110
    passo = (x1 - x0) / GIORNI
    out = []
    for i in range(1, GIORNI + 1):
        cx = x0 + i * passo - (passo * .22 if i == GIORNI else 0)
        larg = passo * (.12 if i == GIORNI else .25)
        xs = [round(cx + larg * k) for k in (-1, -.5, 0, .5, 1)]
        def riga(y):
            return Counter(colore(im.getpixel((x, round(y)))) for x in xs).most_common(1)[0][0]
        n = 1000
        col = [riga(y0 + (y100 - y0) * (k + .5) / n) for k in range(n)]
        c = Counter(col)
        primo = next((k for k in range(n) if col[k]), 0)   # la linea dello zero copre la base
        c[col[primo]] += primo if primo < n * .02 else 0
        if c[None] > n * .06:
            sys.exit(f'Barra {i} illeggibile ({c}): la grafica ECMWF è cambiata?')
        v = [round(c[k] / n * 100) for k in NOMI[:4]]
        # riga tratteggiata sotto lo zero: regime della media degli scenari
        m = Counter(colore(im.getpixel((x, y))) for x in range(min(xs), max(xs) + 1)
                    for y in range(round(y0 + (ym10 - y0) * .1), round(y0 + (ym10 - y0) * .45)))
        m.pop(None, None)
        out.append([(base + timedelta(i)).isoformat(), *v, 100 - sum(v),
                    NOMI.index(m.most_common(1)[0][0]) if m else 4])
    return out


def main():
    dest = sys.argv[1]
    if len(sys.argv) > 2:
        im = Image.open(sys.argv[2]); base = date.fromisoformat(sys.argv[3])
    else:
        tipo, corpo = scarica(API)
        try:
            meta = json.loads(corpo)
        except ValueError:
            sys.exit(f'ECMWF non ha risposto con i dati ({tipo}): possibile controllo anti-bot. Mi fermo.')
        print(json.dumps(meta)[:3000])
        url = meta['data']['link']['href']
        tipo, corpo = scarica(url)
        if not tipo.startswith('image/'):
            sys.exit(f'Al posto del grafico è arrivato {tipo}: possibile controllo anti-bot. Mi fermo.')
        im = Image.open(io.BytesIO(corpo))
        s = re.search(r'/(\d{4})(\d\d)(\d\d)\d{6}-', url)
        base = date(*map(int, s.groups()))     # giorno di creazione = giorno della corsa
    giorni = leggi(im.convert('RGB'), base)
    vecchie = json.load(open(dest))['corse'] if os.path.exists(dest) else []
    corse = [{'corsa': base.isoformat(), 'giorni': giorni}] + [c for c in vecchie if c['corsa'] != base.isoformat()]
    json.dump({'fonte': 'ECMWF, CC BY 4.0', 'ordine': NOMI, 'corse': corse[:14]},
              open(dest, 'w'), separators=(',', ':'))
    print('Corsa', base, 'letta:', len(giorni), 'giorni')


if __name__ == '__main__':
    main()
