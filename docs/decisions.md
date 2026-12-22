[← Back to README](../README.md)

# ⚖️ Decisions

## Sessions, not stateless frames

A pipeline is opened as a session and sent frames one at a time. Sessions can hold perception
state, such as a camera's calibration or the background colour, so later frames don't repeat that
work. They never hold application state. What observations mean over time is the caller's job.

Rejected: a stateless `process(frame)` function. It would force every pipeline to recalibrate on
every frame or hide state in globals.

## Wheels, not custom bundles

A pipeline is a normal Python wheel that declares an entry point. Installing, versioning and
removing it use the usual tools, and its dependencies are resolved by pip or uv.

Rejected: a custom bundle format with its own loader. It would need its own packaging, isolation
and dependency handling, and gain little.

The cost: pipelines installed together share one environment, so their dependencies must be
compatible. Module names only clash if two wheels ship the same top-level package.

## One package, with an optional app extra later

There is one package, `vision-workbench`. A user interface, if built, will be an optional extra
(`vision-workbench[app]`) in the same package. It is not built yet. Pipelines depend only on the
light base install.

Rejected: separate packages for contracts, runtime and app. They would need separate versions and
releases for no benefit at this size.

## Notes

- Contract major 0 may change in any release. A pipeline is loaded only when its `contract` equals
  the runtime's major.
- Observation keys and space names are unique within a result, so callers can use them as lookup
  keys.
