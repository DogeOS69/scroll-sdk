# Scroll SDK Helper Scripts

This directory contains helper files examples and scripts for managing and interacting with your Scroll SDK deployment.

For additional, more robust helper scripts, checkout the [scroll-sdk-cli](https://github.com/scroll-tech/scroll-sdk-cli).

## Example Files
1. `Makefile.example`: A basic makefile for quickly installing and deleting the charts necessary for the Scroll SDK.
2. `config.toml.example`: A template config.toml file for new deployments. A good starting point for filling out chain-specific details or using the Scroll SDK CLI tool.

For the CLI spec `setup plan` and staged preparation workflow, choose the complete
[testnet spec](deployment-spec.testnet.example.yaml) or
[mainnet spec](deployment-spec.mainnet.example.yaml), the companion
[deployment.env.example](deployment.env.example), and the
[step-by-step operator guide](deployment-spec.md). Copy the YAML and env file
outside the checkout, fill the marked deployment inputs, and pass them to
`setup plan --spec ... --env-file ...`. Both examples select production-Bridge preparation with active/real/enforce
proof intent and bridge fees of 1 DOGE per deposit and 1 DOGE per withdrawal.
The guide records the outstanding partner-evidence handoff. Comments identify base
variables, wallet keys and optional signer/database imports. Keep completed inputs
private; the output deployment directory starts empty.

For supported public applications on AWS, follow [existing ALB setup](existing-alb.md) to select
pre-provisioned ALBs and retain them when uninstalling application charts.
For controller-managed shared ALBs, certificate and DNS prerequisites, and
Helm-managed host/path routing, see [shared public ALB setup](shared-alb.md).

These guides describe reference deployment patterns, not the topology or current
state of a running DogeOS cluster. Keep completed production values, real resource
inventories, partner allowlists, command outputs and deployment acceptance records
in a private deployment workspace. Public examples use placeholders; credentials
must remain in an external secret store rather than Git.

Production service overlays are intentionally operator-readable and repeat all
runtime-affecting chart values. See the
[production values contract](../docs/production-values.md) before adapting the
files under `examples/values/`.

For sequencer CPU, memory, storage, and block-production settings, see the
[sequencer sizing recommendations](../docs/sequencer-sizing.md), including
measured transfer and full-gas workload results from the devnet test.

### Installation target scope

Install application releases with the individual Makefile targets after
configuration and Secrets preparation. Review service readiness between steps.
Dogecoin and Blockbook are independently managed; contract deployment, funding,
testnet activity and releasing the L1 genesis hold are separate actions.
`install-scroll-core` installs monitoring first;
`install-metrics-exporter` is also available as a standalone target.

After L2 is ready, `make install-chain-contracts` explicitly runs preinstalls
before contracts. `install-blockscout` and `install-testnet-activity-helper`
remain explicit optional actions. The proof-service group installs the DA
submitter, then TSO, waits for the TSO `/health` probe (the listener is up),
then installs the CubeSigner signer when the withdrawal processor values
register it, then WP and PC. Capacity Manager requires its own prepared plan.

A new network, or any deployment with a new L1 Interface database, also needs
`make start-l1-sync` once, after the contracts and bridge services are verified.
It is a separate action, but it is not optional:
`values/l1-interface-production.yaml` holds the synthetic L1 at genesis
(`DOGEOS_L1_INTERFACE_SEQUENCER_GENESIS_MODE: "true"`), and until the hold is
released L2 does not credit Dogecoin deposits. The release is stored in the L1
Interface database, so a restart does not bring the hold back. The metric
`l1_interface_genesis_mode_active` is `1` while the hold is active and `0` after
the release. The call fails with HTTP 400 if the hold is already released or
cannot be released; check the metric to tell which. If you keep L2 nodes from an
earlier deployment, first complete
[Retained L2 nodes and the DA blob source](../docs/fresh-deployment-known-issues.md#retained-l2-nodes-and-the-da-blob-source).

### Follower restart on signer rotation

The internal RPC, public RPC, and bootnode examples enable
`--consensus.exit-on-signer-rotation` through `reth.extraArgs`. When a follower
confirms an authorized-signer change from L1, it shuts down with exit code `70`.
Kubernetes restarts the container so the node can load the new signer.

This requires `--l1.url`, system-contract consensus (the node default), and a
supervisor that restarts exited nodes. Do not combine the flag with
`--consensus.authorized-signer`: a pinned signer remains pinned after a restart.
Do not enable it on sequencers; the node rejects that combination, and sequencer
rotation remains a manual operation. Preserve this flag when replacing the
followers' `reth.extraArgs` lists in a later Helm values file.

The standalone `dogeos-rpc-package` also enables the flag in
`scripts/l2reth_entrypoint.sh`; its `l2reth-node` Compose service uses
`restart: on-failure` to restart after exit code `70`.

### RPC API namespaces by role

Each Reth example enables only the namespaces its callers use:

| Example | HTTP | WebSocket | Callers |
| --- | --- | --- | --- |
| Sequencer | `eth,net,web3,rpc` | `eth,net,web3,rpc` | In-cluster services |
| Bootnode | `eth,net,web3,rpc` | Disabled | No RPC caller; peers use P2P |
| Internal RPC (`l2-rpc`) | `eth,net,web3,rpc,debug` | `eth,net,web3,rpc` | Proof materialization (`debug_executionWitness`), Blockscout tracing, core services |
| Public RPC | `eth,net,web3` | `eth,net,web3` | Anyone, through the ingress |

`admin`, `trace`, `txpool` and `ots` are off on every role, and `debug` is on the
internal RPC only. `txpool` lists the transactions a node holds before they are
in a block. The rollup-node status API is separate (`reth.rpc.rollupNode`).
Point a public ingress or RPC provider at the public RPC release only: the
internal RPC, sequencers and bootnodes expose ClusterIP services and are not
meant to be fronted.

For operator work that needs `admin`, `debug` or `txpool`, use the node's IPC
socket (`reth.ipcPath`, `/tmp/reth.ipc` by default) from inside the pod; it
serves every namespace and is not reachable over the network. The socket takes
one JSON-RPC request per line and is not HTTP, so `curl --unix-socket` does not
work. The rollup-node image has `perl`:

```bash
kubectl exec -n "$NAMESPACE" "$POD" -- perl -MIO::Socket::UNIX -e '
  my $s = IO::Socket::UNIX->new(Peer => shift) or die "connect: $!\n";
  print $s shift, "\n"; print scalar <$s>' \
  /tmp/reth.ipc '{"jsonrpc":"2.0","id":1,"method":"admin_nodeInfo","params":[]}'
```

Reth is the pod's first container, so `kubectl exec` reaches it without `-c`.
Add a namespace to an HTTP or WebSocket list only for a named caller, and never
to the public RPC. Blockscout's pending-transaction fetcher would be such a
caller of `txpool` on the internal RPC; the Blockscout example disables it
(`INDEXER_DISABLE_PENDING_TRANSACTIONS_FETCHER`).

The [runtime peer allowlist](reth-peer-allowlist.md) sidecar on a bootnode
calls `admin_peers`, `admin_addTrustedPeer`, `admin_removeTrustedPeer` and
`admin_removePeer` over IPC, so it needs no HTTP namespace. In that mode the
socket is `/run/reth-allowlist/reth.ipc` instead of `reth.ipcPath`, and the
chart rejects `admin` in the HTTP and WebSocket lists.

The `eth` namespace still serves pending-transaction subscriptions and filters
(`eth_subscribe` with `newPendingTransactions`,
`eth_newPendingTransactionFilter`). Reth has no switch for them, so a public
endpoint serves the pending transactions its own node holds. Filter those
methods at the proxy in front of the public RPC if a deployment should not
serve them.

### Legacy Geth header compatibility

The generic production examples omit `--network.legacy-geth-header-transform`.
Do not enable it on mainnet sequencers, RPC nodes, or bootnodes. It is an
explicit compatibility choice for a testnet that requires historical Geth
header transformation, not a production default. For such a testnet, add
`--network.legacy-geth-header-transform` and `"true"` to each affected node's
`reth.extraArgs` override. Helm replaces the entire list: retain the follower
rotation flag and any other required arguments when supplying an override.

The CLI reads committed SDK templates at `templates.sdkRevision`. Select a
revision containing these defaults when generating a new deployment; changing
a local example does not update an already pinned revision or installed release.

### Runtime bootnode peer allowlist

See [the runtime peer allowlist guide](reth-peer-allowlist.md) for a shared
ConfigMap maintained independently of CLI-generated deployment configuration.
Each bootnode sidecar applies public-key additions and removals without a Pod
restart. Configured sequencer peers retain their outbound connections.

### Sequencer deployment settings

Review [the Reth sequencer example](values/l2-reth-sequencer-production.yaml)
when selecting the rollup-node image and runtime policy:

| Argument | Example / default | Scope |
| --- | --- | --- |
| `--sequencer.max-l1-messages` | Explicitly set to `10` | Maximum L1 messages included per L2 block; local sequencer policy |
| `--scroll.max-code-witness-bytes` | Omitted; defaults to `33554432` (32 MiB) | Distinct contract bytecode per block and per transaction admission simulation |
| `--txpool.code-witness-max-steps` | Omitted; defaults to `1000000` | EVM instruction steps per transaction admission simulation |
| `--txpool.code-witness-max-inflight` | Omitted; defaults to `64` | Combined queued and running admission validations |

Set the intended L1-message cap explicitly. If omitted, the sequencer uses
`numL1MessagesPerBlock` from the chain config, which is `10` in the bundled
DogeOS/Chikyu configs. This cap is local sequencing policy, not a network-wide
block validity rule.

The three code-witness arguments are optional; omitting them enables the defaults
above. All three must be nonzero when supplied. The 32 MiB limit covers bytecode,
not total witness size. The example includes commented overrides under
`reth.extraArgs`. The chart defaults this list to `[]` and passes supplied entries
through to the node; it does not inject any of these three flags or override their
node defaults. If adding a later Helm values file, retain the existing arguments:
Helm replaces lists rather than appending to them. Select a rollup-node image that
implements these settings and defaults; the example's image tag is a deployment
placeholder.

There is no default signer: a sequencer without one fails startup. Replace any raw
private key passed as a positional node CLI argument with `--signer.key-file` or
`--signer.aws-kms-key-id`. In Helm values, select `reth.signer.type: localFile`
with a Secret-backed key file, or `reth.signer.type: awsKms` with the intended KMS
key ID. The chart emits the corresponding flag. Existing key-file/KMS setups need
no change; keep private key material out of values files and command arguments.

### Other service configuration guides

For the eight DogeOS core services, see the
[source-aligned example review and operator steps](core-service-review.md),
including secret ownership, native-config generation and local validation.
The follow-up [startup command decision](core-service-review.md#startup-command-decision)
keeps fee-oracle and TSO's normal startup in the chart/image instead of
duplicating command/args in their environment overlays.

For monitoring inputs, see the [scroll-monitor generation contract](scroll-monitor-configuration.md)
and [production values example](values/scroll-monitor-production.yaml). They
identify the public signer addresses, RPC URLs, expected chain IDs, optional
Secret keys and ServiceMonitor ownership that must follow the deployment.

For the beta.6/rc.4 configuration sources, DeploymentSpec coverage and known
differences from individual setup commands, see the
[spec configuration audit](../docs/spec-configuration-audit.md). It includes
a diagnostic probe and separates generated configuration from deployment
acceptance.

### Keep deployment fixes and examples synchronized

When a deployment exposes a missing or incorrect service setting, update both
its local `values/<service>-production.yaml` and the matching example here.
Use placeholders for instance-specific domain names, IAM roles, buckets and
secret references; never copy credentials or generated proof identities.
If the CLI/compiler owns the field, repair its source/template and regenerate
the local values, then update the example's input/wiring or instructions rather
than keeping a second hand-maintained generated configuration. Keep intentional
environment differences explicit (for example, a shorter DA MAX_OPEN_L2_TIME
for a development network than the 2h production target). Validate Helm rendering and the
native config, record manual steps in the CLI handbook, and commit each fix.

## Fee parameters selected on 2026-09-29

The production examples apply the targets from `dogeos-fee-20260929.md`.
These are launch targets; use a rollup-node release with the matching fee
constants from the start of a fresh mainnet deployment.

| Setting | Target | Example / authority |
| --- | --- | --- |
| Block interval / payload build window | 2000 / 1400 ms | `values/l2-reth-sequencer-production.yaml` |
| Empty blocks / fee recipient | disabled initially / `0x5300000000000000000000000000000000000005` | Set `reth.sequencer.allowEmptyBlocks: true` when continuous production is desired; CLI derives recipient from `contracts.overrides.L2_TX_FEE_VAULT` |
| Builder / genesis gas limit | 30,000,000 | Reth values set the builder; `genesis.GAS_LIMIT` sets the genesis header |
| L2 base fee overhead | 420,000,000,000 wei | `contracts.L2_BASE_FEE_OVERHEAD`, applied during L2 contract initialization |
| RPC `--gpo.maxprice` | 420,000,000,000,000 wei | Internal and public RPC `reth.extraArgs` |
| Commit / blob scalar | 600,000,000 / 7,400,000,000 | `config.toml.example` (scaled by 10^9: 0.6 / 7.4) |
| Penalty factor | 10,000 | `config.toml.example` |
| Ethereum priority fee | 100,000,000 wei | Submitter and fee-oracle values |
| DA batch | `auto`, 2h, 512 blocks/chunk, 64 chunks/batch | Submitter values |
| DA chunk limits | 30,000,001 gas; 123,011 uncompressed bytes | Submitter values; a full 122,880-byte block plus 131 bytes of chunk overhead (core #1497) |
| DA publish | target/max 6 blobs; batch wait/liveness delay 1h | Submitter values; fee-oracle target also 6 |
| Fee-oracle writes | `live` | Fee-oracle values |
| Fee-oracle spike caps | L1 base fee 1e14 dogewei/gas; blob base fee 6e12 dogewei/blob gas | Fee-oracle values; both required in live mode from fee-oracle `v0.3.0-beta.10` |
| Withdrawal fee rate | 1,000,000 sat/kvB | `withdrawal-processor/WithdrawalProcessor.toml` |

For a fresh chain, copy `config.toml.example` to the deployment's `config.toml`.
`scrollsdk setup gen-l2-artifacts` passes that file to the contracts image;
`GenerateGenesis` reads it to produce genesis. The contracts repository's
`docker/templates/config.toml` carries the same initial fee parameters.

- **Gas limit:** `genesis.GAS_LIMIT = 30000000` is written into the genesis
  header. The builder value remains a separate runtime setting and matches it.
- **Oracle storage:** `contracts.COMMIT_SCALAR`, `BLOB_SCALAR` and
  `PENALTY_FACTOR` are written directly into genesis storage at the oracle
  predeploy. Initial contract deployment uses the same inputs and sets the
  penalty factor before the scalars.
- **L2 overhead:** `contracts.L2_BASE_FEE_OVERHEAD = 420000000000` is applied by
  `DeployScroll.initializeL2SystemConfig()` during initial L2 deployment, before
  ownership transfer and public launch. L2SystemConfig is a subsequently
  deployed proxy, not a predeploy populated by `GenerateGenesis`. The initial
  header value `genesis.BASE_FEE_PER_GAS` remains a separate bootstrap input;
  it also feeds the synthetic L1 interface and does not set the L2 floor.

These new gas-limit and overhead inputs require **rebuilt gen-configs and deploy
images containing the corresponding scroll-contracts changes**. Use the matching
images listed in [Contracts images](#contracts-images) below.
Merely adding keys while using an older image will not
activate them. Check the generated genesis gas limit and the initialized
`L2SystemConfig.baseFeeOverhead` before launch.

**Node constants remain a separate release requirement:** D48 / E10 and a
420,000 gwei cap are compiled into dogeos-reth
([dogeos-reth #19](https://github.com/DogeOS69/dogeos-reth/pull/19)) and need a
rollup-node release that pins it (`v0.3.0-beta.2` or later; the testnet examples
select `v0.3.0-beta.11` and mainnet needs a qualified image, see
[beta.11 image selection](core-beta11-images.md)). E10 is decided; D48
and the cap are confirmed, awaiting devnet validation. `MAX_L2_BASE_FEE` is
`420000000000000`, and `DOGEOS_MAXIMUM_BASE_FEE` re-exports it. D48 / E10 is a
new Tsuki entry, `DOGEOS_BASE_FEE_PARAMS_TSUKI = BaseFeeParams::new(48, 10)`;
the Feynman entry keeps `BaseFeeParams::new(8, 2)`. Neither genesis input nor RPC
`--gpo.maxprice` changes these compiled constants. Do not change zk guest pins
for this parameter update.

From Core `v0.3.0-beta.10`, D48 / E10 applies from TsukiV2 (`config.tsukiV2Time`),
and Core services refuse a genesis that still carries the retired
`config.tsukiFeeParamsTime`. A fresh chain sets `"tsukiV2Time": 0` (the rc.12
genesis template does); `scrollsdk` preflight reports a missing `tsukiV2Time`
as a blocker and a non-zero one as a warning.

For an existing network, apply the submitter's gas-per-chunk limit **before**
raising the builder gas limit, and raise the builder gas limit only after the
sequencer runs a release with the parent-relative gas-limit ramp (#19); an
older builder jumps straight to the new limit and followers reject the block.
Upgrade every validating node **before** setting 420 gwei overhead, and lower
the overhead to at most 10 gwei **before** rolling back to an old node binary.

`scrollsdk setup prep-charts` preserves template-owned batch/publish/fee policies,
Reth timing/gas settings and `reth.extraArgs`; it fills deployment facts such as
RPC URLs, signer references and the fee-vault recipient. Spec generation uses the
same committed SDK templates for `--bootstrap`, `--with-values` and `--values-only`
(default checkout: `../scroll-sdk`; override with `--sdk-dir`). Existing output
values supply operator policy overrides before spec inputs are projected. The
complete Reth argument list, timing, resource requests and empty-block choice are
retained on regeneration; new deployments start with `allowEmptyBlocks: false`.
Explicit spec inputs such as chain ID, genesis gas limit and RPC URLs still update.
Use `--force` when regenerating existing files and review the resulting values.
In particular, `max_open_l2_time` and `max_uncompressed_chunk_bytes_size` belong
only in the submitter values; the CLI does not model them in spec. Explicit spec
policy fields can supply overrides, but missing batch, publish and minimum-priority-fee
policy comes from SDK templates rather than a second set of CLI defaults.

## Core release configuration

The core service examples target **v0.3.0-beta.11**, pinned by digest. See the
[beta.11 image selection](core-beta11-images.md) and follow the
[beta.6 configuration checklist](core-beta6-configuration.md) for the signer
format, independent S3 targets, binary approval pins and proof identities.
Update the generated deployment configuration together with the images;
changing only the tags is not sufficient.

The [beta.5c upgrade checklist](core-beta5c-configuration.md) describes the
historical beta.5b-to-beta.5c transition only. Its statements about retaining
proof identities do not apply to beta.6. See the
[fresh deployment checklist](../docs/fresh-deployment-known-issues.md) for
owner access, Bridge funding, CubeSigner binding, retained L2 runtime
configuration and dstack bootstrap/monitoring. Copy the hidden `.scrollsdkignore`
when starting from these examples.

The [beta.5a configuration notes](core-beta5a-configuration.md) remain a historical
reference for native settings and memory diagnostics; their in-place upgrade
instructions describe beta.5 to beta.5a only.

## Contracts images

Use the matching `dogeos69/scroll-stack-contracts` rc.12 images for the three
contracts operations. rc.12 is the first release whose genesis template sets
`"tsukiV2Time": 0`, which Core `v0.3.0-beta.10` requires:

| Operation | Image tag |
| --- | --- |
| Generate L2 genesis and configuration | `gen-configs-dogeos-v0.3.0-rc.12` |
| Deploy contracts using `values/contracts-production.yaml` | `deploy-dogeos-v0.3.0-rc.12` |
| Verify contracts | `verify-dogeos-v0.3.0-rc.12` |

The deployment example pins `image.tag`. Use matching generation, deployment
and verification image versions for the same contracts release.

## Scripts

1. `l2-generate-txs.sh`: Generates transactions on the L2 network to produce more blocks.
2. `l1-generate-txs.sh`: Generates transactions on the L1 network to produce more blocks.
3. `clear-stuck-txs.sh`: Replaces transactions stuck in the mempool, useful when CCC gets overloaded.
4. `anvil-fund-accounts.sh`: Funds default L1 accounts from the prefunded local L1 devnet account.

## Dependencies

These scripts require the following dependencies:

1. [**yq**](https://mikefarah.gitbook.io/yq/): A lightweight command-line YAML processor.
   ```
   brew install yq
   ```

2. [**Foundry**](https://book.getfoundry.sh/): A toolkit for Ethereum application development.
   ```
   brew install foundry
   ```

## Usage

1. Ensure you have installed the required dependencies.
2. Make sure the scripts are executable:
   ```
   chmod +x examples/*.sh
   ```
3. Run a script from the repo root directory, for example:
   ```
   ./examples/l2-generate-txs.sh
   ```

Note: These scripts must be run from the root directory of the repository to ensure proper path resolution for the configuration file.

## Configuration

These scripts read configuration values from the `charts/scroll-sdk/config.toml` file. Ensure this file is present and properly configured before running the scripts.

## Notes

- The `clear-stuck-txs.sh` script may need manual nonce setting in some cases.
- Always review and understand a script before running it, especially when it involves sending transactions or modifying account balances.

For more information on Scroll SDK, refer to the main README in the root directory of this repository.

## Proof helper interface

`scrollsdk setup prep-charts` prepares and validates proof configuration. The
example Makefile only installs or removes the generated Kubernetes releases;
it does not provide a second proof setup interface. The normal non-DeploymentSpec
path is generated interactively into `.data/doge-config.toml`:

```bash
scrollsdk setup doge-config --proof-topology
```

Do not copy VK hashes or commitments into that file by hand. First,
`setup proof-materials` imports producer-generated artifact metadata and the
allow-listed identity environment, validates and copies the files, and records
the digest-pinned compiler and Worker images. `doge-config --proof-topology`
then combines that receipt with `.data/proof-aws.json` and deployment facts.
DeploymentSpec `proofTopology` is an advanced alternative source; both sources
must never be present at the same time.

DogeOS proof operation has three explicit fields: `mode = disabled|active`,
`generation = mock|real`, and `enforcement = observe|enforce`. The normal
rollout is `disabled/mock/observe`, then `active/mock/observe`, then
`active/real/observe`, and only after real proof health is confirmed,
`active/real/enforce`. `prep-charts` passes this source to the digest-pinned
dogeos-core compiler and installs its strict service-specific output.

The generated deployment uses the following conventional paths:

```text
.data/
├── generated/proof-topology/                 (versioned compiler bundle)
├── proof-aws.json                            (prepared non-secret AWS facts)
├── proof-deployment.json                     (single K8s install contract)
├── proof-materials-v1.json                   (validated import receipt)
├── proof-materials/                          (immutable imported files)
└── protocol_context.json                     (external Worker input)

proof-coordinator/
└── ProofCoordinator.toml                     (base replaced by compiler output)

withdrawal-processor/
└── WithdrawalProcessor.toml                  (native app config; TOML-owned)

values/
├── proof-coordinator-production.yaml
├── prover-worker-production.yaml
├── tso-service-production.yaml
└── withdrawal-processor-production.yaml      (K8s shape + secrets + switch only)

prover-worker-active/
└── docker-compose/                            (only for compiler-selected external Worker)
```

`bridge-init` records the complete genesis sequencer transaction in its
generated bridge output. `prep-charts` verifies that the decoded transaction
matches `protocol_context.json` and projects it into
`withdrawal-processor/WithdrawalProcessor.toml`; operators do not enter or
copy `genesis_sequencer_tx_hex` manually.

Copy `Makefile.example` into the deployment root as `Makefile`. No
DeploymentSpec is required for this flow. Prepare the artifact store,
import producer outputs and immutable image references, then initialize the
topology:

```bash
scrollsdk setup proof-tokens --secret-name <proof-secret> --aws-region <region>
scrollsdk setup proof-materials --generation mock
scrollsdk setup doge-config --proof-topology
```

The CLI creates no AWS resources. Prepare the proof bucket, workload roles and
token Secret with the infrastructure templates; `setup proof-tokens` only
initializes the Secret's token values. `.data/proof-aws.json` is written by
`setup aws` from a saved spec plan. Standalone `proof-materials` needs
`--generation` (or `--preparation-receipt`); without it, the command resumes the
saved plan's `proof-materials` stage. It prompts for the producer manifest,
identity environment, materializer binaries, and digest-pinned image references
when flags are not provided. It validates hashes and canonical identity
encodings; it does not reimplement the Rust/OpenVM calculations. `doge-config` prompts for the three
switches and deployment-owned endpoints. New deployments default to
`disabled/mock/observe`.
After initialization, prepare and validate the disabled-mode configuration,
then install it through Make:

```bash
cp Makefile.example Makefile
# Complete the normal bridge-init and local/KMS service-signer setup first.
scrollsdk setup prep-charts -N
scrollsdk setup deployment-preflight --deployment-dir .
make reconcile-proof-services
```

When the withdrawal processor values register the CubeSigner signer with the
TSO, `reconcile-proof-services` installs the TSO, then the CubeSigner signer,
then the withdrawal processor. The signer install passes only once its policy
attachment is executed and its session is valid. Until then the target stops
before the withdrawal processor, which is intended: a withdrawal processor
started without the signer sends a proposal the TSO cannot complete, and the
withdrawal processor does not retry an AdvanceL2 with a proposal on record until
another WF transaction moves its replay head. See
[bridge-operator-deployment.md](bridge-operator-deployment.md).

External signer operators follow the
[signer kit README](../partner-kit/attestation-signer/README.md). Before bridge
genesis, each runs `./signer.sh init` and sends you its public `identity.json`.
Add the agreed signer ID (a DNS label) to each file, then import them:

```bash
mkdir -p descriptors
jq --arg id signer-a '. + {id: $id}' signer-a/identity.json > descriptors/signer-a.json
scrollsdk setup attestation-signer --descriptor-dir descriptors
```

In the staged spec flow, `scrollsdk setup signer-kit` writes the signer
**deployment kit** (the same writer as `scrollsdk setup export-deployment-kit`)
and `scrollsdk setup signer-kit-publish` pauses.
Publish the kit directory (`deployment-kit-k-<12 hex>/`, or an archive of it)
unchanged at an immutable https URL and put the URL and manifest SHA-256 on the
deployment's Governance record. Record it by saving
`{"url": "<https URL>", "manifest_sha256": "<sha>"}` as
`.scrollsdk/inputs/deployment-kit/published.json` and rerunning
`setup signer-kit-publish` (standalone:
`scrollsdk setup export-deployment-kit --published-url <https URL>`).
Each signer runs `./signer.sh import <kit-dir> <manifest-sha256>`, fills its own
RPC source sets in `attestation-signer.toml`, and runs `./signer.sh start`.
There are no signer receipts. The deployment is not accepted until, after
rollout, `scrollsdk setup deployment-preflight --proof-live --kube-context <context>
--namespace <namespace>` passes: every registered attestation signer must show a
fresh authenticated TSO poll.

External signers poll TSO outbound; they need no reachable endpoint. The kit
binds its HTTP and metrics ports to host loopback by default.

For a deployment that will later use real proving, import the software
identities and Bridge-bound material before selecting `generation = real`.
Disabled mode still stores the active profile. PC remains deployed with its
minimal idle `dev_dummy`/local-filesystem chart configuration, while Worker is
not started and WP does not publish proof work.
An explicit real-generation preflight can be run before scheduling a GPU:

```bash
scrollsdk setup proof-materials --generation real
scrollsdk setup doge-config --proof-topology
scrollsdk setup prep-charts -N
scrollsdk setup proof-topology-compile --preflight real
scrollsdk setup deployment-preflight --deployment-dir .
make reconcile-proof-services
```

After selecting `mode = active`, `generation = real`, and
`workerLaunch = external`, rerun `prep-charts`. GPU Workers are started by
[Capacity Manager](capacity-manager.md); the retired `setup proof-worker`
bundle hydration is no longer part of the CLI. Preflight never starts a Worker.

`prep-charts` embeds the compiler-rendered WP/PC native TOML and generated
program manifests into the final Helm values. `deployment-preflight` validates
those self-contained values and the schema-v7 deployment contract once before
deployment. The Makefile then invokes ordinary, visible `helm upgrade -i`
commands; it does not call back into scrollsdk or reconstruct compiler paths.
Disabled mode keeps PC at one idle replica and projects Worker to zero replicas.
Real/external also keeps the local Worker at zero; Capacity Manager starts the
external GPU Workers. Active compilation replaces PC's idle config
with the complete compiler-rendered topology without scaling PC.

The default installation check blocks proof-owned managed-block or manifest
drift, while ordinary WP/TSO values and shared native-config drift are warnings.
The proof checks in `scrollsdk setup deployment-preflight` and
`setup export-deployment-kit` currently skip the whole input configuration
file's hash comparison. This check is temporarily disabled in the CLI so edits
such as Grafana account configuration do not block deployment kit export. The original source hash is still recorded.
Proof mode/generation/enforcement, generated proof artifacts, selected materials,
and protocol-context integrity checks remain enabled.

The remaining proof-related Makefile variables are only Kubernetes deployment
overrides: `NAMESPACE`, `PROOF_COORDINATOR_CHART`,
`PROOF_COORDINATOR_CHART_VERSION`, `ETH_DA_SUBMITTER_CHART`,
`ETH_DA_SUBMITTER_CHART_VERSION`, `PROVER_WORKER_CHART`,
`PROVER_WORKER_CHART_VERSION`, `WITHDRAWAL_PROCESSOR_CHART`, and
`WITHDRAWAL_PROCESSOR_CHART_VERSION`.

For the authoritative end-to-end order, partner descriptor/policy handoff,
activation gates, mock-versus-production behavior, and lifecycle acceptance,
follow the
[DogeOS proof system operator runbook](https://github.com/DogeOS69/scroll-sdk-cli/blob/main/docs/proof-operator-runbook.md).

For attestation key replacement after deployment, follow the
[bridge operator rotation workflow](attestation-rotation.md). The signer side uses
the independent Docker tools in `partner-kit/attestation-signer`.
