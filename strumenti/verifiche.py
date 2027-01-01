"""Pioggia caduta contro pioggia prevista il giorno prima, stazione per stazione (lo lancia .github/workflows/verifiche.yml).

Uso: python strumenti/verifiche.py dati/verifiche.json
- Pioggia: totali giornalieri ARPA FVG (CC BY 4.0), giorno 00-24 UTC. Private (zona "mia", fuori dalle medie):
  Modotto (Davis) dai file WeatherLink del suo sito, le altre da strumenti/davis.json.
- Previsione del giorno G: la corsa delle 00 UTC del giorno G-1, uguale per tutti i modelli.
  WeatherNext non ha un archivio delle corse vecchie: se quel giorno non viene salvato, resta vuoto.
I giorni asciutti (nessuna stazione con almeno 5 mm) vengono buttati via quando sono passati.
"""
import json, re, sys, time, pathlib, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

QUI = pathlib.Path(__file__).parent
STAZ = json.loads((QUI / 'stazioni.json').read_text())
DAVIS = json.loads((QUI / 'davis.json').read_text())
CORSE = {'d2': 'dwd_icon_d2_native', 'ch2': 'meteoswiss_icon_ch2', 'eu': 'dwd_icon_eu',
         'ifs': 'ecmwf_ifs', 'aifs': 'ecmwf_aifs025_single'}
MEDIE = {'wn2': ('google_weathernext2_ensemble_mean', 'google_weathernext2_ensemble'),
         'wn3': ('google_weathernext3_ensemble_mean', 'google_weathernext3_ensemble_mean')}
ROMA = ZoneInfo('Europe/Rome')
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

def modotto():
    """Davis di Modotto: ({giorno: mm} 00-24 UTC dai dati ogni 10 minuti, {giorno: mm} 00-24 ora italiana dal report del mese).
    Il primo c'è solo per ieri ed è il migliore; il secondo copre i giorni in cui il giro è saltato."""
    sito = 'https://www.meteosystem.com/stazioni/modotto/'
    precisi, conta, ultima = {}, {}, None
    for r in (prendi(sito + 'downld02.txt', True) or '').splitlines():
        c = r.split()
        if len(c) < 18 or not re.fullmatch(r'\d+/\d\d/\d\d', c[0]) or not re.fullmatch(r'\d+\.\d+', c[16]):
            continue
        t = datetime.strptime(f'{c[0]} {c[1]}', '%d/%m/%y %H:%M').replace(tzinfo=ROMA).astimezone(timezone.utc)
        g = (t - timedelta(minutes=1)).strftime('%Y-%m-%d')      # ogni riga è l'intervallo che finisce a quell'ora
        precisi[g] = precisi.get(g, 0) + float(c[16])
        conta[g] = conta.get(g, 0) + 1
        ultima = max(ultima or g, g)
    precisi = {g: round(mm, 1) for g, mm in precisi.items() if conta[g] >= 140 and g < ultima}   # giorno intero: 144 righe
    x = prendi(sito + 'NOAAMO.TXT', True) or ''
    m = re.search(r'for ([A-Z]{3})[A-Z]*\.? +(\d{4})', x)
    mese = m and 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split().index(m[1]) + 1
    righe = [c for c in map(str.split, x.splitlines()) if len(c) == 13 and re.fullmatch(r'\d{1,2}', c[0]) and re.fullmatch(r'\d+\.\d+', c[8])] if m else []
    return precisi, {f'{m[2]}-{mese:02d}-{int(c[0]):02d}': float(c[8]) for c in righe[:-1]}      # l'ultimo giorno può essere a metà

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
    for t in [*P.values(), *(m for v in V.values() for m in v.values())]:
        for c in t.keys() - STAZ.keys():
            del t[c]                    # stazioni tolte dall'elenco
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
    precisi, giornalieri = modotto()
    print('Modotto:', precisi or 'senza dati', '| report del mese:', giornalieri)
    for g in P:                         # solo giorni che ha anche ARPA
        if g in precisi:
            P[g]['MODVP'] = precisi[g]
        elif g in giornalieri:
            P[g].setdefault('MODVP', giornalieri[g])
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
