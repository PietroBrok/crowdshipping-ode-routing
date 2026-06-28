from __future__ import annotations

"""Greedy + 2-opt heuristic for a crowd-shipping problem with occasional depots.

The implementation constructs feasible routes for company drivers and occasional
drivers, optionally using ODE transfer points. It was adapted from the final
university project version by removing local absolute paths and adding a small
command-line interface.
"""

import argparse
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Hashable, List, Optional

# ============================================================
# PARAMETRI
# ============================================================

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INSTANCE = ROOT_DIR / "instances" / "RC101_hard.json"

# Se True, rispetta le time windows. Il valore puo essere cambiato da CLI.
USA_TIME_WINDOWS = True

COSTO_CD  = 1.0
COSTO_COD = 0.7
COSTO_NOD = 0.6

MAX_FERMATE_COD = 3
MAX_FERMATE_NOD = 5

# ============================================================
# STRUTTURE DATI
# ============================================================

@dataclass #decoratore Python che crea automaticamente alcune funzioni utili, soprattutto il costruttore __init__
class Driver:
    id: str #esempi: CD_0, COD_1
    tipologia: str          # "CD", "COD" o "NOD"
    origine: Hashable
    destinazione: Hashable
    capacita: int
    compenso: float
    max_fermate: Optional[int]
    percorso: List[Hashable]
    carico_corrente: int = 0

#OSS: Hashable serve perché il valore possa essere usato come chiave di dizionario o elemento di insieme

@dataclass
class Assegnazione:
    tipologia: str          # "direct" o "transfer"
    cliente: Hashable
    direct_driver: Optional[str]   = None
    supplier_driver: Optional[str] = None
    delivery_driver: Optional[str] = None
    ode: Optional[Hashable]        = None


@dataclass
class MossaCandidata:
    tipologia: str          # "direct" o "transfer"
    cliente: Hashable
    variazione_costo: float
    direct_driver: Optional[str]   = None
    supplier_driver: Optional[str] = None
    delivery_driver: Optional[str] = None
    ode: Optional[Hashable]        = None
    percorsi: Dict[str, List[Hashable]] = field(default_factory=dict) #all'id (stringa) è associata la lista (percorso)


# ============================================================
# LETTURA E COSTRUZIONE ISTANZA
# ============================================================

# Carica il file JSON e restituisce un dizionario con i dati dell'istanza
def carica_istanza(path: Path) -> Dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


# Determina la tipologia di un occasional driver (COD o NOD) leggendo
# il campo "type"
def tipologia_od(od: dict):
    raw   = str(od.get("type", "")).upper()

    if raw == "COD":
        return "COD"
    if raw == "NOD":
        return "NOD"

    raise ValueError(f"Tipo occasional driver non riconosciuto: {od}")


# Costruisce tutte le strutture dati del problema a partire dal dizionario JSON.
# I CD usano direttamente il nodo deposito (id 0) come origine e destinazione.
# Restituisce: nodi, id deposito, lista clienti C, lista ODE T,
#              dizionario drivers, dizionario costi di attivazione ODE
def costruisci_problema(data: dict):

    id_deposito = 0
    nodi = {}

    for nodo in data["customers"]:
        id_nodo = nodo["id"]
        dati_nodo = dict(nodo)

        nodi[id_nodo] = dati_nodo
    T     = sorted(data["occasional_depots"])
    set_T = set(T) #serve per creare un insieme, così è più semplice controllarne l'appartenenza

    # Clienti: tutti i nodi che non sono il deposito, non sono ODE e non sono nodi driver
    C = []

    for n in data["customers"]:
        id_nodo = n["id"]

        if id_nodo != id_deposito:
            if id_nodo not in set_T:
                if not n.get("is_driver_node", False):
                    C.append(id_nodo)

    drivers: Dict[str, Driver] = {}

    # Creazione dei Company Driver (CD): partono e tornano al deposito centrale
    for k in range(int(data["vehicle"]["number"])):
        id_cd = f"CD_{k}"

        drivers[id_cd] = Driver(
            id           = id_cd,
            tipologia    = "CD",
            origine      = id_deposito,
            destinazione = id_deposito,
            capacita     = float(data["vehicle"]["capacity"]),
            compenso     = COSTO_CD,
            max_fermate  = None,
            percorso     = [id_deposito, id_deposito],
        )

    # Creazione degli Occasional Driver (COD e NOD)
    for od in data["occasional_drivers"]:
        tipo = tipologia_od(od)

        drivers[od["id"]] = Driver(
            id           = od["id"],
            tipologia    = tipo,
            origine      = od["start_node"],
            destinazione = od["end_node"],
            capacita     = float(od["capacity"]),
            compenso     = COSTO_COD if tipo == "COD" else COSTO_NOD,
            max_fermate  = MAX_FERMATE_COD if tipo == "COD" else MAX_FERMATE_NOD,
            percorso     = [od["start_node"], od["end_node"]],
        )

    # Costo di attivazione per ogni ODE (letto dall'istanza)
    costo_ode = {}

    for j in T:
        costo_ode[j] = float(nodi[j]["activation_cost"])

    return nodi, id_deposito, C, T, drivers, costo_ode


# ============================================================
# FUNZIONI DI COSTO E TEMPO
# ============================================================

# Calcola la distanza euclidea tra due nodi dati i loro ID
def distanza(nodi, i, j):
    if i == j:
        return 0.0
    return math.hypot(nodi[i]["x"] - nodi[j]["x"], nodi[i]["y"] - nodi[j]["y"])


# Calcola la lunghezza totale di un percorso come somma delle distanze tra nodi consecutivi
def lunghezza_percorso(nodi, percorso):
    lunghezza_totale = 0.0

    for i in range(len(percorso) - 1):
        nodo_corrente = percorso[i]
        nodo_successivo = percorso[i + 1]

        distanza_arco = distanza(nodi, nodo_corrente, nodo_successivo)
        lunghezza_totale += distanza_arco

    return lunghezza_totale


# Calcola il costo di un percorso per un driver.
# Per i CD il costo è la lunghezza totale moltiplicata per il compenso.
# Per i COD il costo è la sola deviazione rispetto al percorso diretto (origine -> destinazione).
# Per i NOD il costo è la lunghezza totale moltiplicata per il compenso.
def costo_percorso(nodi, driver: Driver, percorso=None):
    if percorso is None:
        percorso = driver.percorso

    if len(percorso) <= 2: #se il percorso ha solo origine e destinazione il driver non sta facendo nessuna consegna utile per noi
        return 0.0

    lunghezza = lunghezza_percorso(nodi, percorso)

    if driver.tipologia == "COD": # al COD paghiamo solo la deviazione
        base = distanza(nodi, driver.origine, driver.destinazione) # percorso che avrebbe fatto comunque
        return driver.compenso * max(0.0, lunghezza - base) # compenso * deviazione, max così che la deviazione non sia negativa

    return driver.compenso * lunghezza


# Calcola i tempi di arrivo del driver in ogni nodo del percorso, rispettando le time windows.
# Restituisce un dizionario {nodo: tempo_arrivo}, oppure None se il percorso viola una time window.
def calcola_arrivi(nodi, percorso):
    if not USA_TIME_WINDOWS:
        return {nodo: 0.0 for nodo in percorso}

    t = float(nodi[percorso[0]].get("ready_time", 0.0)) #memorizza il ready_time del primo nodo.
    #Se il campo ready_time non esiste, usa 0 

    primo_nodo = percorso[0] # non è detto sia il deposito in quanto COD e NOD partono dalle proprie origini

    arrivi = {}
    arrivi[primo_nodo] = t

    for i in range(len(percorso) - 1):
        a, b = percorso[i], percorso[i + 1] #nodo corrente e nodo successivo
        t += distanza(nodi, a, b) # nel codice tempo e costo sono la stessa cosa

        ready = float(nodi[b].get("ready_time", 0.0))
        due   = float(nodi[b].get("due_time",   1e18))

        t = max(t, ready) # se il driver arriva presto, l'operazione comincia al ready_time, sennò ritorna none

        if t > due:
            return None

        arrivi[b] = t

    return arrivi


# ============================================================
# AMMISSIBILITA'
# ============================================================

# Restituisce tutte le assegnazioni che coinvolgono il driver con id d_id
# (come direct_driver, supplier_driver o delivery_driver)
def assegnazioni_driver(assegnazioni, d_id):
    risultato = []

    for a in assegnazioni.values():
        if a.tipologia == "direct" and a.direct_driver == d_id:
            risultato.append(a)
        elif a.tipologia == "transfer" and (a.supplier_driver == d_id or a.delivery_driver == d_id):
            risultato.append(a)

    return risultato


# Verifica che il percorso rispetti i vincoli di precedenza tra i nodi:
# - i COD non possono visitare clienti
# - i NOD non possono fare da supplier (depositare in ODE)
# - nelle consegne dirette, il deposito deve precedere il cliente
# - nei transfer, il deposito deve precedere l'ODE (per il supplier)
#   e l'ODE deve precedere il cliente (per il delivery driver)
def precedenze_ok(id_deposito, set_C, set_T, driver: Driver, percorso, assegnazioni) -> bool:
    if driver.tipologia == "COD": 
        for nodo in percorso:
            if nodo in set_C:
                return False

    for a in assegnazioni_driver(assegnazioni, driver.id):

        if a.tipologia == "direct":
            if driver.tipologia == "COD": #se l'assegnazione è diretta, il driver non può essere un COD
                return False
            if id_deposito not in percorso or a.cliente not in percorso: # un'assegnazione diretta parte dal deposito centrale e arriva al cliente
                return False
            if percorso.index(id_deposito) >= percorso.index(a.cliente): #precedenza del deposito rispetto al cliente
                return False

        if a.tipologia == "transfer":
            if a.supplier_driver == driver.id:
                if driver.tipologia == "NOD":
                    return False
                if id_deposito not in percorso or a.ode not in percorso:
                    return False
                if percorso.index(id_deposito) >= percorso.index(a.ode): 
                    return False

            if a.delivery_driver == driver.id:
                if driver.tipologia == "COD":
                    return False
                if a.ode not in percorso or a.cliente not in percorso:
                    return False
                if percorso.index(a.ode) >= percorso.index(a.cliente): #precedenza dell'ODE rispetto al cliente
                    return False

    return True


# Verifica la completa ammissibilità di un percorso per un driver:
# - il percorso inizia dall'origine e termina alla destinazione
# - non ci sono nodi interni ripetuti
# - il numero di fermate interne non supera il massimo consentito
# - il carico non supera la capacità
# - le precedenze tra nodi sono rispettate
# - le time windows sono rispettate
def percorso_ammissibile(nodi, id_deposito, set_C, set_T, driver: Driver, percorso, assegnazioni, nuovo_carico) -> bool:
    if percorso[0] != driver.origine or percorso[-1] != driver.destinazione:
        return False

    nodi_interni = []

    for posizione in range(1, len(percorso) - 1): #prende tutti i nodi tranne il primo e l'ultimo, cioè gli "interni"
        nodi_interni.append(percorso[posizione])

    if len(nodi_interni) != len(set(nodi_interni)): #elimina i duplicati
        return False

    if driver.max_fermate is not None and len(nodi_interni) > driver.max_fermate:
        return False

    if nuovo_carico > driver.capacita:
        return False

    if not precedenze_ok(id_deposito, set_C, set_T, driver, percorso, assegnazioni):
        return False

    if calcola_arrivi(nodi, percorso) is None:
        return False
    
    return True


# Verifica la sincronizzazione temporale di tutti i transfer attivi:
# il supplier deve arrivare all'ODE prima del delivery driver,
# così che il pacco sia disponibile al momento del prelievo.
# Il parametro route_override permette di testare percorsi candidati senza modificare i driver.
def sincronizzazione_transfer_ok(nodi, drivers, assegnazioni, route_override=None) -> bool:
    if route_override is None:
        route_override = {}

    for assegnazione in assegnazioni.values():

        if assegnazione.tipologia != "transfer":
            continue

        id_supplier = assegnazione.supplier_driver
        id_delivery = assegnazione.delivery_driver
        ode = assegnazione.ode

        # Qui sotto: se sto testando un nuovo percorso lo prendo da route_override, se il percorso esiste già lo prendo dal driver 
        if id_supplier in route_override: 
            percorso_supplier = route_override[id_supplier]
        else:
            percorso_supplier = drivers[id_supplier].percorso

        if id_delivery in route_override:
            percorso_delivery = route_override[id_delivery]
        else:
            percorso_delivery = drivers[id_delivery].percorso

        arrivi_supplier = calcola_arrivi(nodi, percorso_supplier)
        arrivi_delivery = calcola_arrivi(nodi, percorso_delivery)

        if arrivi_supplier is None: # segna che il percorso non è valido temporalmente
            return False

        if arrivi_delivery is None: # segna che il percorso non è valido temporalmente
            return False

        if ode not in arrivi_supplier: #il supplier deve passare dall'ODE per depositare il pacco
            return False

        if ode not in arrivi_delivery: #il delivery driver deve passare dall'ODE per ritirarlo
            return False

        tempo_deposito = arrivi_supplier[ode]
        tempo_ritiro = arrivi_delivery[ode]

        if tempo_deposito > tempo_ritiro:
            return False

    return True

# ============================================================
# INSERIMENTO
# ============================================================

# Verifica che i nodi della sequenza seq compaiano nel percorso
# e compaiano nell'ordine corretto (es. [ODE, cliente] per un transfer)
def ordine_rispettato(percorso, sequenza) -> bool:
    posizioni = []

    for nodo in sequenza:
        if nodo not in percorso:
            return False

        posizione_nodo = percorso.index(nodo)
        posizioni.append(posizione_nodo)

    for i in range(len(posizioni) - 1):
        posizione_corrente = posizioni[i]
        posizione_successiva = posizioni[i + 1]

        if posizione_corrente >= posizione_successiva:
            return False

    return True


# Trova il miglior inserimento di una sequenza di nodi (seq) nel percorso del driver.
# Genera tutte le posizioni di inserimento per ogni nodo della sequenza,
# filtra quelle ammissibili e restituisce il percorso con il minor delta di costo.
# Viene usato sia per consegne dirette (seq = [deposito, cliente])
# che per transfer (seq = [ODE] per il supplier, seq = [ODE, cliente] per il delivery driver).
def inserimento_migliore(nodi, id_deposito, set_C, set_T, driver: Driver, seq, assegnazioni, nuovo_carico):
    costo_attuale = costo_percorso(nodi, driver)

    percorsi_candidati = [driver.percorso.copy()]

    for fermata_da_inserire in seq:
        nuovi_percorsi = []

        for percorso_corrente in percorsi_candidati:

            if fermata_da_inserire in percorso_corrente:
                nuovi_percorsi.append(percorso_corrente) # se la fermata c'è, non la aggiungo di nuovo
            else:
                for posizione in range(1, len(percorso_corrente)): # se la fermata non c'è, la provo in tutte le posizioni del percorso
                    nuovo_percorso = percorso_corrente.copy()
                    nuovo_percorso.insert(posizione, fermata_da_inserire)
                    nuovi_percorsi.append(nuovo_percorso)

        percorsi_candidati = nuovi_percorsi # aggiorniamo la lista dei candidati

    percorso_migliore = None
    delta_migliore = math.inf #settiamo il delta a infinito così il primo percorso ammissibile avrà sicuramente un delta minore e diventerà il migliore

    for percorso in percorsi_candidati:

        if not percorso_ammissibile(
            nodi,
            id_deposito,
            set_C,
            set_T,
            driver,
            percorso,
            assegnazioni,
            nuovo_carico
        ):
            continue

        nuovo_costo = costo_percorso(nodi, driver, percorso)
        delta = nuovo_costo - costo_attuale

        if delta < delta_migliore:
            delta_migliore = delta
            percorso_migliore = percorso

    return percorso_migliore, delta_migliore



# ============================================================
# GREEDY
# ============================================================

# Restituisce l'insieme degli ODE attualmente attivi
# (ovvero quelli coinvolti in almeno un transfer nelle assegnazioni correnti)
def ode_attivi(assegnazioni):
    insieme_ode_attivi = set()

    for assegnazione in assegnazioni.values():

        if assegnazione.tipologia == "transfer":

            if assegnazione.ode is not None:
                insieme_ode_attivi.add(assegnazione.ode)

    return insieme_ode_attivi


# Calcola il costo totale della soluzione:
# somma dei costi di percorso di tutti i driver più i costi di attivazione degli ODE attivi
def costo_totale(nodi, drivers, assegnazioni, costo_ode):
    costo_driver = 0.0

    for driver in drivers.values():
        costo_driver += costo_percorso(nodi, driver)

    costo_attivazione_ode = 0.0
    ode_usati = ode_attivi(assegnazioni)

    for ode in ode_usati:
        costo_attivazione_ode += costo_ode[ode]

    costo_complessivo = costo_driver + costo_attivazione_ode

    return costo_complessivo


# Calcola un indice di difficoltà per il cliente c:
# clienti lontani dal deposito, con time window stretta o lontani dagli ODE
# vengono considerati più difficili e assegnati per primi.
def difficolta(nodi, id_deposito, T, cliente):
    ready_time = float(nodi[cliente].get("ready_time", 0.0))
    due_time = float(nodi[cliente].get("due_time", 1e18))

    ampiezza_time_window = due_time - ready_time

    if ampiezza_time_window < 1.0: # serve a evitare divisioni per zero o valori troppo piccoli
        ampiezza_time_window = 1.0

    distanza_dal_deposito = distanza(nodi, id_deposito, cliente) # è indicativo dell'indice di "difficoltà" del cliente

    if len(T) > 0:
        distanza_ode_piu_vicino = math.inf

        #Se ci sono ODE, li scorriamo tutti e teniamo quello più vicino al cliente.
        for ode in T:
            distanza_cliente_ode = distanza(nodi, ode, cliente)

            if distanza_cliente_ode < distanza_ode_piu_vicino:
                distanza_ode_piu_vicino = distanza_cliente_ode
    else:
        distanza_ode_piu_vicino = distanza_dal_deposito

    indice_difficolta = (
        2.0 * distanza_dal_deposito # aumenta la difficoltà
        + 100.0 / ampiezza_time_window # aumenta la difficoltà
        - 0.25 * distanza_ode_piu_vicino # riduce la difficoltà
    )

    return indice_difficolta

# Trova la mossa migliore (minor variazione di costo) per assegnare il cliente c.
# Valuta due tipologie di mossa:
#   - "direct": un CD o NOD consegna direttamente al cliente
#   - "transfer": un CD o COD deposita il pacco in un ODE,
#                 poi un CD o NOD lo preleva e lo consegna al cliente
# Tutti gli ODE disponibili vengono valutati per ogni cliente.
# Restituisce la MossaCandidata con il minor delta, oppure None se nessuna mossa è ammissibile
def trova_mossa_migliore(nodi, id_deposito, C, T, drivers, assegnazioni, costo_ode, cliente):
    set_C          = set(C)
    set_T          = set(T)
    dimensione     = float(nodi[cliente].get("demand", 1.0)) # domanda del cliente 
    set_ode_attivi = ode_attivi(assegnazioni)
    mossa_migliore = None

    # Consegna diretta: solo CD e NOD possono consegnare direttamente ai clienti
    for id_driver, driver in drivers.items(): # prova a servire il cliente direttamente con ogni driver
        if driver.tipologia == "COD": # eccetto i COD
            continue

        nuove_assegnazioni = dict(assegnazioni)
        nuove_assegnazioni[cliente] = Assegnazione("direct", cliente, direct_driver=id_driver) # assegnazione temporanea

        nuovo_percorso, delta = inserimento_migliore( # percorso temporaneo
            nodi, id_deposito, set_C, set_T, driver,
            [id_deposito, cliente], nuove_assegnazioni,
            driver.carico_corrente + dimensione
        ) # "riesci a inserire il cliente nel percorso di questo driver nel modo meno costoso possibile?"

        if nuovo_percorso is None:
            continue

        if not sincronizzazione_transfer_ok(nodi, drivers, nuove_assegnazioni, {id_driver: nuovo_percorso}):
            continue # nella consegna diretta non c'è il transfer, però si controlla che la nuova assegnazione non rompa eventuali transfer già presenti

        mossa = MossaCandidata(
            tipologia        = "direct",
            cliente          = cliente,
            variazione_costo = delta,
            direct_driver    = id_driver,
            percorsi         = {id_driver: nuovo_percorso}
        )

        if mossa_migliore is None or mossa.variazione_costo < mossa_migliore.variazione_costo:
            mossa_migliore = mossa

    # Transfer via ODE: il supplier (CD o COD) deposita il pacco,
    # il delivery driver (CD o NOD) lo preleva e lo consegna al cliente
    id_supplier = []
    id_delivery = []

    for id_driver, driver in drivers.items():
        if driver.tipologia == "CD" or driver.tipologia == "COD":
            id_supplier.append(id_driver)

        if driver.tipologia == "CD" or driver.tipologia == "NOD":
            id_delivery.append(id_driver)

    for ode in T:
        if ode in set_ode_attivi:
            costo_attivazione = 0.0 # se l'ode è attivo non pago di nuovo il costo fisso 
        else: 
            costo_attivazione = costo_ode[ode]

        for id_s in id_supplier:
            for id_d in id_delivery:
                if id_s == id_d:
                    continue

                driver_s = drivers[id_s]
                driver_d = drivers[id_d]

                nuove_assegnazioni = dict(assegnazioni)
                nuove_assegnazioni[cliente] = Assegnazione(
                    "transfer", cliente,
                    supplier_driver = id_s,
                    delivery_driver = id_d,
                    ode             = ode,
                )

                # Inserimento dell'ODE nel percorso del supplier
                percorso_s, delta_s = inserimento_migliore(
                    nodi, id_deposito, set_C, set_T, driver_s,
                    [id_deposito, ode], nuove_assegnazioni,
                    driver_s.carico_corrente + dimensione
                )

                if percorso_s is None:
                    continue

                # Inserimento della coppia (ODE, cliente) nel percorso del delivery driver
                percorso_d, delta_d = inserimento_migliore(
                    nodi, id_deposito, set_C, set_T, driver_d,
                    [ode, cliente], nuove_assegnazioni,
                    driver_d.carico_corrente + dimensione
                )

                if percorso_d is None:
                    continue

                percorsi_nuovi = {id_s: percorso_s, id_d: percorso_d}

                if not sincronizzazione_transfer_ok(nodi, drivers, nuove_assegnazioni, percorsi_nuovi):
                    continue

                mossa = MossaCandidata(
                    tipologia        = "transfer",
                    cliente          = cliente,
                    variazione_costo = delta_s + delta_d + costo_attivazione,
                    supplier_driver  = id_s,
                    delivery_driver  = id_d,
                    ode              = ode,
                    percorsi         = percorsi_nuovi
                )

                if mossa_migliore is None or mossa.variazione_costo < mossa_migliore.variazione_costo:
                    mossa_migliore = mossa

    return mossa_migliore


# Applica una mossa candidata: aggiorna i percorsi, i carichi e le assegnazioni dei driver coinvolti
def applica_mossa(nodi, drivers, assegnazioni, mossa: MossaCandidata):
    cliente = mossa.cliente

    if "demand" in nodi[cliente]:
        dimensione = float(nodi[cliente]["demand"])
    else:
        dimensione = 1.0

    for id_driver, percorso in mossa.percorsi.items():
        drivers[id_driver].percorso = percorso # aggiorna i percorsi dei driver coinvolti nella mossa

    if mossa.tipologia == "direct":
        drivers[mossa.direct_driver].carico_corrente += dimensione
        assegnazioni[mossa.cliente] = Assegnazione(
            "direct", mossa.cliente, direct_driver=mossa.direct_driver
        )

    else:
        drivers[mossa.supplier_driver].carico_corrente += dimensione
        drivers[mossa.delivery_driver].carico_corrente += dimensione
        assegnazioni[mossa.cliente] = Assegnazione(
            "transfer", mossa.cliente,
            supplier_driver = mossa.supplier_driver,
            delivery_driver = mossa.delivery_driver,
            ode             = mossa.ode,
        )


# Esegue l'euristica greedy: ordina i clienti per difficoltà decrescente
# e, per ciascuno, applica la mossa migliore trovata da trova_mossa_migliore.
# Restituisce il dizionario delle assegnazioni finali.
def euristica_greedy(nodi, id_deposito, C, T, drivers, costo_ode):
    assegnazioni = {}

    # Ordina i clienti per difficoltà decrescente
    ordine = sorted(C, key=lambda c: difficolta(nodi, id_deposito, T, c), reverse=True)

    for cliente in ordine:
        mossa = trova_mossa_migliore(nodi, id_deposito, C, T, drivers, assegnazioni, costo_ode, cliente)

        if mossa is not None:
            applica_mossa(nodi, drivers, assegnazioni, mossa)

    return assegnazioni


# ============================================================
# 2-OPT
# ============================================================

# Applica una singola passata di 2-opt su ogni percorso dei driver.
# Per ogni coppia di archi (i, i+1) e (j, j+1) nel percorso,
# inverte il segmento intermedio e accetta la modifica solo se
# il costo diminuisce e il percorso rimane ammissibile
# (inclusa la sincronizzazione dei transfer).
def ottimizzazione_2opt(nodi, id_deposito, C, T, drivers, assegnazioni):
    set_C = set(C)
    set_T = set(T)

    for id_driver, driver in drivers.items(): # si prende un driver alla volta e si prova a migliorarne il percorso
        percorso = driver.percorso

        if len(percorso) <= 4: # salta i percorsi corti
            continue

        percorso_migliore = percorso #all'inizio quelli correnti
        costo_migliore    = costo_percorso(nodi, driver)

        # I cicli for non partono da 0 e non arrivano all’ultimo nodo perché origine e destinazione devono rimanere fisse.
        for i in range(1, len(percorso) - 2):
            for j in range(i + 1, len(percorso) - 1):
                # Parte dal percorso prima del segmento che vogliamo invertire
                parte_prima = percorso[:i]

                # Segmento interno del percorso compreso tra le posizioni i e j
                segmento_da_invertire = percorso[i:j + 1]

                # Invertiamo l'ordine dei nodi in quel segmento
                segmento_invertito = list(reversed(segmento_da_invertire))

                # Parte del percorso dopo il segmento invertito
                parte_dopo = percorso[j + 1:]

                # Ricostruiamo il nuovo percorso candidato
                candidato = parte_prima + segmento_invertito + parte_dopo

                if not percorso_ammissibile(nodi, id_deposito, set_C, set_T, driver, candidato, assegnazioni, driver.carico_corrente):
                    continue

                if not sincronizzazione_transfer_ok(nodi, drivers, assegnazioni, {id_driver: candidato}):
                    continue

                costo_cand = costo_percorso(nodi, driver, candidato)

                if costo_cand < costo_migliore:
                    costo_migliore    = costo_cand
                    percorso_migliore = candidato

        driver.percorso = percorso_migliore


# ============================================================
# STAMPA
# ============================================================

# Stampa la soluzione completa: percorsi, carichi, costi per driver,
# dettaglio delle consegne dirette, dei depositi in ODE e dei prelievi da ODE,
# e il costo totale finale.
def stampa_soluzione(nodi, id_deposito, C, T, drivers, assegnazioni, costo_ode, tempo_esecuzione):
    print("=" * 72)
    print("GREEDY + 2-OPT  -  CROWD-SHIPPING CON ODE")
    print("=" * 72)
    print(f"Clienti: {C}")
    print(f"ODE: {T}")
    print(f"ODE attivi: {sorted(ode_attivi(assegnazioni), key=lambda x: str(x))}")
    print(f"Tempo di esecuzione: {tempo_esecuzione:.4f} secondi")
    print(f"Costo totale euristico: {costo_totale(nodi, drivers, assegnazioni, costo_ode):.4f}")
    print("=" * 72)

    for id_driver, driver in drivers.items():
        assegn_driver = assegnazioni_driver(assegnazioni, id_driver)

        if not assegn_driver:
            continue

        print(f"\nDriver {id_driver} ({driver.tipologia})")
        print("  Percorso:", " -> ".join(map(str, driver.percorso)))
        print(f"  Carico: {driver.carico_corrente:.2f} / {driver.capacita:.2f}")
        print(f"  Costo percorso: {costo_percorso(nodi, driver):.4f}")

        dirette  = [a.cliente for a in assegn_driver if a.tipologia == "direct"   and a.direct_driver    == id_driver]
        depositi = [(a.cliente, a.ode) for a in assegn_driver if a.tipologia == "transfer" and a.supplier_driver == id_driver]
        prelievi = [(a.cliente, a.ode) for a in assegn_driver if a.tipologia == "transfer" and a.delivery_driver == id_driver]

        if dirette:
            print("  Consegne dirette:", sorted(dirette, key=lambda x: str(x)))
        if depositi:
            print("  Depositi in ODE:", sorted(depositi, key=lambda x: (str(x[0]), str(x[1]))))
        if prelievi:
            print("  Prelievi da ODE e consegne:", sorted(prelievi, key=lambda x: (str(x[0]), str(x[1]))))

    clienti_non_assegnati = [c for c in C if c not in assegnazioni]
    if clienti_non_assegnati:
        print("\n" + "=" * 72)
        print("CLIENTI NON ASSEGNATI")
        print("=" * 72)
        print(sorted(clienti_non_assegnati, key=lambda x: str(x)))


# ============================================================
# MAIN
# ============================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description="Greedy + 2-opt heuristic for the crowd-shipping problem with occasional depots."
    )
    parser.add_argument(
        "--instance",
        type=Path,
        default=DEFAULT_INSTANCE,
        help="Path to the JSON instance file. Default: instances/RC101_hard.json",
    )
    parser.add_argument(
        "--no-time-windows",
        action="store_true",
        help="Disable time-window feasibility checks.",
    )
    return parser.parse_args()


def main():
    global USA_TIME_WINDOWS

    args = parse_args()
    USA_TIME_WINDOWS = not args.no_time_windows
    data = carica_istanza(args.instance)

    t0 = time.perf_counter()

    nodi, id_deposito, C, T, drivers, costo_ode = costruisci_problema(data)
    assegnazioni = euristica_greedy(nodi, id_deposito, C, T, drivers, costo_ode)
    ottimizzazione_2opt(nodi, id_deposito, C, T, drivers, assegnazioni)

    tempo_esecuzione = time.perf_counter() - t0

    stampa_soluzione(nodi, id_deposito, C, T, drivers, assegnazioni, costo_ode, tempo_esecuzione)


if __name__ == "__main__":
    main()
