# Crowd-Shipping with Occasional Depots

This repository contains a university optimization project on a last-mile delivery problem with **crowd-shipping** and **Occasional Depots (ODEs)**.

The project compares two approaches:

1. an **exact MILP model** implemented with Gurobi;
2. a **Greedy + 2-opt heuristic** designed to produce feasible solutions quickly on larger clustered instances.

The problem setting includes:

- a central depot;
- customer delivery requests;
- company drivers (CD);
- occasional drivers of type COD and NOD;
- occasional depots that can be activated as intermediate transfer points;
- vehicle capacity constraints;
- optional time-window feasibility checks.

## Repository structure

```text
crowdshipping-ode-routing/
├── assets/                         # Instance visualizations
│   ├── RC101_easy.png
│   ├── RC101_easy_cluster.png
│   └── RC101_hard.png
├── docs/                           # Project documentation
│   ├── algorithm_overview.md
│   ├── cleanup_notes.md
│   ├── instance_format.md
│   └── problem_overview.md
├── instances/                      # Final JSON instances only
│   ├── RC101_easy.json
│   └── RC101_hard.json
├── outputs/                        # Runtime outputs, ignored by Git
│   └── .gitkeep
├── src/
│   ├── exact_gurobi_model.py
│   └── heuristic_greedy_2opt.py
├── .gitignore
├── LICENSE
└── requirements.txt
```

## Instances

The repository contains only the two final JSON instances:

| Instance | Purpose | Main idea |
|---|---|---|
| `RC101_easy.json` | Small validation instance | Useful to inspect feasibility and compare exact/heuristic behavior |
| `RC101_hard.json` | Larger stress-test instance | Clustered customers and multiple ODEs, designed to highlight scalability |

Old notebooks, debug `.lp/.ilp` files, generated solutions, thesis/report documents, PowerPoint slides, and draft versions were intentionally removed to keep the repository clean and reproducible.

## Heuristic model

The heuristic is based on a constructive greedy phase followed by a single 2-opt improvement pass.

Run it on the easy instance:

```bash
python src/heuristic_greedy_2opt.py --instance instances/RC101_easy.json
```

Run it on the hard instance:

```bash
python src/heuristic_greedy_2opt.py --instance instances/RC101_hard.json
```

Disable time-window checks:

```bash
python src/heuristic_greedy_2opt.py --instance instances/RC101_hard.json --no-time-windows
```

The heuristic uses only the Python standard library.

## Exact Gurobi model

The exact model requires a working Gurobi installation and license.

Install dependencies:

```bash
pip install -r requirements.txt
```

Run the exact model:

```bash
python src/exact_gurobi_model.py --instance instances/RC101_easy.json --time-limit 1200
```

For larger instances, the MILP can become computationally expensive. Debug model files, when generated, are written under `outputs/` and are ignored by Git.

## Visual examples

### Easy instance

![Easy instance](assets/RC101_easy.png)

### Hard instance

![Hard instance](assets/RC101_hard.png)

## Technical highlights

- Last-mile delivery optimization
- Vehicle routing with capacity and time windows
- Crowd-shipping with occasional drivers
- Transfer operations through occasional depots
- Exact MILP formulation using Gurobi
- Greedy construction and 2-opt local search
- JSON-based instance format

## Reference

The project is inspired by the crowd-shipping and occasional-depots setting studied in:

Di Puglia Pugliese, L., Guerriero, F., Macrina, G., Scalzo, E. (2021). *Crowd-Shipping and Occasional Depots in the Last Mile Delivery*. Optimization and Decision Science, AIRO Springer Series.
