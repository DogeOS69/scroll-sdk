# prover-worker

This chart runs a local Worker contract emitted by the versioned
`dogeos-proof-topology` compiler. The compiler owns the digest-pinned image,
complete argv, environment, capabilities, topology digest and readiness
evidence path. Do not construct those fields by hand.

Current CLI releases do not install this chart. Real proof Workers are external
and managed by Capacity Manager (see
[examples/capacity-manager.md](../../examples/capacity-manager.md)), and mock
generation runs inside the Proof Coordinator. Staged preparation keeps the
Worker disabled in the generated `values/prover-worker-production.yaml`, and the
default has zero replicas.

Before installing proof services, validate the proof configuration with
`scrollsdk setup deployment-preflight`; see the CLI's deployment preflight
guide. `make delete-prover-worker` removes a release left by an older
deployment.
