# Core capacity-manager deployment

This replaces the retired SDK `setup proof-workers` flow; current CLI releases
reject `proofWorkers`. Core computes capacity from WP prove
backlog and owns worker lifecycle; dstack still provisions the cloud instances.
Installing the independent release with `install-capacity-manager` is the
explicit paid-resource action; with the example policy it keeps one worker warm.

## Release and infrastructure prerequisites

The integration targets Core commit
`350508c1cd068230fc731747a3b5bbfbb44b81cf` (native dstack price ceiling, manual
provider switching). The normal proof-coordinator image does not contain this
binary. Obtain a compatible, published Capacity Manager image and its immutable
digest from the Core release owner, then set `image.repository` and
`image.digest` in the spec. Verify that the selected image provides
`/usr/local/bin/capacity-manager` with `--dstack-max-price-usd` and
`--provisioner-state-dir`. The SDK chart consumes that image directly; image
building and publication are managed outside this repository. Generic and DevNet
examples pin `dogeos69/capacity-manager:develop-50653e7b` by its immutable digest.
The manager image is independent of the existing proof worker/circuit release:
keep the compiler-checked worker image and published program bundle unchanged.
Selecting L4 requires the worker image check to report CUDA architecture 89.
WP must expose `GET /v1/proof-work/capacity/summary` on its proof-work listener
and accept the deployment's proof-work bearer token. Qualify this API against the
selected WP image; the manager image alone does not add the endpoint to WP.

The integration uses stock dstack **0.21.5**. With
`preparation.dstack.mode: import`, the CLI generates the server project/backend
configuration; its project is `capacityManager.project`. There is no additional
manual project-creation command. If `preparation.dstack.project` is also present,
it must match. `mode: external` deliberately leaves project/backend management
to the operator and the install preflight checks their availability.

Vast uses `VASTAI_API_KEY` from `deployment.env` through
`preparation.dstack.vastaiApiKeyEnv`. AWS uses the controller's existing IRSA
role (`serviceAccount.annotations.eks.amazonaws.com/role-arn`) with
`defaultCredentialsEnabled: true`. Declare existing region-to-VPC IDs under
`preparation.dstack.aws.vpcIds`; default VPC discovery is disabled. Private
instances are the default: the VPC needs suitable private subnets with outbound
connectivity and controller-to-worker reachability. Set `publicIps: true` only
when using the corresponding public networking arrangement. Optional
`iamInstanceProfile` names an existing worker instance profile.

GCP needs capacity-manager chart 0.1.10 or newer and a CLI release that accepts
`capacityManager.provider: gcp`. The backend uses a service-account key:
`preparation.dstack.gcpServiceAccountFile` names the JSON file, and the CLI
imports it into private local state and into the `dstack-gcp-credentials`
Secret that the controller mounts. `preparation.dstack.gcpProjectId` selects a
project other than the key's own. The generated backend keeps dstack's defaults:
instances get public addresses in the project's `default` VPC network, and
dstack adds one firewall rule to that network, which allows SSH (TCP 22) from
any address to the instances it creates. Grant the service account the
permissions the dstack documentation lists for its GCP backend, and request GPU
quota for the selected regions (for L4, the regional NVIDIA L4 quota and the
project-wide GPU quota). The CLI creates none of these.

The CLI does not create AWS provisioning roles, VPCs, subnets or quotas. Core's
`docs/engineering/aws-gpu-dstack.md` and
`tools/real-proving/dstack/server-aws.yml.example` document these prerequisites.
These are provider-specific infrastructure inputs, not generated fleet IDs.

`manager.dstack.regions: []` emits no run-level region filter, allowing all
regions eligible in the configured fleet/backend. It does not expand backend
regions, quotas or VPC/subnet coverage. Set an explicit list for restricted
placement; Vast policies require a region in Core. GCP regions are region
names such as `us-central1`, not zones. See the L40S guide for multi-region AWS
preparation and cost caveats.

Provider selection is explicit. Optional AWS-to-Vast fallback requires Core #1612,
chart 0.1.5+, a separately priced Vast fleet and a backend in the same project;
see `capacity-manager-spec.example.yaml`. Older pinned images do not support it.
Core passes the provider name to dstack as the backend, so a `gcp` primary or
fallback needs no other manager image than an AWS or Vast one.
The manager Pod receives no cloud credentials or Kubernetes API token.

## Worker command and artifact environment

Capacity-manager chart **0.1.4 or newer** supports `manager.workerEnv`. The CLI
now generates a public artifact URL/SHA-256 map alongside `manager.workerCommand`;
the command uses quoted environment references for downloads and verification.
The map is passed to the remote GPU worker, not the manager Pod's environment.
Worker credentials continue to be minted and injected separately by Core.

Use a committed `templates.sdkRevision` containing this interface and the updated
`CAPACITY_MANAGER_CHART_VERSION` pin. The CLI reads templates from that Git commit,
so changing the SDK checkout alone does not update a frozen deployment. For an
existing deployment, check the generated Makefile's chart version before preparing
new values. Custom Helm install flows must also select chart 0.1.4 or newer; an old
chart silently ignores `workerEnv` and the remote worker then fails on missing
variables. The new chart still accepts old self-contained worker commands with
an empty or omitted map. Review and drain an existing capacity plan before
replacing its generated command/environment.

## Prepare and start

1. Retire any worker session started by an older CLI's `setup proof-workers`
   with that CLI (`status`, then `destroy`) and confirm provider
   instances/fleets are gone. Remove `proofWorkers` from the spec and add
   `capacityManager` from `capacity-manager-spec.example.yaml`.
2. Run the normal staged setup through `setup render` and `setup upload-secrets`.
   The `prep-charts` integration consumes the compiler worker contract, image check and
   verified publication receipt. It generates the policy and command in
   `values/capacity-manager-production.yaml` and adds only the manager peer to
   WP's proof-work NetworkPolicy. It also writes reviewable fleet definitions to
   `.scrollsdk/capacity-manager/fleets/*.yaml`, with checksums in the saved plan.
   It never allocates GPUs.
3. Install/upgrade WP and Proof Coordinator, and install dstack using the normal
   deployment targets. They provide the existing proof token Secret and dstack
   credentials. Use the deployment namespace and Kubernetes context consistently.
4. Review the generated fleet and manager values, then explicitly install the manager. Make prepares the fleet and synchronizes credentials first:

```bash
# From the spec directory, enter setup plan's conventional output directory.
cd deployment
make install-withdrawal-processor KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
make install-proof-coordinator KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
make install-capacity-manager KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
scrollsdk capacity-manager status --kube-context "$KUBE_CONTEXT"
```

`make install-capacity-manager` waits for dstack's rollout, checks that the
selected project has the provider backend, then prepares the declared fleets.
Before that it stops with a message if the proof-coordinator release is missing,
because the manager reads its proof-work token from the Secret that release
creates. It also waits for the withdrawal-processor rollout, because the
initialization calls its capacity API. If the initialization fails, Make prints
the Job and its Pod events. The Job removes its Pod at the deadline, so the
events are what remains of the reason, such as a missing Secret.
`capacityManager.fleet.action: create` is the default: a missing fleet is created
with `nodes.min: 0`, `nodes.target: 0` and `nodes.max: maxWorkers`. No initial GPU
instance is requested. A matching existing fleet is reused. `action: reuse`
requires it to exist. Both modes reject mismatched settings or a terminating
fleet without updating, deleting, or force-applying it. A concurrent create
fails safely; retry the same Make target to check the resulting fleet.

The generated fleet takes its provider, GPU, regions, instance types, price
ceiling and maximum size from `capacityManager`. Defaults are 16 CPUs, 64 GiB
RAM (128 GiB for L40S), 200 GiB disk and 600 seconds of idle time. Override these
under `capacityManager.fleet`. Each instance has exactly one selected GPU.
Idle instances can be released because the fleet minimum is zero; this idle
period is separate from Core's worker drain/scale-down time and is not a maximum
worker lifetime. A warm worker (`minWorkers: 1`) remains busy running the worker
process even when no proof is being processed.

The preflight no longer copies any worker secret into dstack (see "Worker
credentials" below). A failed preflight stops before Helm; fix the cause and retry.
The controller must be running because dstack 0.21.5 creates fleets through its
API, not through server startup YAML. This preparation
starts no runs. The subsequent Helm installation starts the manager and can
allocate paid workers. Empty fleet creation does not establish GPU availability,
price or a successful proof; those are live acceptance checks.

The manager references the existing controller auth Secret in the same namespace;
it does not create another copy of the admin token. WP's existing `proof-work-token`
is also mounted by reference. `gen-secrets` and `push-secrets` retain their existing
credential generation/publication responsibilities; neither requires a running
dstack server. No token is written to values, stdout, or a ConfigMap.

### Worker credentials

Since dogeos-core #1591 the Proof Coordinator authenticates each worker with its
own credential, `<name>.<hex HMAC-SHA256(master, "dogeos-prover-worker-v1" ||
0x00 || name)>`, derived from one coordinator-only **master**
(`prover_api.worker_auth_token_file`). A worker's id must equal `name`, and the
old shared raw token is rejected. With dogeos-core #1598 the manager mounts
that master (`workerCredentialMaster`, by default the coordinator Secret's
`prover-worker-token` key) and passes it as `--worker-credential-master-file`.
For every run `{prefix}-{slot}` it mints that name's credential into the run's
`DOGEOS_PROVER_WORKER_TOKEN`. The master is never in a run spec, worker env or
log, and no dstack project secret is used. Core's rules are in
`docs/engineering/aws-gpu-dstack.md` ("Worker credentials") and
`crates/proof_coordinator/README.md` in dogeos-core.

**Never copy the master to a worker.** It can mint a credential for any worker
name. Run the manager only next to the coordinator, never on a GPU host.

This mode needs a capacity-manager image that includes dogeos-core #1598.
Older images do not accept `--worker-credential-master-file`. Until you rotate,
an older image against an older coordinator can keep the deprecated shared
token: set `manager.workerTokenSecret` and `workerCredentialMaster: null`. The
chart refuses both at once. A #1591 coordinator rejects the shared token.

**Rotation**, from a shared token or for a later rotation:

1. With the old manager configuration still running, set desired capacity to zero
   and wait until its runs have stopped and been deleted.
2. Create a fresh master. Never reuse the old shared token: every existing worker
   knows it. `scrollsdk setup proof-tokens --secret-name <proof-secret>
   --aws-region <region>` adds a fresh `prover-worker-master` property to the
   proof secret and preserves `proof-work-token`. Full rotation with `--rotate`
   replaces both values.
3. Re-render and apply the updated Secret mappings. Wait until all affected
   ExternalSecrets and Kubernetes Secrets have synchronized the new values.
   The coordinator and the manager read the master from the coordinator Secret.
4. After full rotation, restart the Withdrawal Processor (WP) as well: its
   proof-work token mount uses `subPath` and cannot refresh in place. Restart
   the coordinator, then restart the manager
   (`kubectl rollout restart deployment/capacity-manager`). A later rotation
   often leaves the rendered Deployment unchanged, so `helm upgrade` alone does
   not restart it, and a manager still holding the old master mints credentials
   the coordinator rejects. Confirm all affected services restarted before you restore capacity.
5. Delete the old `cm_worker_*` dstack project secret, which held the shared token.

Before chart publication, use the local chart explicitly:
`make install-capacity-manager CAPACITY_MANAGER_CHART=../scroll-sdk/charts/capacity-manager`.
Deploy WP chart 0.1.26 or newer so the generated manager peer is rendered.
All spec-managed releases use `infrastructure.namespace` (default `default`).
The manager, dstack, proof services and generated WP peer share this namespace.
The [DevNet profile](capacity-manager-devnet.md) describes a historical manual
installation; its cross-namespace layout is not the normal spec deployment path.
There is no public ingress or inbound service for the manager.

Preparation creates `.scrollsdk/capacity-manager/plan.json`. A conflicting SDK
worker session stops preparation. SDK `proof-workers apply` refuses this marker
or capacityManager intent, while `status` and `destroy` remain available for
cleanup. This prevents simultaneous use through these CLI entry points; direct
Helm/dstack actions and other deployment directories remain operator-controlled.

## Operate, restart and retire

The Deployment uses one replica, Recreate updates and a retained state PVC.
The state is required for adoption, failure cooldowns and cleanup after restart;
never delete it to bypass an ownership/fingerprint conflict. A Pod becoming Ready
only indicates its process started, not that GPU workers are healthy: inspect
manager logs, dstack inventory and Coordinator proof progress.

By default `scaleDownOnShutdown` is false: upgrades and process restarts leave
remote workers running for the next instance to adopt. **Pausing/scaling to zero,
uninstalling Helm, or losing the manager does not stop GPU billing.**

For intentional retirement, retain the old image, command, project, prefix and
state, set `manager.scaleDownOnShutdown: true` in its existing values, upgrade
that same release, wait for the new manager to start, then scale its Deployment
to zero. Core drains according to active proof leases and reconciles its owned
runs. Set termination grace long enough for the workload/provider; a Kubernetes
kill at the deadline does not prove cleanup completed. Verify dstack and provider
inventory, and retry cleanup with the old configuration if any rentals survive.
Core stops its runs; dstack fleet idle behavior controls instance release. Remove
an unused fleet through dstack only after confirming it contains no other work.

Only after confirmed retirement may an operator archive the local plan and old
state and choose a new worker prefix/state PVC for a new provider or worker
fingerprint. New configuration generation deliberately refuses to silently change
an existing plan's identity. Never run two manager instances against the same
state/prefix, or the SDK launcher against the same deployment's capacity.

The examples cap instance offers at USD 1.50/hour (AWS or GCP L4) or USD 0.80/hour
(Vast RTX4090), with one warm worker and at most two. These are configuration limits,
not live prices; storage, transfer and taxes are outside them. Runtime estimates
are initial Core example values and should be calibrated using real proofs.
Set `minWorkers: 0` for scale-to-zero when there is no prove backlog. Core submits
long-running dstack tasks (`max_duration: off`); no 48-hour rental limit is added.
The fleet must provide enough CPU, RAM and disk for the selected worker image.

## Validation boundary

Chart rendering, CLI generation/credential tests and Core argument contract
checks run without allocating GPUs. A live rollout must still qualify the
published manager executable, WP API compatibility, dstack fleet placement,
provider startup, real proof completion, restart adoption and confirmed cleanup.
