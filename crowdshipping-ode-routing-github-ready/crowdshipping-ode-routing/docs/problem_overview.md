# Problem overview

The project studies a last-mile delivery problem where standard company drivers can be supported by occasional drivers and intermediate transfer points called Occasional Depots (ODEs).

The main goal is to serve all customers while minimizing the total operational cost. A customer can be served directly or through a transfer operation:

- a supplier driver moves the parcel from the central depot to an ODE;
- a delivery driver collects the parcel from the ODE and completes the final delivery.

The use of an ODE is not free: each activated ODE introduces a fixed activation cost. The algorithm must therefore decide whether the additional flexibility of a transfer is worth the activation and routing cost.

## Driver types

| Driver type | Meaning | Operational role |
|---|---|---|
| CD | Company Driver | Standard driver starting and ending at the central depot |
| COD | Commuting Occasional Driver | Can carry parcels toward an ODE while following a personal trip |
| NOD | Neighborhood Occasional Driver | Can serve local deliveries around a neighborhood or ODE |

## Constraints considered

The implementations include checks or constraints for:

- driver origin and destination;
- customer assignment;
- vehicle capacity;
- route feasibility;
- optional time windows;
- maximum number of stops for occasional drivers;
- synchronization between ODE deposit and pickup;
- ODE activation cost.
