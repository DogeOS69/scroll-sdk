# withdrawal-processor

![Version: 0.1.29](https://img.shields.io/badge/Version-0.1.30-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: 0.1.0](https://img.shields.io/badge/AppVersion-0.1.0-informational?style=flat-square)

A Helm chart for the DOGEOS Withdrawal Processor

## Beta.6 signer configuration

Chart 0.1.25 renders the beta.6 `[[tso_signers]]` format. Replace each legacy
`role` with a single-entry `roles` list. Pull signers need `delivery: pull`,
`publicKeyOverride` and `transportPubkey`, and must omit `uri`. Push signers
retain their URI. The chart rejects the old format and incomplete delivery
settings before installation. Regenerate values with a CLI containing
scroll-sdk-cli #77 and deploy a matching beta.6 WP image; older binaries do
not understand the new signer directory. See the
[beta.6 rollout checklist](../../examples/core-beta6-configuration.md).

## Hybrid signer transport keys

Chart 0.1.30 renders `transportMldsaPubkey` as `transport_mldsa_pubkey`, for
dogeos-core #2018 (hybrid secp256k1 + ML-DSA-65 signer transport
authentication). `transportPubkey` and `transportMldsaPubkey` must be set
together, and a pull signer needs both. Copy them from the signer's
`dogeos/attestation-signer-descriptor/v2` (`attestation_signer
--print-identity`); the ML-DSA-65 key is 3904 hex characters, and the WP
checks its exact format at startup. A WP built before #2018 rejects
`transport_mldsa_pubkey` as an unknown field, so deploy this chart with a WP,
TSO and signer release that contains #2018, all together, as the Core [signer transport runbook](https://github.com/DogeOS69/dogeos-core/blob/v0.3.0-develop/docs/runbooks/signer-transport-auth.md#coordinated-rollout-and-rollback)
describes.

## Maintainers

| Name | Email | Url |
| ---- | ------ | --- |
| DogeOS69 | <support@dogeos.com> |  |

## Requirements

Kubernetes: `>=1.22.0-0`

| Repository | Name | Version |
|------------|------|---------|
| oci://ghcr.io/dogeos69/scroll-sdk/helm | external-secrets-lib | 0.0.4 |
| oci://ghcr.io/scroll-tech/scroll-sdk/helm | common | 1.5.1 |

## glibc malloc arenas

The chart injects `MALLOC_ARENA_MAX` from the container's `limits.cpu` through
the Downward API at container startup. The value rounds up to whole CPUs:
`500m` gives 1 arena and `1500m` gives 2. This limits allocator memory retention;
it does not set the application's worker thread count or guarantee an RSS limit.

An explicit `MALLOC_ARENA_MAX` in `env` takes precedence. Both supported env
formats work:

```yaml
env:
  MALLOC_ARENA_MAX: "2"
```

```yaml
env:
  - name: MALLOC_ARENA_MAX
    value: "2"
```

Keep a CPU limit when relying on automatic arena sizing. If the container has
no CPU limit, Kubernetes exposes the node's allocatable CPU count instead;
set an explicit arena limit if that behavior is unsuitable for the workload.
In-place CPU resizing does not update environment variables in an already
running container. Restart the container for the arena limit to reflect the
new CPU limit. See the [Kubernetes Downward API documentation](https://kubernetes.io/docs/concepts/workloads/pods/downward-api/#information-available-via-resourcefieldref).

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| metricsPort | int | `nil` | Optional dedicated metrics listener port; null keeps /metrics on the API port |
| networkPolicy.allowFrom.monitoring | list | `[]` | Peers allowed to scrape /metrics (API port, or metricsPort when set) |
| networkPolicy.allowFrom.operators | list | `[]` | Peers allowed to call the rotation routes |
| networkPolicy.allowFrom.proofCoordinator | list | `[]` | Proof-coordinator pods; opens proofWorkPort when non-empty |
| networkPolicy.allowFrom.tso | list | `[]` | tso-service pods (required when enabled) |
| networkPolicy.apiPort | int | `3000` | API port |
| networkPolicy.enabled | bool | `false` | Render an ingress NetworkPolicy for the unauthenticated API port |
| networkPolicy.proofWorkPort | int | `9300` | Proof-work listener port |
| controller.replicas | int | `1` |  |
| controller.strategy | string | `"RollingUpdate"` |  |
| controller.type | string | `"statefulset"` |  |
| global.fullnameOverride | string | `"withdrawal-processor"` |  |
| global.nameOverride | string | `"withdrawal-processor"` |  |
| image.pullPolicy | string | `"Always"` |  |
| image.repository | string | `"dogeos69/withdrawal-processor"` |  |
| image.tag | string | `"110325-00"` |  |
| persistence.data.accessMode | string | `"ReadWriteOnce"` |  |
| persistence.data.annotations | object | `{}` |  |
| persistence.data.enabled | bool | `true` |  |
| persistence.data.mountPath | string | `"/app/data"` |  |
| persistence.data.name | string | `"withdrawal-processor-data-pvc"` |  |
| persistence.data.retain | bool | `true` |  |
| persistence.data.size | string | `"1Gi"` |  |
| persistence.data.type | string | `"pvc"` |  |
| probes.liveness.custom | bool | `true` |  |
| probes.liveness.enabled | bool | `true` |  |
| probes.liveness.spec.failureThreshold | int | `3` |  |
| probes.liveness.spec.httpGet.path | string | `"/healthz/live"` |  |
| probes.liveness.spec.httpGet.port | string | `"http"` |  |
| probes.liveness.spec.periodSeconds | int | `15` |  |
| probes.liveness.spec.timeoutSeconds | int | `2` |  |
| probes.readiness.custom | bool | `true` |  |
| probes.readiness.enabled | bool | `true` |  |
| probes.readiness.spec.failureThreshold | int | `3` |  |
| probes.readiness.spec.httpGet.path | string | `"/healthz/ready"` |  |
| probes.readiness.spec.httpGet.port | string | `"http"` |  |
| probes.readiness.spec.periodSeconds | int | `10` |  |
| probes.readiness.spec.timeoutSeconds | int | `2` |  |
| probes.startup.custom | bool | `true` |  |
| probes.startup.enabled | bool | `true` |  |
| probes.startup.spec.failureThreshold | int | `60` |  |
| probes.startup.spec.httpGet.path | string | `"/healthz/live"` |  |
| probes.startup.spec.httpGet.port | string | `"http"` |  |
| probes.startup.spec.periodSeconds | int | `10` |  |
| probes.startup.spec.timeoutSeconds | int | `2` |  |
| resources.limits.cpu | string | `"500m"` |  |
| resources.limits.memory | string | `"512Mi"` |  |
| resources.requests.cpu | string | `"100m"` |  |
| resources.requests.memory | string | `"128Mi"` |  |
| service.main.annotations | object | `{}` |  |
| service.main.enabled | bool | `true` |  |
| service.main.ports.http.enabled | bool | `true` |  |
| service.main.ports.http.port | int | `3000` |  |
| serviceMonitor.main.enabled | bool | `false` |  |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)

The chart's `values/production.yaml` leaves the policy disabled until the
deployment supplies all required peers; configure Prometheus namespace/pod
selectors and any ingress proxy sources before enabling it, then verify
callbacks and scrapes on an enforcing CNI.

Production examples enable NetworkPolicy. Required peers, empty selectors and
placeholder/all-address CIDRs are checked when it is enabled. See
[deployment network and IAM preparation](../../examples/network-and-iam.md).

`networkPolicy.allowFrom.capacityManager` grants the optional Core capacity
manager access to the proof-work listener only (not the management API port).
It shares that listener with proof control routes; the existing bearer token
is not read-only scoped. The manager implementation uses the capacity summary.

## Dedicated metrics port

With `metricsPort: null` (the default) the withdrawal-processor serves
`/metrics` on the API port, so a monitoring peer that can scrape it can also
reach the other routes on that port.

Images that include the dedicated metrics listener accept a separate scrape
port. Set `metricsPort` (for example `9100`) and the chart:

- sets `DOGEOS_WITHDRAWAL_METRICS_PORT` on the container; do not also set it
  in `env`;
- adds a `metrics` port to the Service and the container;
- moves this chart's ServiceMonitor endpoints from port `http` to `metrics`;
- with `networkPolicy.enabled`, admits `allowFrom.monitoring` to `metricsPort`
  only, not to the API port.

The API port then no longer serves `/metrics`. With an image that predates
the dedicated listener nothing listens on `metricsPort`, so keep it unset
there. The port must be between 1 and 65535 and differ from every other Service
port.
