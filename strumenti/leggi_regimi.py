"""Scarica i grafici ECMWF dei regimi euroatlantici e ne ricava le percentuali.

Uso:  leggi_regimi.py regimi.json            ultima corsa, più quelle che mancano fra le 13 prima
      leggi_regimi.py regimi.json file.png AAAA-MM-GG   legge un file locale (prova)

Gira ogni giorno con .github/workflows/regimi.yml; i dati vanno nel ramo dati-regimi.
Fonte: (c) ECMWF, licenza CC BY 4.0. Se il sito risponde con un controllo
anti-bot lo script si ferma: non va aggirato.
"""
import colorsys, io, json, os, re, sys, time, urllib.request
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
        col[:8] = [col[8]] * 8     # alla base si sovrappongono linea dello zero e riga tratteggiata
        for k in range(1, n):      # il viola sta sopra il rosso e il verde: più in basso è solo una sfumatura blu-rosso
            if col[k] == 'atr' and any(q in ('block', 'naom') for q in col[k:]):
                col[k] = col[k - 1]
        c = Counter(col)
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


def giorno_corsa(im, stima):
    """La data esatta: le domeniche sull'asse sono in rosso, quindi si ricava il giorno della settimana."""
    x0, x1, y100, ym10 = cornice(im)
    passo = (x1 - x0) / GIORNI
    c = Counter()
    for y in range(round(ym10 + 8), round(ym10 + (ym10 - y100) * .045)):
        for x in range(round(x0 - passo), min(im.size[0], round(x1 + passo))):
            if colore(im.getpixel((x, y))) == 'block':
                c[round((x - x0) / passo / 2) * 2] += 1      # un'etichetta ogni 2 giorni
    voti = Counter()
    for o, k in c.items():
        voti[(6 - o) % 7] += k              # lunedì = 0, domenica = 6
    if not voti:
        sys.exit('Domeniche non trovate sull\'asse: la grafica ECMWF è cambiata?')
    g = voti.most_common(1)[0][0]
    return min((stima + timedelta(d) for d in range(-3, 4) if (stima + timedelta(d)).weekday() == g),
               key=lambda d: abs((d - stima).days))


def prendi(quale):
    tipo, corpo = scarica(API + '?forecast_from=' + quale)
    try:
        url = json.loads(corpo)['data']['link']['href']
    except (ValueError, KeyError):
        raise RuntimeError(f'ECMWF non ha risposto con i dati ({tipo}): possibile controllo anti-bot')
    tipo, corpo = scarica(url)
    if not tipo.startswith('image/'):
        raise RuntimeError(f'Al posto del grafico è arrivato {tipo}: possibile controllo anti-bot')
    return url, Image.open(io.BytesIO(corpo)).convert('RGB')


def main():
    dest = sys.argv[1]
    corse = {c['corsa']: c['giorni'] for c in json.load(open(dest))['corse']} if os.path.exists(dest) else {}
    if len(sys.argv) > 2:
        im = Image.open(sys.argv[2]).convert('RGB')
        base = giorno_corsa(im, date.fromisoformat(sys.argv[3]))
        corse[base.isoformat()] = leggi(im, base)
        print('Corsa', base)
    else:
        url, im = prendi('latest')
        ultima = giorno_corsa(im, date(*map(int, re.search(r'/(\d{4})(\d\d)(\d\d)\d{6}-', url).groups())))
        corse[ultima.isoformat()] = leggi(im, ultima)
        print('Ultima corsa', ultima)
        for k in range(1, 14):
            stima = ultima - timedelta(k)
            if stima.isoformat() in corse:
                continue
            time.sleep(2)
            try:                                # una corsa vecchia che manca non deve bloccare quella nuova
                _, im = prendi(f'latest_{k}')
                d = giorno_corsa(im, stima)
                corse[d.isoformat()] = leggi(im, d)
                print('Corsa passata', k, d, '' if d == stima else f'(attesa {stima})')
            except (Exception, SystemExit) as e:
                print('Corsa passata', k, 'saltata:', e)
    json.dump({'fonte': 'ECMWF, CC BY 4.0', 'ordine': NOMI,
               'corse': [{'corsa': c, 'giorni': corse[c]} for c in sorted(corse, reverse=True)[:14]]},
              open(dest, 'w'), separators=(',', ':'))


if __name__ == '__main__':
    main()
