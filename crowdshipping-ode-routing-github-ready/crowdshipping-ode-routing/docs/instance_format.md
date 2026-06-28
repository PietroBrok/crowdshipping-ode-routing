# Instance format

Instances are provided as JSON files in the `instances/` directory.

Each JSON file contains:

```json
{
  "vehicle": {
    "number": 3,
    "capacity": 32
  },
  "ode_activation_cost": 5.0,
  "customers": [],
  "occasional_depots": [],
  "occasional_drivers": []
}
```

## Customers and nodes

The `customers` array contains all operational nodes:

- the central depot, identified by `id = 0`;
- real customers;
- ODE nodes;
- technical start/end nodes for occasional drivers.

Typical node fields:

```json
{
  "id": 1,
  "x": 45,
  "y": 60,
  "demand": 1,
  "ready_time": 0,
  "due_time": 500,
  "service_time": 0
}
```

ODE nodes also contain an activation cost:

```json
{
  "id": 10,
  "x": 80,
  "y": 70,
  "demand": 0,
  "ready_time": 0,
  "due_time": 500,
  "service_time": 0,
  "activation_cost": 5
}
```

## Occasional drivers

Occasional drivers are defined with their personal origin and destination nodes:

```json
{
  "id": "COD_1",
  "type": "COD",
  "start_node": 101,
  "end_node": 102,
  "capacity": 10,
  "max_detour_ratio": 3,
  "compensation_rate": 0.7
}
```

The `type` field can be:

- `COD` for commuting occasional drivers;
- `NOD` for neighborhood occasional drivers.
