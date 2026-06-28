# Algorithm overview

The repository contains two solution approaches.

## Exact model: `src/exact_gurobi_model.py`

The exact model formulates the problem as a mixed-integer linear program using Gurobi.

It is useful for small instances because it can provide a stronger benchmark for solution quality. However, as the number of customers, drivers, ODEs and transfer options grows, the number of binary variables and constraints increases quickly.

For this reason, the exact model is mainly intended as a reference implementation for the easy instance and as a modeling baseline.

## Heuristic: `src/heuristic_greedy_2opt.py`

The heuristic is designed to scale better on the larger clustered instance.

It has two main phases:

1. **Greedy construction**
   - customers are processed according to a difficulty score;
   - for each customer, the algorithm compares direct deliveries and transfer moves through ODEs;
   - the feasible move with the lowest cost increase is selected.

2. **2-opt improvement**
   - after the greedy construction, each sufficiently long route is locally improved;
   - candidate route reversals are accepted only if they reduce cost and preserve feasibility.

## Transfer synchronization

For a transfer through an ODE to be feasible, the supplier driver must reach the ODE before or at the same time as the delivery driver. This prevents a delivery driver from picking up a parcel before it has been deposited.
