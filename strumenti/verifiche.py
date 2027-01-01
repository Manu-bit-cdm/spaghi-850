"""Pioggia caduta contro pioggia prevista il giorno prima, stazione per stazione (lo lancia .github/workflows/verifiche.yml).

Uso: python strumenti/verifiche.py dati/verifiche.json
- Pioggia: totali giornalieri ARPA FVG (CC BY 4.0), giorno 00-24 UTC. Private (zona "mia", fuori dalle medie):
  Modotto dal CSV mensile del suo sito, le altre da strumenti/davis.json.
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
PAUSA = 10          # ore asciutte che separano due perturbazioni
ASCIUTTO = .1       # mm medi sulle stazioni in un'ora: sotto, in regione non piove davvero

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

def modotto(ora):
    """{giorno: mm} dal report mensile di Modotto (giorno 00-24 ora italiana).
    Il report si riempie a ore: un giorno vale solo se c'è già anche il giorno dopo."""
    mesi = [ora] + [ora.replace(day=1) - timedelta(days=1)] * (ora.day <= 8)
    out = {}
    for i, m in enumerate(mesi):
        if i:
            time.sleep(10)              # lo chiede il robots.txt del sito
        x = prendi(f'https://www.meteoproject.it/ftp/stazioni/modotto/csvnoaa.php?mesi={m:%m-%Y}', True) or ''
        righe = [r.strip().split(';') for r in x.splitlines()]
        col = righe[0].index('Pioggia') if righe and 'Pioggia' in righe[0] else None
        for r in righe[1:] if col is not None else []:
            if len(r) > col and re.fullmatch(r'\d\d', r[0]) and re.fullmatch(r'\d+(\.\d+)?', r[col]):
                out[f'{m:%Y-%m}-{r[0]}'] = float(r[col])
    dopo = lambda g: (datetime.fromisoformat(g) + timedelta(days=1)).strftime('%Y-%m-%d')
    return {g: mm for g, mm in out.items() if dopo(g) in out}

def vicina(cod, tra):
    a = STAZ[cod]
    return min(tra, key=lambda c: ((STAZ[c][1] - a[1]) * 111) ** 2 + ((STAZ[c][2] - a[2]) * 77) ** 2)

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

def ritmo(risposta, giorno):
    """Pioggia media sulle stazioni, ora per ora, nelle 24 ore UTC del giorno (corsa D2 dello stesso giorno)."""
    if not isinstance(risposta, list) or len(risposta) != len(STAZ):
        return None
    t0 = datetime.fromisoformat(giorno)
    ore = [(t0 + timedelta(hours=h)).strftime('%Y-%m-%dT%H:%M') for h in range(1, 25)]
    v = []
    for r in risposta:
        d = dict(zip(r['hourly']['time'], r['hourly']['precipitation']))
        v.append([d.get(o) for o in ore])
    return None if any(x is None for r in v for x in r) else [round(sum(c) / len(c), 2) for c in zip(*v)]

def stacchi(giorni, ore, adesso=None):
    """Giorni (consecutivi) in cui comincia una perturbazione nuova: prima c'è stata una pausa di almeno PAUSA ore.
    I totali misurati sono giornalieri, quindi si taglia alla mezzanotte UTC che lascia meno pioggia dalla parte sbagliata."""
    if len(giorni) < 2 or any(g not in ore for g in giorni):
        return []
    r = [x for g in giorni for x in ore[g]][:adesso]
    out, i = [], 0
    while i < len(r):
        if r[i] >= ASCIUTTO:
            i += 1
            continue
        j = i
        while j < len(r) and r[j] < ASCIUTTO:
            j += 1
        if j - i >= PAUSA and j == len(r):
            # pausa che dura ancora adesso: la perturbazione di ieri è chiusa, se oggi non è piovuto quasi niente
            if adesso and sum(r[24 * (len(giorni) - 1):]) < 1:
                out.append(giorni[-1])
        elif j - i >= PAUSA and sum(r[:i]) >= 1 and sum(r[j:]) >= 1:
            def fuori(k):               # pioggia fra il taglio e la pausa
                return sum(r[k:i]) if k < i else sum(r[j:k])
            k = min(range(24, 24 * len(giorni), 24), key=fuori)
            out.append(giorni[k // 24])
        i = j
    return sorted(set(out))

def main(file):
    file = pathlib.Path(file)
    D = json.loads(file.read_text()) if file.exists() else {}
    P, V, O = D.get('pioggia', {}), D.get('prev', {}), D.get('ore', {})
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
    mod = modotto(ora)
    print('Modotto:', {g: mod[g] for g in sorted(mod)[-7:]} or 'senza dati')
    for g, mm in mod.items():
        if g in P:                      # solo giorni che ha anche ARPA
            P[g]['MODOTTO'] = mm
    bagnato = lambda g: max(P.get(g, {}).values(), default=0) >= SOGLIA

    # previsioni: domani, oggi e i giorni piovosi appena passati a cui manca qualcosa
    giorni = [domani, oggi] + sorted((g for g in P if g < oggi and bagnato(g)), reverse=True)[:8]
    for g in giorni:
        run = datetime.fromisoformat(g) - timedelta(days=1)
        for nome, modello in CORSE.items():
            if STAZ.keys() <= V.get(g, {}).get(nome, {}).keys():
                continue              # c'è già, per tutte le stazioni (anche quelle aggiunte dopo)
            t = totale(prendi(f'https://single-runs-api.open-meteo.com/v1/forecast?{punti()}&hourly=precipitation&models={modello}'
                              f'&run={run:%Y-%m-%dT%H:%M}&forecast_hours=49&timezone=GMT'), g)
            if t:
                V.setdefault(g, {})[nome] = t
        if g == domani:
            for nome, (modello, meta) in MEDIE.items():
                m = prendi(f'https://ensemble-api.open-meteo.com/data/{meta}/static/meta.json')
                corsa = m and datetime.fromtimestamp(m['last_run_initialisation_time'], timezone.utc).strftime('%Y-%m-%dT%H')
                print(nome, 'ultima corsa', corsa)
                if STAZ.keys() <= V.get(g, {}).get(nome, {}).keys() or corsa != f'{run:%Y-%m-%dT%H}':
                    continue          # solo la corsa delle 00, come gli altri
                t = totale(prendi(f'https://ensemble-api.open-meteo.com/v1/ensemble?{punti()}&hourly=precipitation&models={modello}'
                                  f'&start_date={oggi}&end_date={iso(ora + timedelta(days=2))}&timezone=GMT'), g)
                if t:
                    V.setdefault(g, {})[nome] = t
        for nome in MEDIE:              # stazione aggiunta dopo: la corsa vecchia non si recupera, vale la stazione più vicina
            t = V.get(g, {}).get(nome)
            for c in STAZ.keys() - t.keys() if t else ():
                t[c] = t[vicina(c, t.keys() & STAZ.keys())]
        print(g, sorted(V.get(g, {})))

    # a che ore è piovuto: serve a separare due perturbazioni in giorni vicini
    for g in [oggi] + [g for g in giorni[2:] if g not in O]:
        h = ritmo(prendi(f'https://single-runs-api.open-meteo.com/v1/forecast?{punti()}&hourly=precipitation&models={CORSE["d2"]}'
                         f'&run={g}T00:00&forecast_hours=25&timezone=GMT'), g)
        if h:
            O[g] = h
    def evento(g):                      # stessa regola della pagina
        v = [mm for c, mm in P.get(g, {}).items() if STAZ.get(c, [0] * 5)[4] != 'mia']
        return bool(v) and sum(x >= SOGLIA for x in v) / len(v) >= .1
    S, fila = set(), []
    for g in sorted(x for x in P if x < oggi and evento(x)) + [None]:
        if fila and (g is None or iso(datetime.fromisoformat(fila[-1]) + timedelta(days=1)) != g):
            aperta = iso(datetime.fromisoformat(fila[-1]) + timedelta(days=1)) == oggi
            S.update(stacchi(fila + [oggi] * aperta, O, 24 * len(fila) + ora.hour if aperta else None))
            fila = []
        fila.append(g)
    print('perturbazioni nuove da:', sorted(S))

    finiti = [g for g in P if g < oggi]
    if not finiti:
        sys.exit('Nessun dato di pioggia: non salvo niente')
    out = {'aggiornato': ora.strftime('%Y-%m-%dT%H:%MZ'), 'ultimo': max(finiti),
           'stazioni': {c: {'n': s[0], 'lat': s[1], 'lon': s[2], 'q': s[3], 'z': s[4]} for c, s in STAZ.items()},
           'pioggia': {g: P[g] for g in sorted(P) if g < oggi and bagnato(g)},
           'ore': {g: O[g] for g in sorted(O) if g >= oggi or bagnato(g)}, 'stacchi': sorted(S),
           'prev': {g: V[g] for g in sorted(V) if g >= oggi or bagnato(g)}}
    file.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')))

if __name__ == '__main__':
    main(sys.argv[1])
