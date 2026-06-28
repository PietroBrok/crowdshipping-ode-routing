from __future__ import annotations

"""Exact MILP model for a crowd-shipping problem with occasional depots.

The model is implemented with Gurobi and is intended mainly for the small
validation instance or for environments with a valid Gurobi installation and
license.
"""

import argparse
import json
import math
from pathlib import Path

try:
    import gurobipy as gp
    from gurobipy import GRB
except ImportError as exc:
    raise SystemExit(
        "This script requires gurobipy. Install it with `pip install gurobipy` "
        "and make sure a valid Gurobi license is available."
    ) from exc


# ---------------------------------------------------------------------------
# 0. PARAMETRI UTENTE
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INSTANCE = ROOT_DIR / "instances" / "RC101_hard.json"
OUTPUT_DIR = ROOT_DIR / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Exact Gurobi MILP model for the crowd-shipping problem with occasional depots."
    )
    parser.add_argument(
        "--instance",
        type=Path,
        default=DEFAULT_INSTANCE,
        help="Path to the JSON instance file. Default: instances/RC101_hard.json",
    )
    parser.add_argument(
        "--time-limit",
        type=float,
        default=1200,
        help="Maximum Gurobi optimization time in seconds.",
    )
    parser.add_argument(
        "--no-time-windows",
        action="store_true",
        help="Disable time-window constraints.",
    )
    return parser.parse_args()


ARGS = parse_args()
JSON_PATH = ARGS.instance

# Limite massimo di tempo per Gurobi, in secondi
TIME_LIMIT = ARGS.time_limit

# Se True, il modello impone il rispetto delle finestre temporali
USE_TIME_WINDOWS = not ARGS.no_time_windows

# Costo unitario dei company driver.
# Nel JSON sono presenti i compensation_rate degli occasional driver,
# ma non il costo dei company driver.
CD_COST = 1.0

# Grande M per i vincoli temporali
M_val = 10000


# ---------------------------------------------------------------------------
# UTILITY
# ---------------------------------------------------------------------------

def ordered_unique(values):
    """
    Rimuove i duplicati mantenendo l'ordine originale.

    Serve perché in più punti costruiamo liste come [sd] + N oppure N + [td].
    Usare un set sarebbe più breve, ma perderebbe l'ordine dei nodi.
    """
    return list(dict.fromkeys(values))


def normalize_od_kind(od):
    """
    Restituisce la tipologia dell'occasional driver: 'COD' oppure 'NOD'.

    Nel nostro JSON il campo usato è sempre 'type'.
    """
    tipo = str(od["type"]).strip().upper()

    if tipo == "COD":
        return "COD"

    if tipo == "NOD":
        return "NOD"

    raise ValueError(
        f"Tipo occasional driver non riconosciuto per {od.get('id')}: {tipo}. "
        "Usa type='COD' oppure type='NOD'."
    )


def package_size(c):
    """
    Restituisce la domanda del cliente c.

    Nel nostro caso ogni cliente corrisponde a un pacco e la dimensione del pacco
    coincide con il campo 'demand' letto dal JSON.
    """
    domanda = node_data[c]["demand"]
    return float(domanda)


# ---------------------------------------------------------------------------
# 1. CARICAMENTO ISTANZA
# ---------------------------------------------------------------------------

with JSON_PATH.open(encoding="utf-8") as f:
    data = json.load(f)


# ---------------------------------------------------------------------------
# 2. INSIEMI
# ---------------------------------------------------------------------------
s0 = 0

# ODE letti dal JSON.
# Usiamo un set perché serve spesso controllare se un nodo è un ODE.
ode_ids = set(data["occasional_depots"])

# Dizionario dei nodi:
# chiave = id del nodo
# valore = dati del nodo
node_data = {}

for nodo in data["customers"]:
    id_nodo = nodo["id"]
    node_data[id_nodo] = dict(nodo)


# C = clienti reali.
# Sono tutti i nodi che:
# - non sono il deposito centrale s0
# - non sono ODE
# - non sono nodi tecnici di partenza/arrivo dei driver
C = []

for nodo in data["customers"]:
    id_nodo = nodo["id"]

    is_deposito = id_nodo == s0
    is_ode = id_nodo in ode_ids
    is_driver_node = nodo.get("is_driver_node", False)

    if not is_deposito and not is_ode and not is_driver_node:
        C.append(id_nodo)


# T = occasional depots.
T = sorted(ode_ids)


# N = insieme operativo dei nodi:
# deposito centrale + clienti reali + ODE.
# Qui non serve ordered_unique perché C esclude già s0 e T.
N = [s0] + C + T


# K = company driver.
# Il numero di company driver viene letto direttamente dal JSON.
num_cd = int(data["vehicle"]["number"])

K = []

for k in range(num_cd):
    K.append(f"CD_{k}")


# O1 = COD
# O2 = NOD
O1 = []
O2 = []

for od in data["occasional_drivers"]:
    kind = normalize_od_kind(od)

    if kind == "COD":
        O1.append(od["id"])

    elif kind == "NOD":
        O2.append(od["id"])


# O = tutti gli occasional driver
O = O1 + O2

# D_all = tutti i driver disponibili
D_all = K + O


# ---------------------------------------------------------------------------
# 3. PARAMETRI DRIVER
# ---------------------------------------------------------------------------

driver_params = {}


# Company driver.
# Nel paper ogni driver ha una propria origine s_d e una propria destinazione t_d.
# Per i company driver creiamo due nodi tecnici, START e END, co-localizzati
# con il deposito centrale s0.
for k in K:
    sd = f"{k}_START"
    td = f"{k}_END"

    # I nodi tecnici dei company driver hanno le stesse coordinate del deposito.
    node_data[sd] = dict(node_data[s0])
    node_data[td] = dict(node_data[s0])

    node_data[sd]["id"] = sd
    node_data[td]["id"] = td

    driver_params[k] = {
        "origin": sd,
        "dest": td,
        "capacity": float(data["vehicle"]["capacity"]),
        "max_detour": None,
        "comp_rate": CD_COST,
        "kind": "CD",
    }


# Occasional driver.
# Per COD e NOD leggiamo origine, destinazione, capacità, compenso
# e massimo numero di deviazioni direttamente dal JSON.
for od in data["occasional_drivers"]:
    od_id = od["id"]
    kind = normalize_od_kind(od)

    sd = od["start_node"]
    td = od["end_node"]

    driver_params[od_id] = {
        "origin": sd,
        "dest": td,
        "capacity": float(od["capacity"]),
        "max_detour": int(od["max_detour_ratio"]),
        "comp_rate": float(od["compensation_rate"]),
        "kind": kind,
    }


# Costo di attivazione degli ODE.
# Prima proviamo a leggere il costo dal nodo ODE.
# Se non c'è, usiamo il valore generale presente nel JSON.
ode_activation_cost = {}

for j in T:
    ode_activation_cost[j] = float(data["ode_activation_cost"])


# ---------------------------------------------------------------------------
# 4. CHECK PARAMETRI
# ---------------------------------------------------------------------------

domanda_totale = 0

for c in C:
    domanda_cliente = package_size(c)
    domanda_totale += domanda_cliente


capacita_cd = 0

for d in K:
    capacita_driver = driver_params[d]["capacity"]
    capacita_cd += capacita_driver


capacita_cod = 0

for d in O1:
    capacita_driver = driver_params[d]["capacity"]
    capacita_cod += capacita_driver


capacita_nod = 0

for d in O2:
    capacita_driver = driver_params[d]["capacity"]
    capacita_nod += capacita_driver

capacita_totale = capacita_cd + capacita_cod + capacita_nod

# La consegna finale ai clienti può essere fatta solo da CD e NOD.
# I COD possono rifornire gli ODE, ma non consegnare direttamente ai clienti.
capacita_finale = capacita_cd + capacita_nod


# Compensi unitari degli occasional driver, letti dal JSON
compensi_od = {}

for d in O:
    compensi_od[d] = driver_params[d]["comp_rate"]


# Numero massimo di deviazioni degli occasional driver, letto dal JSON
max_deviazioni_od = {}

for d in O:
    max_deviazioni_od[d] = driver_params[d]["max_detour"]


print("=" * 70)
print(f"Istanza: {JSON_PATH}")
print(f"Clienti: {len(C)} | ODE: {len(T)} | Driver totali: {len(D_all)}")
print(f"Domanda totale clienti/pacchi: {domanda_totale}")

print(f"Capacità CD: {capacita_cd}")
print(f"Capacità COD: {capacita_cod}")
print(f"Capacità NOD: {capacita_nod}")
print(f"Capacità totale disponibile: {capacita_totale}")
print(f"Capacità finale CD+NOD: {capacita_finale}")

print(f"Costo attivazione ODE: {ode_activation_cost}")
print(f"Costo unitario CD: {CD_COST}")
print(f"Compensi unitari OD: {compensi_od}")
print(f"Max deviazioni OD: {max_deviazioni_od}")
print(f"Time windows attive: {USE_TIME_WINDOWS}")

if capacita_finale < domanda_totale:
    print("ATTENZIONE: capacità finale CD+NOD insufficiente per servire tutti i clienti.")

print("=" * 70)


# ---------------------------------------------------------------------------
# 5. COSTI E TEMPI
# ---------------------------------------------------------------------------

def euclidean(i, j):
    if i == j:
        return 0.0

    xi, yi = node_data[i]["x"], node_data[i]["y"]
    xj, yj = node_data[j]["x"], node_data[j]["y"]

    return math.hypot(xi - xj, yi - yj)


ALL_NODES_EXT = list(N)

for d in D_all:
    origine = driver_params[d]["origin"]
    destinazione = driver_params[d]["dest"]

    if origine not in ALL_NODES_EXT:
        ALL_NODES_EXT.append(origine)

    if destinazione not in ALL_NODES_EXT:
        ALL_NODES_EXT.append(destinazione)

c_cost = {
    (i, j): euclidean(i, j)
    for i in ALL_NODES_EXT
    for j in ALL_NODES_EXT
    if i != j
}

# Nelle istanze euclidee usiamo t_ij = c_ij.
t_time = c_cost


# ---------------------------------------------------------------------------
# 6. MODELLO
# ---------------------------------------------------------------------------

model = gp.Model("CrowdShipping_ODE")

model.Params.TimeLimit = TIME_LIMIT
model.Params.Heuristics = 0.0
#model.Params.Presolve = 2


# ---------------------------------------------------------------------------
# 7. VARIABILI DEL PAPER
# ---------------------------------------------------------------------------

# x^d_ij, con i in N U {s_d}, j in N U {t_d}.
x = {}

for d in D_all:
    sd = driver_params[d]["origin"]
    td = driver_params[d]["dest"]

    sources = ordered_unique([sd] + N) # crea l'insieme di tutti i nodi da cui può uscire un arco
    sinks = ordered_unique(N + [td]) # crea l'insieme di tutti i nodi in cui può entrare un arco

    for i in sources:
        for j in sinks:
            if i == j: # evita archi da un nodo a sé stesso
                continue
            if j == sd: # evita archi che tornano all'origine tecnica del driver
                continue
            if i == td: # evita archi che escono dalla destinazione finale
                continue

            # Il driver non usato e' rappresentato da nessun arco uscente da s_d.
            # L'arco diretto s_d -> t_d non e' necessario per la formulazione.
            if i == sd and j == td: # evita l'arco diretto
                continue
            
            # Crea tot variabili quanti sono i percorsi ammissibili (e con un senso logico) del driver (cicla il for)
            x[d, i, j] = model.addVar( 
                vtype=GRB.BINARY,
                name=f"x_{d}_{i}_{j}",
            )

# y^{dc}_ij, con i,j in N.
y = {}

for d in D_all:
    for c in C:
        for i in N:
            for j in N:
                if i == j: # se l'arco gira su sé stesso
                    continue 
                if (d, i, j) not in x: # se il driver non percorre quell'arco
                    continue

                y[d, c, i, j] = model.addVar(
                    vtype=GRB.BINARY,
                    name=f"y_{d}_{c}_{i}_{j}",
                )

# sigma[j] vale 1 se l'ODE j viene attivato, 0 altrimenti.
sigma = {}

for j in T:
    sigma[j] = model.addVar(
        vtype=GRB.BINARY,
        name=f"sigma_{j}"
    )

# alpha_i^d, per i in N U {t_d}. Non creiamo alpha su s_d.
# tempo di arrivo del driver d al nodo i
alpha = {}

for d in D_all:
    td = driver_params[d]["dest"]

    for i in ordered_unique(N + [td]):
        alpha[d, i] = model.addVar(
            lb=0,
            ub=M_val,
            vtype=GRB.CONTINUOUS,
            name=f"alpha_{d}_{i}",
        )

# beta_j^c, per j in T.
# tempo di disponibilità del pacco c all'ODE j
beta = {}

for c in C:
    for j in T:
        beta[c, j] = model.addVar(
            lb=0,
            ub=M_val,
            vtype=GRB.CONTINUOUS,
            name=f"beta_{c}_{j}",
        )

model.update()


# ---------------------------------------------------------------------------
# 8. ESPRESSIONI UTILI
# ---------------------------------------------------------------------------

# Conta quanti archi escono dal nodo origine del driver d
def outgoing_from_origin_expr(d):
    sd = driver_params[d]["origin"]
    return gp.quicksum(
        x[d, sd, j]
        for j in N
        if (d, sd, j) in x
    )

# Conta quanti archi del driver d entrano nel nodo node
def incoming_expr(d, node):
    sd = driver_params[d]["origin"]
    return gp.quicksum(
        x[d, i, node]
        for i in ordered_unique([sd] + N)
        if (d, i, node) in x
    )

# Conta quanti archi del driver d escono dal nodo node
def outgoing_expr(d, node):
    td = driver_params[d]["dest"]
    return gp.quicksum(
        x[d, node, j]
        for j in ordered_unique(N + [td])
        if (d, node, j) in x
    )

# Conta tutto il flusso del pacco c che entra nel nodo node, considerando tutti i driver
def incoming_y_all(c, node):
    return gp.quicksum(
        y[d, c, i, node]
        for d in D_all
        for i in N
        if (d, c, i, node) in y
    )

# Conta tutto il flusso del pacco c che esce dal nodo node, considerando tutti i driver
def outgoing_y_all(c, node):
    return gp.quicksum(
        y[d, c, node, j]
        for d in D_all
        for j in N
        if (d, c, node, j) in y
    )

# Conta tutto il flusso del pacco c che entra nel nodo node, considerando un certo driver d
def incoming_y_driver(d, c, node):
    return gp.quicksum(
        y[d, c, i, node]
        for i in N
        if (d, c, i, node) in y
    )

# Conta tutto il flusso del pacco c che esce dal nodo node, considerando un certo driver d
def outgoing_y_driver(d, c, node):
    return gp.quicksum(
        y[d, c, node, j]
        for j in N
        if (d, c, node, j) in y
    )


# ---------------------------------------------------------------------------
# 9. FUNZIONE OBIETTIVO DEL PAPER
# ---------------------------------------------------------------------------

obj = gp.LinExpr()

# Routing cost di CD, COD, NOD sugli archi percorsi.
for (d, i, j), var in x.items():
    rho = driver_params[d]["comp_rate"]
    obj += rho * c_cost[i, j] * var

# Compensation COD sulla deviazione dal percorso diretto s_d -> t_d.
for d in O1:
    sd = driver_params[d]["origin"]
    td = driver_params[d]["dest"]
    rho = driver_params[d]["comp_rate"]

    obj -= rho * c_cost[sd, td] * outgoing_from_origin_expr(d)

# Costo attivazione ODE.
for j in T:
    obj += ode_activation_cost[j] * sigma[j]

model.setObjective(obj, GRB.MINIMIZE)


# ---------------------------------------------------------------------------
# PAPER (2) - Ogni nodo in N visitato al piu' una volta da ogni driver
# ---------------------------------------------------------------------------

for d in D_all:
    for node in N:
        model.addConstr(
            incoming_expr(d, node) <= 1,
            name=f"c2_visit_once_{d}_{node}",
        )


# ---------------------------------------------------------------------------
# PAPER (3) - COD non visitano clienti
# ---------------------------------------------------------------------------

for d in O1:
    sd = driver_params[d]["origin"]

    for i in ordered_unique([sd] + N):
        for c in C:
            if (d, i, c) in x:
                model.addConstr(
                    x[d, i, c] == 0,
                    name=f"c3_cod_no_customer_{d}_{i}_{c}",
                )


# ---------------------------------------------------------------------------
# PAPER (4) - Ogni driver lascia la propria origine al piu' una volta
# ---------------------------------------------------------------------------

for d in D_all:
    model.addConstr(
        outgoing_from_origin_expr(d) <= 1,
        name=f"c4_origin_departure_{d}",
    )


# ---------------------------------------------------------------------------
# PAPER (5) - Conservazione del flusso del driver su N
# ---------------------------------------------------------------------------

for d in D_all:
    for node in N:
        model.addConstr(
            incoming_expr(d, node) - outgoing_expr(d, node) == 0,
            name=f"c5_driver_flow_{d}_{node}",
        )


# ---------------------------------------------------------------------------
# PAPER (6) - Numero massimo di deviazioni per COD/NOD
# ---------------------------------------------------------------------------

for d in O:
    sd = driver_params[d]["origin"]
    delta = driver_params[d]["max_detour"]

    detour_expr = gp.quicksum(
        x[d, i, j]
        for i in ordered_unique([sd] + N)
        for j in N
        if (d, i, j) in x
    )

    model.addConstr(
        detour_expr <= delta,
        name=f"c6_detour_{d}",
    )


# ---------------------------------------------------------------------------
# PAPER (7) - Capacita' dei veicoli
# ---------------------------------------------------------------------------

for d in D_all:
    Wd = driver_params[d]["capacity"]

    for i in N:
        for j in N:
            if i == j:
                continue
            if (d, i, j) not in x:
                continue

            model.addConstr(
                gp.quicksum(
                    package_size(c) * y[d, c, i, j]
                    for c in C
                    if (d, c, i, j) in y
                )
                <= Wd,
                name=f"c7_capacity_{d}_{i}_{j}",
            )


# ---------------------------------------------------------------------------
# PAPER (8) - Ogni pacco esce da s0 una volta
# ---------------------------------------------------------------------------

for c in C:
    model.addConstr(
        gp.quicksum(
            y[d, c, s0, j]
            for d in D_all
            for j in N
            if j != s0 and (d, c, s0, j) in y
        )
        == 1,
        name=f"c8_package_leaves_s0_{c}",
    )


# ---------------------------------------------------------------------------
# PAPER (9) - Nessun pacco torna a s0
# ---------------------------------------------------------------------------

for c in C:
    model.addConstr(
        gp.quicksum(
            y[d, c, i, s0]
            for d in D_all
            for i in N
            if i != s0 and (d, c, i, s0) in y
        )
        == 0,
        name=f"c9_no_return_s0_{c}",
    )


# ---------------------------------------------------------------------------
# PAPER (10) - NOD non riforniscono ODE
# ---------------------------------------------------------------------------

for d in O2:
    for j in T:
        model.addConstr(
            gp.quicksum(
                y[d, c, i, j]
                for c in C
                for i in N
                if (d, c, i, j) in y
            )
            == 0,
            name=f"c10_nod_no_supply_ode_{d}_{j}",
        )


# ---------------------------------------------------------------------------
# PAPER (11) - Linking y <= x
# ---------------------------------------------------------------------------

for (d, c, i, j), yvar in y.items():
    model.addConstr(
        yvar <= x[d, i, j],
        name=f"c11_y_le_x_{d}_{c}_{i}_{j}",
    )


# ---------------------------------------------------------------------------
# PAPER (12) - Conservazione globale del flusso pacco
# ---------------------------------------------------------------------------

for c in C:
    for node in N:
        if node == c or node == s0:
            continue

        model.addConstr(
            incoming_y_all(c, node) - outgoing_y_all(c, node) == 0,
            name=f"c12_package_flow_{c}_{node}",
        )


# ---------------------------------------------------------------------------
# PAPER (13) - Nessun cliente come ODE di transshipment
# ---------------------------------------------------------------------------

for d in D_all:
    for c in C:
        for node in C:
            if node == c:
                continue

            model.addConstr(
                incoming_y_driver(d, c, node) - outgoing_y_driver(d, c, node) == 0,
                name=f"c13_no_customer_transshipment_{d}_{c}_{node}",
            )


# ---------------------------------------------------------------------------
# PAPER (14) - Attivazione ODE
# ---------------------------------------------------------------------------

for j in T:
    model.addConstr(
        M_val * sigma[j]
        >= gp.quicksum(
            y[d, c, j, i]
            for d in D_all
            for c in C
            for i in N
            if i != s0 and i != j and (d, c, j, i) in y
        ),
        name=f"c14_activate_ode_{j}",
    )


# ---------------------------------------------------------------------------
# PAPER (15) - Propagazione dei tempi
# ---------------------------------------------------------------------------
# Applicata agli archi con origine i in N e destinazione j in N U {t_d}.
# Non si applica agli archi s_d -> i, che sono gestiti da (16).
# ---------------------------------------------------------------------------

for (d, i, j), var in x.items():
    if i not in N:
        continue

    model.addConstr(
        alpha[d, i]
        + t_time[i, j]
        - M_val * (1 - var)
        <= alpha[d, j],
        name=f"c15_time_{d}_{i}_{j}",
    )


# ---------------------------------------------------------------------------
# PAPER (16) - Tempo minimo di arrivo partendo da s_d
# ---------------------------------------------------------------------------
# Lettura implementativa:
# se i e' visitato, incluso il caso in cui sia il primo nodo dopo s_d,
# allora alpha_i^d >= e_d + t_{s_d,i}.
# ---------------------------------------------------------------------------

for d in D_all:
    sd = driver_params[d]["origin"]
    e_d = float(node_data[sd].get("ready_time", 0.0))

    for i in N:
        model.addConstr(
            alpha[d, i]
            >= e_d
            + t_time[sd, i]
            - M_val
            * (
                1
                - gp.quicksum(
                    x[d, j, i]
                    for j in ordered_unique([sd] + N)
                    if (d, j, i) in x
                )
            ),
            name=f"c16_min_arrival_{d}_{i}",
        )


# ---------------------------------------------------------------------------
# PAPER (17) - Due time della destinazione del driver
# ---------------------------------------------------------------------------

for d in D_all:
    td = driver_params[d]["dest"]
    model.addConstr(
        alpha[d, td] <= float(node_data[td].get("due_time", M_val)),
        name=f"c17_due_dest_{d}",
    )


# ---------------------------------------------------------------------------
# PAPER (18) - Time windows dei nodi
# ---------------------------------------------------------------------------
# Applicato a i in N U {t_d}, non a s_d.
# ---------------------------------------------------------------------------

for d in D_all:
    td = driver_params[d]["dest"]

    for node in ordered_unique(N + [td]):
        model.addConstr(
            alpha[d, node] >= float(node_data[node].get("ready_time", 0.0)),
            name=f"c18_ready_{d}_{node}",
        )
        model.addConstr(
            alpha[d, node] <= float(node_data[node].get("due_time", M_val)),
            name=f"c18_due_{d}_{node}",
        )


# ---------------------------------------------------------------------------
# PAPER (19) - Disponibilita' del pacco presso ODE dopo deposito
# ---------------------------------------------------------------------------

for d in D_all:
    for c in C:
        for j in T:
            model.addConstr(
                alpha[d, j]
                - M_val
                * (
                    1
                    - gp.quicksum(
                        y[d, c, i, j]
                        for i in N
                        if (d, c, i, j) in y
                    )
                )
                <= beta[c, j],
                name=f"c19_beta_after_deposit_{d}_{c}_{j}",
            )


# ---------------------------------------------------------------------------
# PAPER (20) - Pickup da ODE dopo disponibilita' beta
# ---------------------------------------------------------------------------

for d in D_all:
    for c in C:
        for j in T:
            model.addConstr(
                beta[c, j]
                <= alpha[d, j]
                + M_val
                * (
                    1
                    - gp.quicksum(
                        y[d, c, j, i]
                        for i in N
                        if i != s0 and (d, c, j, i) in y
                    )
                ),
                name=f"c20_pickup_after_beta_{d}_{c}_{j}",
            )


# ---------------------------------------------------------------------------
# 10. OTTIMIZZAZIONE
# ---------------------------------------------------------------------------

print("=" * 70)
print("AVVIO OTTIMIZZAZIONE MILP - CROWD SHIPPING CON ODE")
print("=" * 70)

print(f"Istanza: {JSON_PATH}")
print(f"Clienti reali C: {C}")
print(f"ODE T: {T}")
print(f"Company driver K: {K}")
print(f"COD O1: {O1}")
print(f"NOD O2: {O2}")
print(f"Tutti i driver D_all: {D_all}")
print(f"Nodi operativi N = [s0] + C + T: {N}")

print("-" * 70)
print("Dimensione del modello")
print(f"Variabili x: {len(x)}")
print(f"Variabili y: {len(y)}")
print(f"Variabili sigma: {len(sigma)}")
print(f"Variabili alpha: {len(alpha)}")
print(f"Variabili beta: {len(beta)}")

print("-" * 70)
print("Parametri principali")
print(f"Time limit: {TIME_LIMIT} secondi")
print(f"Time windows attive: {USE_TIME_WINDOWS}")
print(f"Costo unitario CD: {CD_COST}")
print(f"Grande M: {M_val}")

print("-" * 70)
print("Inizio ottimizzazione...")
print("=" * 70)

model.optimize()


# ---------------------------------------------------------------------------
# 11. STAMPA RISULTATI
# ---------------------------------------------------------------------------

if model.status == GRB.OPTIMAL or model.SolCount > 0:
    print("\n" + "=" * 70)
    print("SOLUZIONE TROVATA")
    print("=" * 70)
    print(f"Status Gurobi: {model.status}")
    print(f"Soluzioni trovate: {model.SolCount}")
    print(f"Costo totale: {model.ObjVal:.4f}")

    if model.status == GRB.TIME_LIMIT:
        print("Nota: time limit raggiunto, ma almeno una soluzione ammissibile e' stata trovata.")

    print("=" * 70)

    active_odes = [j for j in T if sigma[j].X > 0.5]
    print(f"ODE attivati: {active_odes}")
    print(f"Costo attivazione ODE: {sum(ode_activation_cost[j] for j in active_odes):.4f}")

    for d in D_all:
        archi_attivi = [
            (i, j)
            for (dd, i, j), var in x.items()
            if dd == d and var.X > 0.5
        ]

        if not archi_attivi:
            continue

        succ = {i: j for (i, j) in archi_attivi}
        curr = driver_params[d]["origin"]
        path = [curr]
        visited = set()

        while curr in succ and curr not in visited:
            visited.add(curr)
            curr = succ[curr]
            path.append(curr)

        y_arcs = [
            (c, i, j)
            for (dd, c, i, j), var in y.items()
            if dd == d and var.X > 0.5
        ]

        delivered_by_d = sorted(
            {c for (c, i, j) in y_arcs if j == c},
            key=lambda val: str(val),
        )

        deposited = sorted(
            {(c, j) for (c, i, j) in y_arcs if j in T},
            key=lambda val: (str(val[0]), str(val[1])),
        )

        picked = sorted(
            {(c, i) for (c, i, j) in y_arcs if i in T},
            key=lambda val: (str(val[0]), str(val[1])),
        )

        costo_driver = sum(
            driver_params[d]["comp_rate"] * c_cost[i, j]
            for (i, j) in archi_attivi
        )

        if d in O1:
            sd = driver_params[d]["origin"]
            td = driver_params[d]["dest"]
            leaves_origin = sum(1 for (i, j) in archi_attivi if i == sd)
            costo_driver -= driver_params[d]["comp_rate"] * c_cost[sd, td] * leaves_origin

        print(f"\nDriver {d} ({driver_params[d]['kind']}):")
        print(f"  Percorso: {' -> '.join(map(str, path))}")
        print(f"  Clienti consegnati: {delivered_by_d}")
        print(f"  Deposita in ODE (cliente, ODE): {deposited}")
        print(f"  Ritira da ODE (cliente, ODE): {picked}")
        print(f"  Costo driver: {costo_driver:.4f}")

        if y_arcs:
            print("  Archi pacco y attivi:")
            for c, i, j in sorted(y_arcs, key=lambda val: (str(val[0]), str(val[1]), str(val[2]))):
                print(f"    pacco {c}: {i} -> {j}")

        print("-" * 40)

    print("\n" + "=" * 70)
    print("RIEPILOGO TRANSFER VIA ODE")
    print("=" * 70)

    transfer_count = 0

    for c in C:
        for j in T:
            deposit_drivers = [
                d
                for d in D_all
                if sum(
                    y[d, c, i, j].X
                    for i in N
                    if (d, c, i, j) in y
                ) > 0.5
            ]

            pickup_drivers = [
                d
                for d in D_all
                if sum(
                    y[d, c, j, i].X
                    for i in N
                    if (d, c, j, i) in y
                ) > 0.5
            ]

            if deposit_drivers or pickup_drivers:
                transfer_count += 1
                print(
                    f"Cliente {c} via ODE {j}: "
                    f"deposito da {deposit_drivers}, "
                    f"ritiro/consegna da {pickup_drivers}, "
                    f"beta={beta[c, j].X:.2f}"
                )

    if transfer_count == 0:
        print("Nessun pacco usa ODE.")

    print("\n" + "=" * 70)
    print("RIEPILOGO CONSEGNE FINALI")
    print("=" * 70)

    for c in C:
        delivery = [
            (d, i)
            for (d, cc, i, j), var in y.items()
            if cc == c and j == c and var.X > 0.5
        ]
        print(f"Cliente {c}: consegna finale {delivery}")

elif model.status == GRB.INFEASIBLE:
    print("\n!!! MODELLO DIMOSTRATO INFEASIBLE !!!")
    model.computeIIS()
    model.write(str(OUTPUT_DIR / "debug_conflitti_paper_exact_final.ilp"))
    print("Ho scritto debug_conflitti_paper_exact_final.ilp")

elif model.status == GRB.TIME_LIMIT:
    print("\nTIME LIMIT RAGGIUNTO")
    print("Nessuna soluzione intera ammissibile trovata entro il limite.")
    model.write(str(OUTPUT_DIR / "debug_model_paper_exact_final.lp"))
    print("Ho scritto debug_model_paper_exact_final.lp")

else:
    print("\nOttimizzazione terminata con status:", model.status)
    model.write(str(OUTPUT_DIR / "debug_model_paper_exact_final.lp"))
    print("Ho scritto debug_model_paper_exact_final.lp")
