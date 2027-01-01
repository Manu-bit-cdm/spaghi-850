"""Pioggia caduta contro pioggia prevista il giorno prima, stazione per stazione (lo lancia .github/workflows/verifiche.yml).

Uso: python strumenti/verifiche.py dati/verifiche.json
- Pioggia: totali giornalieri ARPA FVG (CC BY 4.0), giorno 00-24 UTC; per le stazioni private, strumenti/davis.json.
- Previsione del giorno G: la corsa delle 00 UTC del giorno G-1, uguale per tutti i modelli.
  WeatherNext non ha un archivio delle corse vecchie: se quel giorno non viene salvato, resta vuoto.
I giorni asciutti (nessuna stazione con almeno 5 mm) vengono buttati via quando sono passati.
"""
import json, re, sys, time, pathlib, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

QUI = pathlib.Path(__file__).parent
STAZ = json.loads((QUI / 'stazioni.json').read_text())
DAVIS = json.loads((QUI / 'davis.json').read_text())
CORSE = {'d2': 'dwd_icon_d2_native', 'ch2': 'meteoswiss_icon_ch2', 'eu': 'dwd_icon_eu',
         'ifs': 'ecmwf_ifs', 'aifs': 'ecmwf_aifs025_single'}
MEDIE = {'wn2': ('google_weathernext2_ensemble_mean', 'google_weathernext2_ensemble'),
         'wn3': ('google_weathernext3_ensemble_mean', 'google_weathernext3_ensemble_mean')}
SOGLIA = 5

def prendi(url, testo=False):
    err = None
    for giro in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'spaghi-850 (Manuel Colitti)'}), timeout=40) as r:
                b = r.read()
                return b.decode('utf-8', 'replace') if testo else json.loads(b)
        except urllib.error.HTTPError as e:
            err = f'{e} {e.read()[:160]!r}'
            if e.code in (400, 404):
                break
        except Exception as e:
            err = e
        time.sleep(3 * (giro + 1))
    print('  no:', url.split('?')[0], err)
    return None

def pioggia(cod):
    """{giorno: mm} degli ultimi 7 giorni finiti."""
    x = prendi(f'https://dev.meteo.fvg.it/xml/stazioni/{cod}_week.xml', True) or ''
    out = {}
    for g, corpo in re.findall(r'<day[^>]*ymd="(\d{4}-\d\d-\d\d)"[^>]*>(.*?)</day>', x, re.S):
        m = re.search(r'<rr[^>]*>\s*([\d.]+)\s*</rr>', corpo)
        if m:
            out[g] = float(m[1])
    return out

def punti():
    v = list(STAZ.values())
    return '&'.join(f'{n}=' + ','.join(str(s[i]) for s in v) for n, i in (('latitude', 1), ('longitude', 2), ('elevation', 3)))

def totale(risposta, giorno):
    """{stazione: mm} tra le 00 e le 24 UTC del giorno; None se manca anche solo un'ora."""
    if not isinstance(risposta, list) or len(risposta) != len(STAZ):
        return None
    t0 = datetime.fromisoformat(giorno)
    ore = [(t0 + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(1, 25)]  # ogni valore è l'ora che finisce lì
    out = {}
    for cod, r in zip(STAZ, risposta):
        h = r['hourly']
        d = dict(zip(h['time'], next(v for k, v in h.items() if k.startswith('precipitation'))))
        v = [d.get(o) for o in ore]
        if None in v:
            return None
        out[cod] = round(sum(v), 1)
    return out

def main(file):
    file = pathlib.Path(file)
    D = json.loads(file.read_text()) if file.exists() else {}
    P, V = D.get('pioggia', {}), D.get('prev', {})
    ora = datetime.now(timezone.utc)
    iso = lambda d: d.strftime('%Y-%m-%d')
    oggi, domani = iso(ora), iso(ora + timedelta(days=1))

    arpa = [c for c, s in STAZ.items() if s[4] != 'mia']
    with ThreadPoolExecutor(4) as ex:
        for cod, gg in zip(arpa, ex.map(pioggia, arpa)):
            if not gg:
                print('senza dati:', cod, STAZ[cod][0])
            for g, mm in gg.items():
                P.setdefault(g, {})[cod] = mm
    for cod, gg in DAVIS.items():
        for g, mm in gg.items():
            P.setdefault(g, {})[cod] = mm
    bagnato = lambda g: max(P.get(g, {}).values(), default=0) >= SOGLIA

    # previsioni: domani, oggi e i giorni piovosi appena passati a cui manca qualcosa
    giorni = [domani, oggi] + sorted((g for g in P if g < oggi and bagnato(g)), reverse=True)[:8]
    for g in giorni:
        run = datetime.fromisoformat(g) - timedelta(days=1)
        for nome, modello in CORSE.items():
            if nome in V.get(g, {}):
                continue
            t = totale(prendi(f'https://single-runs-api.open-meteo.com/v1/forecast?{punti()}&hourly=precipitation&models={modello}'
                              f'&run={run:%Y-%m-%dT%H:%M}&forecast_hours=49&timezone=GMT'), g)
            if t:
                V.setdefault(g, {})[nome] = t
        if g == domani:
            for nome, (modello, meta) in MEDIE.items():
                m = prendi(f'https://ensemble-api.open-meteo.com/data/{meta}/static/meta.json')
                corsa = m and datetime.fromtimestamp(m['last_run_initialisation_time'], timezone.utc).strftime('%Y-%m-%dT%H')
                print(nome, 'ultima corsa', corsa)
                if nome in V.get(g, {}) or corsa != f'{run:%Y-%m-%dT%H}':
                    continue          # solo la corsa delle 00, come gli altri
                t = totale(prendi(f'https://ensemble-api.open-meteo.com/v1/ensemble?{punti()}&hourly=precipitation&models={modello}'
                                  f'&start_date={oggi}&end_date={iso(ora + timedelta(days=2))}&timezone=GMT'), g)
                if t:
                    V.setdefault(g, {})[nome] = t
        print(g, sorted(V.get(g, {})))

    finiti = [g for g in P if g < oggi]
    if not finiti:
        sys.exit('Nessun dato di pioggia: non salvo niente')
    out = {'aggiornato': ora.strftime('%Y-%m-%dT%H:%MZ'), 'ultimo': max(finiti),
           'stazioni': {c: {'n': s[0], 'lat': s[1], 'lon': s[2], 'q': s[3], 'z': s[4]} for c, s in STAZ.items()},
           'pioggia': {g: P[g] for g in sorted(P) if g < oggi and bagnato(g)},
           'prev': {g: V[g] for g in sorted(V) if g >= oggi or bagnato(g)}}
    file.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')))

if __name__ == '__main__':
    main(sys.argv[1])
