#!/usr/bin/env python3
"""Prova completa della pagina in un browser vero, con un GitHub simulato e dati inventati.

    python3 prove/prova.py [cartella_schermate]

Serve Playwright con Chromium. Termina con "TUTTO OK" oppure con l'elenco dei controlli falliti.
Da eseguire dopo ogni modifica e prima di ogni pubblicazione.
"""
import asyncio, base64, datetime as dt, functools, hashlib, http.server, json, pathlib, re, sys, threading
from playwright.async_api import async_playwright

RADICE = pathlib.Path(__file__).resolve().parent.parent
SCHERMATE = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
UTENTE, REPO, TOKEN = "prova", "dati", "TOKEN-GIUSTO"
FRASE = "frase di prova abbastanza lunga"
fallimenti, errori_console = [], []


def controlla(cond, cosa):
    print(("ok   " if cond else "FAIL ") + cosa)
    if not cond:
        fallimenti.append(cosa)


def serializza(A):
    d = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))
    testa = ["{", f' "schema": {d(A["schema"])},', f' "meta": {d(A["meta"])},', f' "impostazioni": {d(A["impostazioni"])},']
    liste = []
    for n in ["persone", "voci", "allegati", "aree", "registro"]:
        el = sorted(A[n], key=lambda x: x["id"])
        liste.append(f' "{n}": [' + ("\n" + ",\n".join("  " + d(x) for x in el) + "\n ]" if el else "]"))
    return "\n".join(testa) + "\n" + ",\n".join(liste) + "\n}\n"


def _fin(id_, area, tipo, **c):
    return {"id": id_, "area": area, "tipo": tipo, "persona": "mario", "creato": "2026-01-01T10:00:00.000Z", "agg": "2026-01-01T10:00:00.000Z", **c}


# Conti, beni e debiti per il quadro delle finanze; incassi per la cartella Lavoro. Patrimonio netto atteso: 134.000 €.
FINANZE = [
    _fin("s-1", "finanze", "saldo", data="2026-09-30", conto="Conto corrente prova", categoria="Conto corrente", valore=1000),
    _fin("s-2", "finanze", "saldo", data="2026-09-30", conto="Fondo risparmio", categoria="Risparmio", valore=3000),
    _fin("s-3", "finanze", "saldo", data="2026-09-30", conto="Portafoglio titoli", categoria="Investimenti", valore=20000),
    _fin("s-4", "finanze", "saldo", data="2026-09-30", conto="Fondo pensione", categoria="Previdenza", valore=10000, nota="Dichiarato"),
    _fin("b-1", "patrimonio", "bene", titolo="Casa", categoria="Immobile", valore=200000, data="2026-09-30"),
    _fin("d-1", "patrimonio", "debito", titolo="Mutuo", categoria="Mutuo", valore=100000, rata=400, data="2026-09-30"),
    _fin("f-1", "finanze", "movimento", lavoro="Committente A", data="2026-08-01", descrizione="Committente A, totale del mese", categoria="Fatture a un committente", valore=5000),
    _fin("f-2", "finanze", "movimento", lavoro="Pazienti", data="2026-08-01", descrizione="Pazienti, totale del mese", categoria="Pazienti e aziende", valore=800),
    _fin("f-3", "finanze", "movimento", data="2026-08-01", descrizione="Spesa, totale del mese", categoria="Spesa alimentare", valore=-1500),
    _fin("f-4", "finanze", "movimento", lavoro="Committente A", data="2026-09-01", descrizione="Committente A, totale del mese", categoria="Fatture a un committente", valore=5200),
    _fin("f-5", "finanze", "movimento", lavoro="Amministratore", data="2026-09-01", descrizione="Amministratore, totale del mese", categoria="Compenso amministratore", valore=300),
    _fin("f-6", "finanze", "movimento", data="2026-09-01", descrizione="Ristoranti, totale del mese", categoria="Ristoranti e consegne", valore=-400),
    _fin("f-7", "finanze", "movimento", data="2026-09-01", descrizione="Tasse, totale del mese", categoria="Tasse (F24)", valore=-2000),
    _fin("g-1", "finanze", "budget", data="2026-08-01", voce="Mangiare fuori", tetto=200, speso=150),
    _fin("g-2", "finanze", "budget", data="2026-08-01", voce="Abbigliamento", tetto=100, speso=60),
    _fin("g-3", "finanze", "budget", data="2026-09-01", voce="Mangiare fuori", tetto=200, speso=250),
    _fin("g-4", "finanze", "budget", data="2026-09-01", voce="Abbigliamento", tetto=100, speso=40),
    _fin("l-1", "lavoro", "incasso", data="2026-10-01", committente="Cliente prova", descrizione="Fattura di settembre", valore=6000, stato="atteso"),
]
# Traguardi: li scrive strumenti/quadro.py nel repository dei dati; la pagina li mostra nel quadro generale e in ogni cartella.
TRAGUARDI = [
    _fin("g-salute-passi", "salute", "traguardo", data="2026-10-01", titolo="Passi al giorno", valore="8.200", obiettivo="9.000", stato="vicino", avanzamento=91, nota="Media di 4 settimane", ordine=2),
    _fin("g-salute-sonno", "salute", "traguardo", data="2026-10-01", titolo="Notti con almeno 7 ore", valore="3 su 7", obiettivo="6 su 7", stato="fuori", avanzamento=50, nota="Ultime 4 settimane", ordine=1),
    _fin("g-salute-esami", "salute", "traguardo", data="2026-10-01", titolo="Esami annuali", valore="fatti", obiettivo="uno l'anno", stato="in linea", ordine=3),
    _fin("g-finanze-buste", "finanze", "traguardo", data="2026-10-01", titolo="Buste del mese", valore="290 € su 300 €", obiettivo="al massimo 300 €", stato="in linea", avanzamento=100, nota="Mese di settembre", ordine=1),
]


def repo_iniziale():
    T = "2026-01-01T10:00:00.000Z"
    oggi = dt.date.today()
    A = {"schema": "archivio-vita/1", "meta": {"creato": T, "aggiornato": T}, "impostazioni": {"agg": T, "blocco_min": 15},
         "persone": [{"id": "mario", "nome": "Mario Rossi", "nascita": "1990-01-01", "ruolo": "titolare", "creato": T, "agg": T}],
         "voci": [
             {"id": "m-1", "area": "salute", "tipo": "misura", "persona": "mario", "data": "2026-01-10", "categoria": "Rene", "parametro": "Creatinina", "valore": 1.3, "unita": "mg/dL", "rif_min": 0.7, "rif_max": 1.2, "fuori": True, "laboratorio": "Lab A", "doc": "d-1", "creato": T, "agg": T},
             {"id": "m-2", "area": "salute", "tipo": "misura", "persona": "mario", "data": "2026-05-10", "categoria": "Rene", "parametro": "Creatinina", "valore": 1.1, "unita": "mg/dL", "rif_min": 0.7, "rif_max": 1.2, "laboratorio": "Lab A", "creato": T, "agg": T},
             {"id": "m-3", "area": "salute", "tipo": "misura", "persona": "mario", "data": "2026-05-10", "categoria": "Lipidi", "parametro": "Colesterolo LDL", "valore": 160, "unita": "mg/dL", "rif_max": 115, "creato": T, "agg": T},
             {"id": "m-4", "area": "salute", "tipo": "misura", "persona": "mario", "data": "2026-05-10", "categoria": "Ferro e vitamine", "parametro": "Ferritina", "valore": 420, "unita": "µg/L", "rif_min": 30, "rif_max": 400, "valutato": True, "creato": T, "agg": T},
             {"id": "a-1", "area": "salute", "tipo": "allenamento", "persona": "mario", "data": (oggi - dt.timedelta(days=3)).isoformat(), "scheda": "Scheda prova", "seduta": "Sessione 1", "serie": 18, "dettaglio": "Squat 5×5 @8, 100 kg", "stimato": True, "creato": T, "agg": T},
             {"id": "x-1", "area": "salute", "tipo": "massimale", "persona": "mario", "data": "2026-05-01", "esercizio": "Squat", "valore": 140, "creato": T, "agg": T},
             {"id": "k-1", "area": "salute", "tipo": "consiglio", "persona": "mario", "data": "2026-05-11", "titolo": "Secondo consiglio", "priorita": 2, "stato": "da fare", "creato": T, "agg": T},
             {"id": "k-2", "area": "salute", "tipo": "consiglio", "persona": "mario", "data": "2026-05-11", "titolo": "Primo consiglio", "priorita": 1, "azione": "Fare questo.", "perche": "Per questo.", "stato": "da fare", "creato": T, "agg": T},
             {"id": "k-3", "area": "salute", "tipo": "consiglio", "persona": "mario", "data": "2026-05-11", "titolo": "Consiglio seguito", "priorita": 3, "stato": "fatto", "creato": T, "agg": T},
             {"id": "c-1", "area": "salute", "tipo": "corpo", "persona": "mario", "data": "2026-05-11", "metrica": "Altezza", "valore": 180, "unita": "cm", "creato": T, "agg": T},
             {"id": "c-2", "area": "salute", "tipo": "corpo", "persona": "mario", "data": "2026-05-11", "metrica": "Circonferenza vita", "valore": 85, "unita": "cm", "creato": T, "agg": T},
             {"id": "c-3", "area": "salute", "tipo": "corpo", "persona": "mario", "data": "2026-05-11", "metrica": "Massa grassa", "valore": 18, "unita": "%", "creato": T, "agg": T},
             {"id": "t-1", "area": "salute", "tipo": "compito", "persona": "mario", "data": "2026-05-11", "titolo": "Prenotare il prelievo", "chi": "Lorenzo", "stato": "da fare", "scadenza": "2026-05-20", "letto": "2026-05-12T09:00:00.000Z",
              "aggiornamenti": [{"quando": "2026-05-11T08:00:00.000Z", "chi": "Lorenzo", "testo": "Ci penso io."}, {"quando": "2026-05-12T09:00:00.000Z", "chi": "Claude", "testo": "Aggiungi ApoB e Lp(a)."}], "creato": T, "agg": T},
             {"id": "t-2", "area": "salute", "tipo": "compito", "persona": "mario", "data": "2026-05-11", "titolo": "Compito chiuso", "chi": "Claude", "stato": "fatto", "letto": T, "aggiornamenti": [], "creato": T, "agg": T},
             {"id": "o-1", "area": "salute", "tipo": "osservazione", "persona": "mario", "data": "2026-05-11", "titolo": "LDL alto", "testo": "Da discutere col medico.", "priorita": "alta", "stato": "aperta", "creato": T, "agg": T},
         ] + FINANZE + TRAGUARDI,
         "allegati": [{"id": "d-1", "nome": "referto.pdf", "mime": "application/pdf", "dim": 20, "area": "salute", "persona": "mario", "data": "2026-01-10", "stato": "elaborato", "file": "documenti/d-1.pdf", "creato": T, "agg": T}],
         "aree": [], "registro": []}
    righe = ["data;tipo;metrica;valore;unita"]
    for i in range(10):
        d = (oggi - dt.timedelta(days=9 - i)).isoformat()
        righe += [f"{d};sensore;Frequenza cardiaca a riposo;{52 + i % 3};bpm", f"{d};sensore;Passi;{8000 + 100 * i};passi", f"{d};sensore;Punteggio del sonno;{75 + i};"]
    righe.append(f"{oggi.isoformat()};corpo;Peso;78.4;kg")
    stato = {"esito": "ok", "ultimo_avvio": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "righe": 21, "ultima_data": oggi.isoformat(), "metriche": ["Passi", "Peso"]}
    return {
        "archivio.json": serializza(A).encode(),
        "documenti/d-1.pdf": b"%PDF-1.4 finto referto",
        f"garmin/{oggi.year}.csv": ("\n".join(righe) + "\n").encode(),
        "garmin/stato.json": json.dumps(stato).encode(),
        "lavoro/stato/cose-da-fare.md": "# Cose da fare\n\n## Aperte\n| id | area | cosa | dettaglio | scadenza | priorità | stato | rinvii | origine |\n|---|---|---|---|---|---|---|---|---|\n| c-002 | UFFICIO | Seconda cosa | Altro | - | 3 | aperta | 0 | prova |\n| c-001 | UFFICIO | Rinnovare il contratto | Dettaglio lungo | 01/01/2026 | 1 | aperta | 0 | prova |\n\n## Chiuse negli ultimi 7 giorni\n| id | cosa | chiusa il |\n|---|---|---|\n| c-000 | Vecchia | 01/01/2026 |\n".encode(),
        "lavoro/stato/obiettivi.md": "# Obiettivi di lavoro\n\nAggiornato il 01/01/2026 alle 10:00\n\n## Come si scrive\n- Area: da ignorare\n\n## ob-sede | Aprire la sede nuova\n- Area: UFFICIO\n- Scadenza: 01/01/2026\n- Stato: in corso\n- Dove siamo: Contratto scritto: manca la firma.\n- Prossimo passo: Firmare <b>il contratto</b>\n- Voci: c-001\n- [x] Scrivere il contratto\n- [ ] Firmarlo\n\n## ob-vecchio | Obiettivo finito\n- Stato: fatto\n- [x] Tutto\n".encode(),
        "rapporti/2026-09.md": "# Rapporto di settembre 2026\n\nIn breve: **tutto stabile**.\n\n## Cosa fare\n\n- Ripetere LDL\n- Camminare\n\n| Metrica | Valore |\n|---|---|\n| Passi | 8.500 |\n".encode(),
    }


repo = repo_iniziale()
sha = lambda b: hashlib.sha1(b).hexdigest()


async def github(route):
    rq = route.request
    H = {"Access-Control-Allow-Origin": "*", "Content-Type": "application/json"}
    m = re.match(rf"https://api\.github\.com/repos/{UTENTE}/{REPO}/contents/([^?]*)", rq.url)
    if rq.headers.get("authorization") != "Bearer " + TOKEN:
        return await route.fulfill(status=401, headers=H, body="{}")
    if rq.url == f"https://api.github.com/repos/{UTENTE}/{REPO}":
        return await route.fulfill(status=200, headers=H, body="{}")
    if not m:
        return await route.fulfill(status=404, headers=H, body="{}")
    p = m.group(1)
    if rq.method == "GET":
        if p in repo:
            c = repo[p]
            if "raw" in rq.headers.get("accept", ""):
                return await route.fulfill(status=200, headers={**H, "Content-Type": "application/octet-stream"}, body=c)
            return await route.fulfill(status=200, headers=H, body=json.dumps({"sha": sha(c), "type": "file", "content": base64.b64encode(c).decode() if len(c) < 1_000_000 else ""}))
        figli = [k for k in repo if k.startswith(p + "/") and "/" not in k[len(p) + 1:]]
        if figli:
            return await route.fulfill(status=200, headers=H, body=json.dumps([{"name": k.split("/")[-1], "sha": sha(repo[k]), "type": "file"} for k in figli]))
        return await route.fulfill(status=404, headers=H, body="{}")
    corpo = json.loads(rq.post_data)
    if rq.method == "PUT":
        if (p in repo) != bool(corpo.get("sha")) or (p in repo and corpo["sha"] != sha(repo[p])):
            return await route.fulfill(status=409, headers=H, body="{}")
        repo[p] = base64.b64decode(corpo["content"])
        return await route.fulfill(status=200, headers=H, body="{}")
    if rq.method == "DELETE":
        repo.pop(p, None)
        return await route.fulfill(status=200, headers=H, body="{}")


def avvia_server():
    class Silenzioso(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    gestore = functools.partial(Silenzioso, directory=str(RADICE))
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), gestore)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_address[1]}/index.html"


async def scatta(pg, nome, intera=True):
    if SCHERMATE:
        SCHERMATE.mkdir(parents=True, exist_ok=True)
        await pg.screenshot(path=str(SCHERMATE / f"{nome}.png"), full_page=intera)


async def main():
    URL = avvia_server()
    async with async_playwright() as p:
        b = await p.chromium.launch()

        async def dispositivo(w, h):
            ctx = await b.new_context(viewport={"width": w, "height": h}, accept_downloads=True)
            await ctx.route("https://api.github.com/**", github)
            pg = await ctx.new_page()
            pg.on("console", lambda m: errori_console.append(m.text) if m.type == "error" and not re.search(r"40[149]|409", m.text) else None)
            pg.on("pageerror", lambda e: errori_console.append("ERRORE PAGINA " + str(e)))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.goto(URL)
            await pg.wait_for_selector(".blocco")
            return pg

        async def collega(pg, token=TOKEN):
            await pg.click("text=Collega il mio archivio")
            await pg.fill("[name=proprietario]", UTENTE)
            await pg.fill("[name=repo]", REPO)
            await pg.fill("[name=token]", token)
            await pg.fill("[name=frase]", FRASE)
            await pg.fill("[name=ripeti]", FRASE)
            await pg.fill("[name=promemoria]", "Domanda di prova")
            await pg.click("text=Collega e apri")

        sincronizza = lambda pg: pg.evaluate("sincronizza(false)")

        # --- dispositivo A: primo collegamento
        A = await dispositivo(1280, 900)
        await scatta(A, "01-benvenuto", False)
        await collega(A, "TOKEN-SBAGLIATO")
        await A.wait_for_function("document.querySelector('.errore') && document.querySelector('.errore').textContent.length > 0")
        controlla("token" in (await A.inner_text(".errore")).lower(), "token errato: messaggio chiaro")
        await A.fill("[name=token]", TOKEN)
        await A.click("text=Collega e apri")
        await A.wait_for_selector("h1:has-text('Quadro generale')")
        await A.wait_for_function("S.sync.stato === 'ok'")
        controlla(await A.evaluate("S.A.voci.length") == 15 + len(FINANZE) + len(TRAGUARDI), "archivio scaricato dal repository")
        controlla(await A.evaluate("S.estVoci.length") == 31, "dati Garmin letti dal repository (31 righe)")
        ind = await A.evaluate("(i => i && {v: i.valore, k: Object.keys(i.componenti)})(indiceSalute())")
        controlla(ind and 0 < ind["v"] <= 100 and sorted(ind["k"]) == ["attivita", "corpo", "esami", "recupero", "sonno"], f"indice di salute con cinque componenti {ind}")
        controlla(await A.locator(".scheda:has-text('Indice di salute')").count() == 1 and await A.locator("section:has(h2:has-text('Consigli principali')) li").count() == 2, "quadro generale: indice e consigli principali")
        controlla(await A.locator("text=Rapporto di settembre 2026").count() > 0, "ultimo rapporto in prima pagina")
        controlla(await A.locator("text=Scaricamento Garmin non ancora attivo").count() == 0, "Garmin risulta attivo")
        tr = A.locator("section.traguardi-pannello")
        gruppi = await tr.locator("details summary strong").all_inner_texts()
        controlla(await tr.count() == 1 and gruppi == ["Salute e longevità", "Finanze"] and await tr.locator(".dato:has-text('Fuori strada') .dato-valore").inner_text() == "1" and await tr.locator(".dato:has-text('In linea') .dato-valore").inner_text() == "2",
                  f"quadro generale: traguardi per cartella con il conteggio per stato {gruppi}")
        controlla(await tr.locator("details summary:has-text('1 fuori strada, 1 vicino, 1 in linea')").count() == 1 and not await tr.locator("li.traguardo").first.is_visible(), "quadro generale: riga di sintesi per cartella, elenco chiuso")
        await tr.locator("details summary").first.click()
        primi_t = await tr.locator("details").first.locator("li.traguardo strong").all_inner_texts()
        controlla(primi_t == ["Notti con almeno 7 ore", "Passi al giorno", "Esami annuali"] and await tr.locator("li.traguardo").first.is_visible(), f"quadro generale: traguardi fuori strada per primi {primi_t}")
        await scatta(A, "02-quadro")
        await A.goto(URL + "#/rapporti")
        controlla(await A.locator("article table td:has-text('8.500')").count() == 1 and await A.locator("article strong:has-text('tutto stabile')").count() == 1, "rapporto mostrato con tabella e grassetto")
        await A.goto(URL + "#/a/salute")
        await A.wait_for_timeout(300)
        await scatta(A, "03-salute")
        controlla(await A.locator("section:has(h2:has-text('Dati del dispositivo')) .grafico svg").count() == 1, "grafico dei dati Garmin")
        controlla(await A.locator("section.indice svg.anello").count() == 1 and await A.locator("section.indice .componente").count() == 5, "situazione del corpo: anello e cinque componenti")
        occhio = A.locator("section:has(h2:has-text('Da tenere'))")
        esami_txt = await A.evaluate("componentiSalute().esami.testo")
        controlla(await occhio.locator("> div.scorri tbody tr").count() == 1 and await occhio.locator("details.valutati tbody tr:has-text('Ferritina')").count() == 1 and await A.locator(".dato:has-text('Fuori intervallo') .dato-valore").first.inner_text() == "1"
                  and await A.locator(".dato:has-text('un altro già valutato dal medico')").count() == 1 and "1 fuori intervallo ma già valutato dal medico" in esami_txt and "Ferritina" not in esami_txt.split("fuori:")[-1],
                  f"salute: un valore già valutato dal medico non conta tra quelli da seguire ({esami_txt})")
        primi = await A.locator("section:has(h2:has-text('Consigli in ordine')) li strong").all_inner_texts()
        controlla(primi == ["Primo consiglio", "Secondo consiglio"], f"consigli ordinati per priorità, senza quelli seguiti {primi}")
        tr = A.locator("section.traguardi-pannello")
        larghezza = await tr.locator("li.traguardo:has-text('Notti con almeno 7 ore') .traguardo-barra").evaluate("e => e.style.width + ' ' + e.className")
        controlla(await tr.locator("li.traguardo").count() == 3 and larghezza == "50% traguardo-barra ritardo" and await tr.locator("li.traguardo:has-text('Ultime 4 settimane')").count() == 1 and await tr.locator("li.traguardo:has-text('Esami annuali') .traguardo-pista").count() == 0,
                  f"salute: traguardi con stato, barra e modo di misurarli ({larghezza})")
        sez = A.locator("section:has(h2:has-text('Allenamenti'))")
        controlla(await sez.locator(".grafico svg").count() == 1 and await sez.locator("td:has-text('Scheda prova')").count() == 1 and await sez.locator("td:has-text('140')").count() == 1 and await sez.locator("td:has-text('sì')").count() == 1, "allenamenti: grafico, sedute e massimali")
        # --- finanze: quadro in testa con tutti i conti; pulsante che nasconde gli importi su ogni pagina
        await A.goto(URL + "#/a/finanze")
        await A.wait_for_timeout(300)
        primo = await A.evaluate("document.querySelector('#vista section') && document.querySelector('#vista section').className")
        controlla(primo == "pannello quadro", f"finanze: il quadro è la prima cosa sotto il titolo ({primo})")
        netto = await A.inner_text("section.quadro .dato.grande .dato-valore")
        controlla("134.000" in netto, f"finanze: patrimonio netto calcolato ({netto})")
        controlla(await A.locator("section.quadro .conto").count() == 6 and await A.locator("section.quadro .composizione span").count() == 5, "finanze: una scheda per ogni conto, bene e debito; cinque classi nella barra")
        controlla(await A.locator("section.quadro .fondo:has-text('3,2 mesi')").count() == 1, "finanze: mesi coperti dal fondo di emergenza")
        bud = A.locator("section:has(h2:has-text('Obiettivi di spesa'))")
        controlla(await bud.locator(".busta").count() == 2 and await bud.locator("h2:has-text('settembre 2026')").count() == 1 and await bud.locator(".busta:has-text('Oltre di 50')").count() == 1 and await bud.locator(".stato:has-text('Dentro le buste')").count() == 1 and await bud.locator("text=2 su 2").count() == 1,
                  "finanze: buste dell'ultimo mese contro il tetto")
        controlla(await A.evaluate("[...document.querySelectorAll('#vista section h2')].map(x => x.textContent).indexOf('Obiettivi di spesa, settembre 2026')") == 0, "finanze: le buste vengono subito dopo il quadro")
        controlla(await A.locator("section.traguardi-pannello li.traguardo:has-text('Buste del mese') .soldi").count() == 3, "finanze: gli importi dei traguardi si possono nascondere")
        await scatta(A, "04-finanze")
        await A.click("#riservato")
        riserv = await A.evaluate("({cl: document.documentElement.classList.contains('riservato'), n: document.querySelectorAll('#vista .soldi').length, netto: !!document.querySelector('section.quadro .dato.grande .soldi'), filtro: getComputedStyle(document.querySelector('#vista .soldi')).filter, mem: localStorage.getItem('archivio-riservato'), asse: getComputedStyle(document.querySelector('.grafico-soldi .g-y')).visibility})")
        controlla(riserv["cl"] and riserv["n"] > 10 and riserv["netto"] and "blur" in riserv["filtro"] and riserv["mem"] == "1" and riserv["asse"] == "hidden", f"importi nascosti con il pulsante {riserv}")
        await scatta(A, "05-finanze-nascoste")
        await A.goto(URL + "#/")
        await A.wait_for_timeout(200)
        controlla(await A.locator("#riservato[aria-pressed=true]").count() == 1 and await A.locator(".scheda:has-text('Patrimonio netto') .soldi").count() == 1, "importi nascosti anche nelle altre pagine")
        await A.click("#riservato")
        controlla(await A.evaluate("!document.documentElement.classList.contains('riservato') && localStorage.getItem('archivio-riservato') === null"), "importi di nuovo visibili")
        # --- lavoro
        await A.goto(URL + "#/a/lavoro")
        await A.wait_for_timeout(300)
        lav = A.locator("#vista")
        controlla(await lav.locator("h1:has-text('Lavoro')").count() == 1 and await lav.locator(".dato:has-text('Incassi da lavoro') .dato-valore:has-text('11.300')").count() == 1 and await lav.locator(".grafico svg").count() == 1 and await lav.locator("section:has(h2:has-text('Incassi attesi')) li").count() == 1, "lavoro: incassi dai conti, grafico e incasso atteso")
        controlla(await A.locator("nav.menu a:has-text('Lavoro')").count() == 1, "lavoro: cartella nel menu")
        await scatta(A, "06-lavoro")
        await A.goto(URL + "#/a/salute/sensore")
        await A.click("tbody tr >> nth=0")
        controlla(await A.locator("#modale").count() == 0 and await A.locator(".avviso:has-text('Garmin Connect')").count() == 1, "un dato Garmin non si modifica dalla pagina")
        # documento presente solo nel repository: si scarica al bisogno
        await A.goto(URL + "#/documenti")
        await A.click("tr:has-text('referto.pdf') >> text=Apri")
        await A.wait_for_selector("#modale iframe.visore")
        controlla(True, "documento scaricato dal repository e aperto")
        await A.keyboard.press("Escape")

        # --- modifiche dalla pagina finiscono nel repository, leggibili
        await A.evaluate("metti({area:'finanze',tipo:'saldo',persona:'mario',data:'2026-10-01',conto:'Conto prova',categoria:'Conto corrente',valore:1234.5})")
        await A.goto(URL + "#/documenti")
        async with A.expect_file_chooser() as fc:
            await A.click("text=Scegli i file")
        prova_txt = pathlib.Path(SCHERMATE or "/tmp") / "nota-di-prova.txt"
        prova_txt.write_text("contenuto del documento di prova")
        await (await fc.value).set_files(str(prova_txt))
        await A.wait_for_timeout(400)
        await sincronizza(A)
        testo = repo["archivio.json"].decode()
        controlla("Conto prova" in testo, "il saldo inserito è nel repository in chiaro")
        controlla(testo == serializza(json.loads(testo)), "archivio.json scritto nella forma standard (un elemento per riga)")
        doc = [k for k in repo if k.startswith("documenti/") and k.endswith(".txt")]
        controlla(len(doc) == 1 and repo[doc[0]] == b"contenuto del documento di prova", "documento caricato nel repository identico all'originale")
        controlla(not any(TOKEN.encode() in v for v in repo.values()), "il token non finisce mai nel repository")
        busta = await A.evaluate("kvLeggi('busta').then(b => JSON.stringify(b))")
        controlla(TOKEN not in busta and "Conto prova" not in busta, "sul dispositivo token e dati sono cifrati")

        # --- modifica fatta da Claude direttamente nel repository
        R = json.loads(repo["archivio.json"])
        R["voci"].append({"id": "m-claude", "area": "salute", "tipo": "misura", "persona": "mario", "data": "2026-10-05", "categoria": "Lipidi", "parametro": "Colesterolo LDL", "valore": 120, "unita": "mg/dL", "rif_max": 115, "creato": "2099-01-01T00:00:00.000Z", "agg": "2099-01-01T00:00:00.000Z"})
        repo["archivio.json"] = serializza(R).encode()
        repo["rapporti/2026-10.md"] = b"# Rapporto di ottobre 2026\n\nNuovo."
        await sincronizza(A)
        controlla(await A.evaluate("!!voce('m-claude')"), "la pagina riceve le modifiche fatte da Claude")
        controlla(await A.evaluate("rapporti()[0][0]") == "2026-10.md", "la pagina riceve i nuovi rapporti")

        # --- dispositivo B (telefono) e modifiche contemporanee
        B = await dispositivo(390, 800)
        await collega(B)
        await B.wait_for_selector("#vista")
        await B.wait_for_function("S.sync.stato === 'ok'")
        controlla(await B.evaluate("S.A.voci.filter(v=>!v.canc).length") == 17 + len(FINANZE) + len(TRAGUARDI), "il telefono vede gli stessi dati")
        await B.evaluate("metti({area:'salute',tipo:'corpo',persona:'mario',data:'2026-10-07',metrica:'Pressione sistolica',valore:120,unita:'mmHg'})")
        await A.evaluate("metti({area:'viaggi',tipo:'viaggio',persona:'mario',data:'2027-04-01',titolo:'Tokyo'})")
        await A.evaluate("togli('voci','o-1')")
        await A.wait_for_timeout(400)
        await B.wait_for_timeout(400)
        await asyncio.gather(sincronizza(A), sincronizza(B))
        for pg in (A, B, A):
            await sincronizza(pg)
        stato_ = "({n: S.A.voci.filter(v=>!v.canc).length, tokyo: S.A.voci.some(v=>v.titolo==='Tokyo'), press: S.A.voci.some(v=>v.metrica==='Pressione sistolica'), o1: !!voce('o-1')})"
        sa, sb = await A.evaluate(stato_), await B.evaluate(stato_)
        controlla(sa == sb and sa["tokyo"] and sa["press"] and not sa["o1"], f"modifiche contemporanee unite su entrambi i dispositivi {sa}")
        # --- compiti e aggiornamenti: zona in ogni cartella, scritta dalla pagina e letta da Claude
        await A.goto(URL + "#/a/salute")
        await A.wait_for_timeout(300)
        sez = A.locator("section.compiti")
        controlla(await sez.count() == 1 and await sez.locator("li.compito:has-text('Prenotare il prelievo')").count() == 1 and await sez.locator("li.compito:has-text('Compito chiuso')").count() == 0, "compiti: aperti in salute, chiusi nascosti")
        controlla(await sez.locator(".agg-voce.da-claude:has-text('ApoB')").count() == 1 and await sez.locator("li.compito:has-text('Letto da Claude')").count() == 1, "compiti: risposta di Claude e stato di lettura")
        await sez.locator(".nuovo-compito textarea").fill("Comprare la bilancia\nQuella con la massa grassa")
        await sez.locator(".nuovo-compito select").select_option("Lorenzo")
        await sez.get_by_role("button", name="Aggiungi").click()
        await A.wait_for_timeout(200)
        nuovo = A.locator("section.compiti li.compito:has-text('Comprare la bilancia')")
        controlla(await nuovo.count() == 1 and await nuovo.locator(":text('Claude non l\\'ha ancora letto')").count() == 1 and await nuovo.locator(".elenco-nota:has-text('massa grassa')").count() == 1, "compiti: nuovo compito con titolo dalla prima riga e dettagli")
        vecchio = A.locator("section.compiti li.compito:has-text('Prenotare il prelievo')")
        await vecchio.locator("summary:has-text('Scrivi un aggiornamento')").click()
        await vecchio.locator("details.scrivi textarea").fill("Prenotato per lunedì.")
        await vecchio.get_by_role("button", name="Invia", exact=True).click()
        await A.wait_for_timeout(200)
        await A.evaluate("sincronizza(true)")
        await A.wait_for_function("S.sync.stato === 'ok'")
        R = json.loads(repo["archivio.json"])
        t1 = next(v for v in R["voci"] if v["id"] == "t-1")
        controlla([x["testo"] for x in t1["aggiornamenti"]][-1] == "Prenotato per lunedì." and any(v.get("titolo") == "Comprare la bilancia" and v.get("chi") == "Lorenzo" for v in R["voci"]), "compiti: aggiornamento e compito nuovo arrivano nel repository")
        unito = await A.evaluate("""(() => { const a = {id:'x', tipo:'compito', agg:'2', letto:'1', aggiornamenti:[{quando:'1',chi:'Lorenzo',testo:'a'},{quando:'3',chi:'Lorenzo',testo:'b'}]};
            const b = {id:'x', tipo:'compito', agg:'4', letto:'4', stato:'in corso', aggiornamenti:[{quando:'1',chi:'Lorenzo',testo:'a'},{quando:'4',chi:'Claude',testo:'c'}]};
            const u = unisciCompito(a, b); return [u.stato, u.letto, u.aggiornamenti.map(x => x.testo).join('')]; })()""")
        controlla(unito == ["in corso", "4", "abc"], f"compiti: modifiche incrociate di pagina e Claude si sommano {unito}")
        await scatta(A, "05-compiti")
        await A.goto(URL + "#/a/lavoro")
        await A.wait_for_timeout(300)
        cl = A.locator("section:has(h2:has-text('Cose da fare di lavoro'))")
        nomi = await cl.locator("li.compito strong .stato > span:last-child").all_inner_texts()
        controlla([n.strip() for n in nomi] == ["Rinnovare il contratto", "Seconda cosa"], f"lavoro: cose da fare di Claudio in ordine, senza le chiuse {nomi}")
        riga = cl.locator("li.compito:has-text('Rinnovare il contratto')")
        await riga.locator("summary:has-text('Scrivi a Claudio')").click()
        await riga.locator("details.scrivi textarea").fill("Firmato ieri.")
        await riga.get_by_role("button", name="Invia", exact=True).click()
        await A.wait_for_timeout(200)
        await A.evaluate("sincronizza(true)")
        await A.wait_for_function("S.sync.stato === 'ok'")
        R = json.loads(repo["archivio.json"])
        cv = next((v for v in R["voci"] if v["id"] == "cl-c-001"), {})
        controlla(cv.get("rif") == "c-001" and cv.get("aggiornamenti", [{}])[0].get("testo") == "Firmato ieri.", "lavoro: messaggio a Claudio salvato come compito collegato")
        controlla(await A.locator("section.compiti li.compito:has-text('Rinnovare il contratto')").count() == 0, "lavoro: il compito collegato non si ripete tra i compiti")
        await A.goto(URL + "#/")
        await A.wait_for_timeout(300)
        controlla(await A.locator("section:has(h2:text-is('Compiti')) li.compito:has-text('Prenotare il prelievo')").count() == 1, "quadro generale: compiti di tutte le cartelle")
        ob = A.locator("section.obiettivi")
        primo_h2 = await A.evaluate("document.querySelector('#vista section h2').textContent")
        controlla(primo_h2 == "Obiettivi di lavoro" and await ob.locator("details.obiettivo").count() == 1 and "Obiettivo finito" not in await ob.inner_text(), f"obiettivi: primi nel quadro generale, senza quelli finiti ({primo_h2})")
        testo_ob = await ob.locator("details.obiettivo > summary").inner_text()
        controlla("1 di 2 passi" in testo_ob and "Firmare <b>il contratto</b>" in testo_ob and await ob.locator("text=1 altra cosa aperta fuori dagli obiettivi").count() == 1, f"obiettivi: passi, prossimo passo come testo e cose fuori elenco {testo_ob!r}")
        await ob.locator("details.obiettivo > summary").click()
        controlla(await ob.locator("text=Contratto scritto: manca la firma.").is_visible() and await ob.locator(".passi li.fatto").count() == 1 and await ob.locator("details.storia li:has-text('Rinnovare il contratto')").count() == 1, "obiettivi: dove siamo, passi e voci collegate")
        await ob.locator("summary:has-text('Scrivi a Claudio')").click()
        await ob.locator("details.scrivi textarea").fill("Firma fissata per martedì.")
        await scatta(A, "06-obiettivi")
        await ob.get_by_role("button", name="Invia", exact=True).click()
        await A.wait_for_timeout(200)
        await A.evaluate("sincronizza(true)")
        await A.wait_for_function("S.sync.stato === 'ok'")
        R = json.loads(repo["archivio.json"])
        ov = next((v for v in R["voci"] if v["id"] == "cl-ob-sede"), {})
        controlla(ov.get("rif") == "ob-sede" and ov.get("aggiornamenti", [{}])[0].get("testo") == "Firma fissata per martedì.", "obiettivi: messaggio a Claudio salvato come compito collegato")
        controlla(await A.evaluate("compitiAperti('lavoro').every(v => v.id !== 'cl-ob-sede')"), "obiettivi: il messaggio non si ripete tra i compiti di lavoro")
        for r, n in [("#/", "10-telefono-quadro"), ("#/a/salute", "11-telefono-salute"), ("#/rapporti", "12-telefono-rapporti"), ("#/documenti", "13-telefono-documenti"), ("#/impostazioni", "14-telefono-impostazioni"), ("#/a/finanze", "15-telefono-finanze"), ("#/a/lavoro", "16-telefono-lavoro")]:
            await B.goto(URL + r)
            await B.wait_for_timeout(300)
            await scatta(B, n)
            controlla(await B.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0, f"nessuno scorrimento orizzontale sul telefono in {r}")

        # --- blocco, frase sbagliata, frase dimenticata
        await A.click("text=Blocca")
        await A.wait_for_selector(".blocco")
        controlla(await A.evaluate("S.A === null && S.chiave === null"), "dopo il blocco la memoria è svuotata")
        await A.fill("input[name=segreto]", "sbagliata")
        await A.click("button[type=submit]")
        await A.wait_for_function("document.querySelector('.errore') && document.querySelector('.errore').textContent.length > 0")
        await A.fill("input[name=segreto]", FRASE)
        await A.click("button[type=submit]")
        await A.wait_for_selector("#vista")
        controlla(True, "frase sbagliata rifiutata, frase giusta accettata")
        await A.click("text=Blocca")
        await A.click("text=Ho dimenticato la frase")
        await A.get_by_role("button", name="Ricollega il dispositivo").click()
        await A.fill("[name=proprietario]", UTENTE); await A.fill("[name=token]", TOKEN)
        await A.fill("[name=frase]", "frase nuova lunga abbastanza"); await A.fill("[name=ripeti]", "frase nuova lunga abbastanza")
        await A.click("text=Collega e apri")
        await A.wait_for_function("document.querySelector('.errore') && document.querySelector('.errore').textContent.includes('non esiste')")
        controlla(True, "nome del repository sbagliato: messaggio chiaro")
        await A.fill("[name=repo]", REPO)
        await A.click("text=Collega e apri")
        await A.wait_for_selector("#vista")
        await A.wait_for_function("S.sync.stato === 'ok'")
        controlla(await A.evaluate("S.A.voci.some(v=>v.titolo==='Tokyo')"), "frase dimenticata: ricollegato senza perdere dati")
        await A.goto(URL + "#/impostazioni")
        await scatta(A, "20-impostazioni")
        await b.close()

    controlla(not errori_console, f"nessun errore nella console {errori_console}")
    print("\nTUTTO OK" if not fallimenti else f"\n{len(fallimenti)} CONTROLLI FALLITI")
    sys.exit(1 if fallimenti else 0)


asyncio.run(main())
