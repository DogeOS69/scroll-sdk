# Prepare from a complete DeploymentSpec

Supported public applications use [existing ALB references](existing-alb.md) on AWS. Add
`infrastructure.aws.alb` for exposed endpoints before final chart preparation;
application Helm releases must not own the ALB lifecycle.

Choose [deployment-spec.testnet.example.yaml](deployment-spec.testnet.example.yaml) or
[deployment-spec.mainnet.example.yaml](deployment-spec.mainnet.example.yaml), together with
[deployment.env.example](deployment.env.example). The spec selects deployment
intent for `scrollsdk setup plan` and the staged preparation commands.
Operator inputs, automatically generated artifacts and external approval handoffs
are described below. Enforcing-policy evidence remains a separate integration
boundary; see the completion limits before using this starter.

For the ordered command sequence and handoff checklist, see
[Bridge operator deployment sequence](bridge-operator-deployment.md).

## Selected scope

Both examples prepare a deployment with the beta.6 production Bridge
outpoint flow, two Reth sequencers, two bootnodes, AWS KMS signing identities for
eth-da-submitter, fee-oracle, both L2 sequencers and the Dogecoin Bridge sequencer,
and a SQLite dstack controller
with imported Vast.ai credentials. P2P nodekeys remain local. Both the
attestation and recovery cohorts use 2-of-3; Bridge funding requires 6 confirmations.
It selects `active / real / enforce` proofs. The approved release producer
generates this deployment's Bridge-bound compiler identity; no hand-written
compiler identity or mock proof hashes are accepted.

| Setting | Testnet example | Mainnet example |
| --- | --- | --- |
| Instance / environment | `dogeos-testnet` / `testnet` | `dogeos-mainnet` / `mainnet` |
| Kubernetes namespace | `default` | `default` |
| Dogecoin network | `testnet` | `mainnet` |
| Ethereum DA chain / chain ID | `sepolia` / `11155111` | `mainnet` / `1` |
| Pending blob transactions (CLI default) | `10` | `8` |
| L2 chain ID | `221122`; review for your chain | `1122005` |
| CubeSigner mode | `production_verifier_key_policy` | `production_verifier_key_policy` |
| Deposit / withdrawal fee | 1 DOGE / 1 DOGE | 1 DOGE / 1 DOGE |

The mainnet spec is a preparation template, not a claim of production readiness.
The mainnet L2 chain ID is `1122005`. Set mainnet Dogecoin identities/RPC.
Each spec already includes public execution and beacon URLs for its DA network;
Fee Oracle samples Ethereum mainnet in both examples.
Both examples use CubeSigner `production_verifier_key_policy`. After the protocol
context and policy artifacts exist, complete publication, Council approval and
attachment through the governance flow on both testnet and mainnet. During staged
preparation, `setup proof-materials` pauses at `charts` and creates
`deployment/.scrollsdk/inputs/cubesigner-policy/receipts.json`. Complete that
input with the governed receipt references, then rerun `setup proof-materials`;
do not edit the frozen spec or managed `doge-config.toml`. The CLI fills the
protocol-context reference and imports verified evidence before `prep-charts`.
For standalone generation without a saved preparation plan, supply
`bridge.cubesigner.policyReceipts` in the spec instead. Receipts include `release`,
`attachment` and `protocolContext` file references (`path` and `sha256`) plus the
CubeSigner `environment` and `organization`; obtain them from the completed
workflow, not from invented hashes. See the CLI's
[CubeSigner evidence handoff](https://github.com/DogeOS69/scroll-sdk-cli/blob/v0.3.0/docs/proof-config-transactions.md#cubesigner-receipts-and-external-signer-evidence)
for the receipt contract.

Select only `dogecoin.network`: `mainnet`, `testnet` or `regtest`. The CLI derives
the fixed L1 chain ID (`1`, `111111` or `5555555`) for every generated consumer.
`network.l1ChainId` is not a spec input; remove it from older specs.
`network.l2ChainId` selects the L2 chain (`1122005` for mainnet). The Ethereum DA chain ID is
separate: `ethereumDa.chainId` is `11155111` for Sepolia or `1` for Ethereum mainnet.

The public endpoint defaults are listed directly in each spec:

| Endpoint | Mainnet spec | Testnet spec |
| --- | --- | --- |
| Ethereum execution | `https://ethereum-rpc.publicnode.com` | `https://ethereum-sepolia-rpc.publicnode.com` |
| Ethereum beacon | `https://ethereum-beacon-api.publicnode.com` | `https://ethereum-sepolia-beacon-api.publicnode.com` |
| Fee Oracle sampling | `https://ethereum-rpc.publicnode.com` | `https://ethereum-rpc.publicnode.com` |

These credential-free URLs come from [PublicNode](https://ethereum.publicnode.com/).
Review provider limits and blob-broadcast support for your workload.
For authenticated endpoints, replace the corresponding spec value with
`$ENV:ETHEREUM_RPC_URL`, `$ENV:ETHEREUM_BEACON_RPC_URL` or
`$ENV:FEE_ORACLE_ETHEREUM_RPC_URL`, and fill the matching optional entry in private
`deployment.env`. Store the complete URL, including any API key, only in that env
file. An env entry alone does not override a literal URL in the spec.
Fee Oracle sampling is independent of DA publication and does not change its L2
transaction destination.

The matching CLI exports these URLs to private `secrets/*.env`, uploads them with
`push-secrets`, and projects ExternalSecret references into the service values.
eth-da-submitter, l1-interface, withdrawal-processor and fee-oracle receive URLs
from their existing service Secret flow. The proof coordinator uses the separate
`proof-coordinator-rpc-env` Secret for its bridge and scroll-batch materializers.
Only materializer/provider sections present in the compiled configuration receive
RPC overrides; absent or mock-only materializers do not acquire partial tables.
Compiler-owned proof tokens stay in their existing store. The scroll-monitor
balance exporter uses `scroll-monitor-balance-env`. KMS signing does not remove these RPC Secrets.
Keep provider URLs out of ConfigMaps, Helm values, shared plans and deployment
reports. A frontend/browser RPC is visible to its users and must use an endpoint
intended for public clients; this server-side secret flow does not conceal it.
External attestation-signer RPC configuration is managed separately.

For spec deployments, the default AWS Secrets Manager prefix is
`dogeos/<eksClusterName>/<namespace>/<metadata.name>`. This separates instances in
different clusters or namespaces without another required input. The CLI saves
that choice in the private deployment configuration; generated ExternalSecrets,
`setup upload-secrets` and a later standalone `push-secrets` use the same prefix. Do not
repeat it as a command-line flag in the normal workflow.

To reuse an existing store layout, set `infrastructure.aws.secretsPrefix` explicitly.
An explicit `preparation.secretUpload.awsPrefix` is also honored; if both fields
are set, they must agree or generation fails before upload. Explicit prefixes
remain operator-owned, including nested paths. Reusing an explicit prefix across
deployments intentionally shares those secret names; automatic isolation applies
to the default prefix, not an explicit override.

After changing an endpoint, regenerate and upload the service secrets. External
Secrets refreshes the Kubernetes Secret, but running processes keep their old
environment until their Pods restart. Update the release values to remove any old
plaintext RPC entries, wait for ExternalSecret readiness, and restart the affected
workloads as part of the endpoint change. A Helm upgrade alone may not restart a
Pod when only an external secret's contents changed.

Ethereum DA mainnet requires `publish.maxPendingBlobTxs: 10`,
`confirmationDepth: 8` and `finalizationDepth: 8`. The CLI fills omitted values
and rejects conflicting explicit settings when `ethereumDa.chain` resolves to
`mainnet`. Update existing mainnet inputs before regenerating; older CLI releases
may still apply the previous policy. Sepolia/devnet retain their existing behavior;
the testnet spec explicitly selects confirmation/finalization depths of `1/64`.
For direct Helm installations, set the three corresponding
`DOGEOS_ETH_DA_SUBMITTER_PUBLISH__MAX_PENDING_BLOB_TXS`,
`DOGEOS_ETH_DA_SUBMITTER_ETHEREUM__CONFIRMATION_DEPTH` and
`DOGEOS_ETH_DA_SUBMITTER_ETHEREUM__FINALIZATION_DEPTH` values to `"10"`, `"8"`,
and `"8"`; the generic values template is not a network-aware validator.
These depths use Ethereum tip height minus transaction inclusion height. They
do not replace the DA readers' `safe`/`finalized` checks.

Bridge fees match `config.toml.example`: 1 DOGE per deposit, 1 DOGE per
withdrawal and a 1 DOGE minimum withdrawal amount. The withdrawal fee is added
on top of the amount, so the smallest withdrawal costs 2 DOGE (dogeos-core#1821). `depositFeeSats` uses Dogecoin's
8 decimals, so 1 DOGE is `100000000` sats. The CLI converts it to
`contracts.DEPOSIT_FEE = "1000000000000000000"` in L2 wei (18 decimals); withdrawal
and minimum withdrawal values already use L2 wei.

Core service images, including the KMS-enabled withdrawal-processor, use
`v0.3.0-beta.11`, pinned by digest. See [the release pins](core-beta11-images.md).
The spec selects KMS for the sequencer; the fee wallet still uses a local key.
The contracts deployment example uses rc.12. Select the matching rc.12 genesis
and verification images explicitly when using a CLI release whose defaults are
older; see [Contracts images](README.md#contracts-images). Fresh-chain defaults
are 30,000,000 gas, 2-second blocks and a 1,400 ms build window.
Empty blocks are disabled by default (`reth.sequencer.allowEmptyBlocks: false`);
the block interval does not require producing a block when there is no eligible work.
Reth has its own release lineage; its tag must be selected explicitly. Both
starters pin `templates.sdkRevision` to `d082e6e0476c45f1d0999afd87a3ac4650c701b4`,
the merge of [SDK PR #239](https://github.com/DogeOS69/scroll-sdk/pull/239) on
`v0.3.0-develop`. It carries the Core v0.3.0-beta.11 values templates, the
application-owned ALB/NLB charts and the chart pins the current CLI checks.
Fetch that commit into the SDK checkout used by `--sdk-dir` before planning,
and check that it is present:

```bash
git -C /path/to/scroll-sdk fetch origin d082e6e0476c45f1d0999afd87a3ac4650c701b4
git -C /path/to/scroll-sdk cat-file -e 'd082e6e0476c45f1d0999afd87a3ac4650c701b4^{commit}'
```

Fetching `v0.3.0-develop` also brings it in while that branch contains it.

The pin selects committed templates and matching chart versions; working-tree
edits do not affect it. A later reviewed revision can replace the pin when it
carries newer defaults. Install the matching published chart versions,
or build and use the charts from that exact SDK revision locally. Plan checks
selected binding support before querying CubeSigner or resolving proof releases.
The stage commands keep the frozen revision even if the checkout advances.

Use a CLI build containing `setup plan` and the stage commands from `setup aws`
through `setup upload-secrets`. Check `scrollsdk setup plan --help` before
starting. AWS, Kubernetes and the external RPCs referenced here already exist.
PostgreSQL is needed when deploying Blockscout, or when explicitly selecting PostgreSQL for dstack. The SQLite example does not
select Blockscout database initialization; PostgreSQL can be deferred while
preparing the chain. AWS resources are prepared outside the CLI with your
infrastructure templates and referenced from the spec: the five KMS signing keys
(DA submitter, fee oracle, the two Reth sequencer signers in `identities`, and the
Bridge sequencer key in `preparation.bridge.production.sequencerKms`), the
workload roles in `infrastructure.aws.roles`, the proof and blob buckets and the
proof token Secret. Each is selected with `action: reuse` (`configure` for the
blob bucket). `setup aws` reads and pins them and changes no AWS resource; `setup proof-publish`
publishes the real proof program bundle. Runtime Secrets are uploaded by the
later `setup upload-secrets` stage. Plan itself does not provision resources;
generated configuration does not establish runtime access.

## Public application ALBs and other ingresses

Both starters explicitly select `infrastructure.aws.alb.mode: existing`. Before
`setup plan`, fill the three ALB/HTTPS-443 listener pairs and all seven HTTP/IP
target groups. Resources must belong to the configured AWS account, region and
EKS VPC. Set `infrastructure.kubeContext` to that EKS cluster. The TSO and Proof
Coordinator must use separate ALBs; the other public applications may share the
`public` ALB. Each binding uses a distinct target group. `serviceRef` names and
ports match the pinned templates and Makefile release names; review them if you
change a release name or Service override.

ALBs, ACM certificates, DNS, security groups and forwarding rules are externally
managed. Application Helm releases own only their TargetGroupBindings. Generation
disables the selected Kubernetes Ingresses and retains their host/path metadata
for verification. Do not enable those Ingresses or use their certificate/group
annotations to configure the external ALBs. Other applications, such as dstack
and an enabled Grafana ingress, retain their ordinary ingress configuration.

Configure the external HTTPS listener certificates for the generated hostnames.
HTTP RPC (`rpc.<baseDomain>`) and WebSocket RPC (`ws-rpc.<baseDomain>`) need
separate host rules and target groups. Blockscout `/api` and `/api/*` rules must
precede its frontend `/*` rule. TSO exposes only `/health`, `/signer` and
`/signer/*`; do not forward its private management routes. Proof Coordinator
requires an ALB idle timeout of at least 120 seconds. Target-group health checks
must match the retained application values, including success codes.

Set the chosen TSO ALB subnet CIDRs in
`values/tso-service-production.yaml` under `networkPolicy.allowFrom.edge` before
final render. Keep `preparation.tsoAlbEdge` disabled for existing ALBs. The
remaining internal peer restrictions and CNI enforcement still apply.

`setup aws` reads the selected ALBs' subnets, security groups and DNS names, and
`setup render` writes the target-group bindings into the production values. The
CLI does not audit listener rules, certificates or security groups. Run these
checks from the generated deployment directory:

```bash
scrollsdk setup deployment-preflight
# After application installation, check bindings, target health and reachability:
scrollsdk test ingress --config config.toml
```

Final AWS chart preparation rejects enabled public application ingresses without
an existing binding. To omit a public endpoint, remove its binding and explicitly
disable its corresponding ingress in operator values; remove any stale binding
and `existingAlbBinding` marker when migrating an already generated deployment.
See the [existing-ALB guide](existing-alb.md)
for routing, NetworkPolicy and lifecycle checks. Bootnode TCP P2P NLBs remain
separate. These templates and checks do not establish live deployment acceptance.

## Prepare the private inputs

Create an operator-owned directory outside both source repositories. Keep the
future `deployment/` directory absent or empty for `plan`:

```text
private-instance/
  deployment-spec.yaml
  deployment.env
  inputs/                     # other external inputs, when selected
  deployment/                 # created by setup plan
```

From the scroll-sdk checkout, copy the examples into that private directory:

```bash
# Choose ONE spec; use deployment-spec.mainnet.example.yaml for mainnet.
install -m 600 examples/deployment-spec.testnet.example.yaml /private/instance/deployment-spec.yaml
install -m 600 examples/deployment.env.example /private/instance/deployment.env
```

Create `/private/instance` first, using your own writable location with private
permissions. Edit the copies. Every `REPLACE_WITH_*`, `TODO_*`, `*.example.invalid`
and marked numeric value is an operator input. These are deliberately unusable
placeholders, not working identities or credentials.

| Input | Required action |
| --- | --- |
| Infrastructure, endpoints and domains | Fill the existing ALB/listener/target-group references and EKS kubeContext as described above. Select the existing cluster/namespace, PostgreSQL host/user and the matching Dogecoin RPC. Review the public execution/beacon URLs in the selected spec; use private `deployment.env` references for authenticated providers. Select Fee Oracle Ethereum sampling independently. Set `frontend.baseDomain` once. The proof URL derives from its `proofCoordinator` subdomain and dstack ingress defaults to `dstack.<baseDomain>`; explicit endpoint overrides remain supported. |
| Environment file | Fill the referenced environment variables, `DOGECOIN_FEE_WALLET_KEY` and `VASTAI_API_KEY`; review the three Ethereum endpoint defaults in the spec. The KMS/SQLite example does not use `DOGECOIN_SEQUENCER_KEY`, `SEQUENCER_SIGNING_KEY` or `DSTACK_DATABASE_URL`. |
| Owner, fee-vault recipient and deployment salt | Select the owner address, an independently controlled Dogecoin P2PKH fee-vault recipient, and a unique deployment salt. Preparation creates the deployer account unless the spec explicitly imports one. |
| Reth image tags | The testnet example selects `dogeos69/rollup-node:v0.3.0-beta.11@sha256:3093903e…563d1` for RPC, sequencer and bootnodes: the dogeos-rollup-node release Core `v0.3.0-beta.11` is rolled out with. The mainnet example leaves the three tags as `TODO_QUALIFIED_ROLLUP_NODE_TAG`; select a reviewed mainnet release and pin it by digest. Review compatibility with the selected chain configuration before deployment; keep all three roles on the same release. Reth and Core use independent release versions. |
| Bridge public keys | Select the CubeSigner role ID (and key ID for a multi-key role); plan queries the TEE public key. Preparation obtains the Bridge sequencer public key from KMS and derives the fee-wallet public key from its environment WIF. Supply three recovery slot hashes from the holders' hash cards using [Prepare the Bridge keys](#prepare-the-bridge-keys); never their public keys. |
| Bridge policy | Replace `timelock: 100` with a reviewed future Dogecoin block height below 500,000,000. Attestation selects 2-of-3 and recovery 2 of 3 hashed slots (mainnet generation refuses fewer than 3 slots or a threshold below 2); funding requires 6 confirmations. Review these policies and funding budgets. The initial sequencer amount remains exactly 42,069,000 satoshis. |
| Ethereum anchor | Keep `ethereumAnchor.blockTag: finalized` for a fresh deployment. `setup bridge-funding` resolves and saves the finalized block hash/height with transaction index 0 before DA starts. An explicit historical `blockNumber` and `transactionIndex` pair is available for reviewed overrides; do not combine it with `blockTag`. |
| Attestation identities | Fill `bridge.attestation.signers` from approved Governance records: one `name`, `attestationPubkey`, `transportPubkey` and `transportMldsaPubkey` (the ML-DSA-65 transport key that dogeos-core #2018 requires) per signer, in initial Bridge public-key order. `bridge.attestation.threshold` selects the required signatures; the member count derives from the list. No descriptor files or publicly reachable signer endpoints are required. |
| Proof software release | Keep `preparation.proofRelease.version: v0.3.0-beta.11` or select the reviewed compatible version. Plan retrieves the official release manifest and checksum, validates them and freezes image pins. No manifest file or SHA256 is an operator input. If the release is missing, plan reports a core release dependency before resource creation. |
| Workload roles and KMS keys | Fill `infrastructure.aws.roles` with the existing same-account role ARNs and each `kms.keyId` / `sequencerKms.keyId` with an existing key ARN, ID or alias. The roles must already allow their KMS signing, S3 and Secret access; the withdrawal-processor role also signs with the Bridge sequencer key. |
| Proof resources | The example selects `preparation.proofAws: {action: reuse, publicReadMode: existing-public-s3}`: setup aws reads the existing proof bucket and token Secret metadata and writes `proof-aws.json`. Use `existing-gateway` with `publicEndpointUrl` for a gateway or CDN origin; optional `secretName` selects a nonstandard Secret. Public read access is configured outside the CLI. Access/readback still needs validation during publication. |
| dstack credentials | Set `VASTAI_API_KEY` in the private environment file. `vastaiApiKeyEnv` names that variable; no extra key file is needed. The alternative `vastaiApiKeyFile` remains supported; choose only one. Importing credentials does not rent GPUs. |
| Blob/proof buckets | Select two distinct existing buckets; `setup aws` reads the blob bucket selected by `archive` and the proof bucket selected by `proofAws`. Configure proof storage only at `proofArtifacts.s3`, and blob storage at `ethereumDa.blobArchive.s3`. The CLI derives Coordinator and Topology bucket/region/prefix/endpoint settings; repeating those fields in the spec is rejected. Proof region defaults to `infrastructure.aws.region`; set `proofArtifacts.s3.region` only for a different region. For AWS S3, omit `publicBaseUrl` to derive `https://<bucket>.s3.<region>.amazonaws.com`. Set it for a different HTTP read origin, such as a CDN or gateway; it must serve the same blob objects. Keep `keyPrefix` separate. Deriving a URL does not configure public-read permissions. Separate prefixes in one bucket are insufficient. |

`bridge.recovery.timelock` is an absolute Dogecoin block height chosen for this deployment,
not a duration or a fixed release constant. Core defines
`MIN_RECOVERY_DELAY_BLOCKS = 259200` and, from Core #1768,
`MAX_RECOVERY_DELAY_BLOCKS = 525600` in `crates/bridge_script_utils`. A genesis
timelock must lie between the genesis anchor height plus 259,200 and the anchor
plus 525,600, inclusive; the anchor is the block that confirms the genesis
sequencer output. The same window, measured from the transition's CLTV anchor,
applies when a RotateKey transition is admitted and verified. The
bridge-generation tool rejects a height outside the window; it does not choose
one. The CLI checks the timelock against the earliest possible anchor before it
asks for funding, and against the actual anchor afterwards, so leave margin for
funding delays. A height that passes initial preparation does not by itself
satisfy later rotation policy. Review the recovery horizon for production, and
do not copy the builder's `525600` default as a live-network absolute height.
Once funded, changing the script's timelock changes the Bridge address and
requires the protocol's reviewed rotation process; editing the deployed spec
does not update an existing Bridge.

PostgreSQL settings can remain unconfigured while Blockscout is deferred and
dstack uses SQLite. Do not select `preparation.databases: [blockscout]` until its
database is ready. If the spec still references `$ENV:DB_ADMIN_PASSWORD`, keep
that variable defined in the env file: generic environment resolution still
requires it, even though no database connection is made at this stage. This does
not make the generated Blockscout configuration ready to deploy.

`frontend.externalUrls.l1Rpc` and `l1Explorer` are projected into frontend
configuration; they are not unused fields. They can remain illustrative while
testing chain preparation, but must be reviewed before enabling the frontend.
`l1Rpc` also feeds contract verification when that optional configuration is
selected. Neither field replaces `dogecoin.externalRpc.url` for Bridge RPC calls.

### Configure proof storage once

```yaml
proofArtifacts:
  s3:
    bucket: replace-with-unique-proof-bucket
    keyPrefix: dogeos-devnet/proofs
    # region: us-east-1  # optional; defaults to infrastructure.aws.region
```

Coordinator, Withdrawal Processor, topology compiler and proof AWS preparation
consume this one store. The generated service configurations still contain their
required storage fields; the source spec does not repeat them. Do not set
`proofCoordinator.artifactStore.bucket/region/keyPrefix/endpointUrl/forcePathStyle`,
`proofTopology.active.artifactStore.bucket/region/keyPrefix/endpointUrl/forcePathStyle`,
or `proofTopology.deployment.artifactKeyPrefix`. These are rejected even if they
match the canonical store. For nonstandard S3 services, set `endpointUrl` and
`forcePathStyle` once under `proofArtifacts.s3`. Normal AWS S3 endpoint and access
style are derived automatically. Consumer tuning such as `maxReadBodyBytes`
remains separate from storage coordinates.

External file paths in `preparation` are relative to the **output deployment
directory**. With the layout above, `../inputs/...` resolves to the correct sibling
directory. Absolute paths are also supported. Plan needs read access to the official
GitHub proof release; optional `GH_TOKEN` / `GITHUB_TOKEN` supports private
repository access and authenticated API limits. Keep tokens outside source control.
External receipts may arrive later; a stage waits when a required receipt is missing. Missing environment
credentials also produce an actionable wait.

## Select the CubeSigner TEE identity

Set `bridge.cubesigner.identity.roleId` to the existing role ID. If the role has
more than one key, also select `keyId`. Authenticate the `cs` CLI before planning.
Plan queries role membership and key metadata, converts the public key to valid
compressed SEC1 secp256k1 bytes and freezes both the role metadata and Bridge TEE
public key. Preparation reuses that resolved identity without querying CubeSigner again.
No private key is exported, and no session is copied into the spec.

The normal example omits `bridge.cubesigner.publicKey` and `bridge.cubesigner.roles`. An
explicit public key remains an advanced input; if combined with an identity
lookup it must match the queried key. Explicit full `roles` and `identity` are
mutually exclusive. Creating the hosted key and authorizing runtime signing
sessions remain CubeSigner owner operations.

## Prepare the Bridge keys

The production spec selects a KMS key for the Dogecoin Bridge sequencer and
imports an independently managed local fee-wallet key. These are distinct from
the L2 sequencers' AWS KMS keys and are not derived from a helper seed.
Decide who controls each key before running plan:

| Identity | How to obtain the public input | Private material |
| --- | --- | --- |
| Dogecoin Bridge sequencer | Set `preparation.bridge.production.sequencerKms: {action: reuse, keyId: <existing key>}`; setup aws reads and pins its ARN and public key. | The private key stays in AWS KMS. |
| Dogecoin fee wallet | `setup bridge-funding` derives and pins its public key and funding address; no spec fields are needed. | Put its compressed WIF in `DOGECOIN_FEE_WALLET_KEY` in the private environment file. |
| Three recovery holders | Each holder creates their own key on their own device and supplies only its hash card: the `HASH160` of the compressed public key (its slot hash). Fill the three `bridge.recovery.slotHashes` entries in the agreed slot order. | Each holder retains their private key and backup; never collect recovery public keys or private keys. |
| CubeSigner TEE | Provide the role/key reference described above; plan resolves the public key. | The hosted private key stays in CubeSigner. |
| Three attestation signers | Copy each approved Governance record's paired public keys into `bridge.attestation.signers`. | Each partner retains their signer credentials. These are separate from the recovery keys. |

With `sequencerKms: {action: reuse, keyId: ...}`, setup aws reads the existing
key, pins its ARN and compressed public key, and derives the sequencer funding
address from it and the TEE public key: the sequencing 2-of-2 described under
funding below. It does not create a key, assign an alias or grant permissions:
`infrastructure.aws.roles.withdrawalProcessor` must already permit
`kms:GetPublicKey` and `kms:Sign` on it. Region defaults to
`infrastructure.aws.region`. No sequencer WIF or public-key transcription is
needed. The local alternative is `sequencerPublicKey` plus `sequencerKeyEnv`;
do not combine those fields with `sequencerKms`.

Recovery holders do **not** need a Dogecoin node. Since Core `v0.3.0-beta.11`
(Core #2051) the Bridge script commits only to each holder's slot hash, the
`HASH160` of their compressed public key; a holder's public key first appears
on chain in a recovery spend. Give each holder the
[offline recovery-key guide](../partner-kit/recovery-key/README.md). With a CLI
build whose `helper recovery-key` writes a hash card, each runs this on their
own machine:

```bash
scrollsdk helper recovery-key --network testnet --output "$HOME/.dogeos-recovery-key"
```

Each holder retains `recovery-key.private.json` and sends only the hash card
`recovery-slot-hash.json`. Copy the `hash160` from each of the three hash cards
into `bridge.recovery.slotHashes` in the agreed slot order, and have a second
person confirm each value against the hash the holder's machine displays. Check
that the network matches and all three slot hashes are distinct. A slot may not
be the hash of the TEE key, an attestation key or either key's negation; the
CLI and Core refuse such a policy. The commitment is fixed for the Bridge's
life: every RotateKey copies it, so replacing a holder means a new genesis.
The command uses local cryptographic randomness and needs no RPC, node, AWS,
CubeSigner account or deployment spec. Keys created by an earlier CLI were
handed over as public keys: create new ones for a hashed-recovery Bridge. A repeated create refuses to overwrite
the directory; `--action inspect` verifies the saved key or restored backup.
This software-key helper is for rehearsal; it does not implement hardware custody
or the emergency recovery transaction signing workflow. Production custody must
also demonstrate signing the actual Bridge recovery script and preserve its
public configuration, slot order and timelock.

For the local fee wallet (and the optional local sequencer backend), one option is Dogecoin Core with
wallet support enabled, plus `dogecoin-cli` and `jq`. Use a wallet you control,
with local RPC authentication already configured. A public RPC provider cannot
create or export your private wallet keys. If you have no wallet yet, initialize
and back up an operator-owned Dogecoin Core wallet first; the example below
assumes it is running. Use `-regtest` for regtest, or omit `-testnet` for mainnet.

For a **new** deployment, obtain a fee-wallet address:

```bash
bridge_fee_address=$(dogecoin-cli -testnet getnewaddress)
```

There is no fee-wallet public key to transcribe into the spec. `setup bridge-funding` derives it
and the funding address from the WIF below. Record the address in your private deployment records.
When resuming an existing deployment, use its recorded addresses instead of
calling `getnewaddress` again.

Export the fee-wallet key to a private file. If the wallet is
encrypted, unlock it using your wallet's normal secure procedure first. The
commands below create a fresh private directory under your home directory and
redirect WIF output into files, without printing private keys:

```bash
umask 077
bridge_key_dir=$(mktemp -d "$HOME/.dogeos-bridge-keys.XXXXXX")
dogecoin-cli -testnet dumpprivkey "$bridge_fee_address" > "$bridge_key_dir/fee-wallet.wif"
```

Check that the export succeeded. Using a private editor, put its contents
into `DOGECOIN_FEE_WALLET_KEY` in your existing `deployment.env`, preserving
the other entries. Keep that file mode `0600` and outside version control.
Do not paste the WIF into the spec, shell commands, chat or logs. Retain the
wallet backup; `setup bridge-funding` validates the WIF and selected network, then pins only its
public key and address in `.data/bridge-fee-wallet.json`. Resume refuses a changed
fee-wallet identity. Creating this key sends no transaction;
wait for the funding instructions of `setup bridge-funding` before making payments.

Custodians who already use Dogecoin Core can alternatively obtain their recovery
public key with `getnewaddress` / `validateaddress`. They do not export their
private key to the operator. Do not reuse the sequencer, fee-wallet or
attestation signing keys for recovery.

The wallet commands above follow Dogecoin Core's
[getnewaddress implementation](https://github.com/dogecoin/dogecoin/blob/v1.14.9/src/wallet/rpcwallet.cpp),
[validateaddress implementation](https://github.com/dogecoin/dogecoin/blob/v1.14.9/src/rpc/misc.cpp),
and [dumpprivkey implementation](https://github.com/dogecoin/dogecoin/blob/v1.14.9/src/wallet/rpcdump.cpp).

### Generate genesis first and stop

To review genesis before the Bridge and service stages, run only the first
stages:

```bash
scrollsdk setup plan
scrollsdk setup aws
scrollsdk setup genesis
```

Each stage runs only itself, so preparation stops after `setup genesis`.
`setup aws` reads and pins the existing KMS keys and other AWS resources selected
in the spec and prepares the identities; it creates no AWS resource.
`setup genesis` pins the deployer, invokes the contracts generator and writes
`deployment/.data/genesis.json` alongside `deployment/values/genesis.yaml`. It
needs a local SDK checkout and Docker for the contracts generator (or the
explicit local contracts backend). It does not fund wallets, initialize the
Bridge, or install services. Continue later with `scrollsdk setup bridge-funding`
in the same deployment directory; completed stages are not replayed.

The genesis-only plan (`--until genesis`) and its reduced input set are retired
with `setup apply`. `setup plan` validates the complete spec, including the
CubeSigner identity and proof release, before any stage runs. Changed genesis
inputs need a new plan; do not edit the generated files or delete the
deployment directory to work around that. Plans created by an older CLI
workflow still require their original CLI version.

## Plan, prepare and fund

```bash
cd /private/instance
scrollsdk setup plan
scrollsdk setup aws
scrollsdk setup genesis
scrollsdk setup bridge-funding
```

The defaults are `deployment-spec.yaml`, optional `deployment.env`, preparation
output `deployment/` and SDK checkout `../scroll-sdk`, relative to this working
directory. If the SDK is elsewhere, pass `--sdk-dir /path/to/scroll-sdk` to plan.
Custom paths remain optional overrides; the stage commands use the saved
environment-file reference. See the [operator guide](bridge-operator-deployment.md)
for the table and the remaining stages.

Plan validates and records the chosen inputs without provisioning resources or
sending transactions. `setup aws` and `setup genesis` prepare identities and
genesis. `setup bridge-funding` then waits for funding and writes the input file:

```text
/private/instance/deployment/.scrollsdk/inputs/bridge-funding.json
```

New plans use managed helper funding (`preparation.bridge.production.funding:
helper`); the choice is frozen into the plan. `setup bridge-funding` displays a
helper address and amount. Using your external wallet, send that amount as an
ordinary payment; you do not construct an OP_RETURN. The amount covers the
sequencer output, ten fee-wallet outputs, Bridge funding and both transaction
fees. Record only the helper outpoint in the file, then rerun the same command:

```json
{
  "helper": {
    "txid": "REPLACE_WITH_HELPER_FUNDING_TXID",
    "vout": "REPLACE_WITH_OUTPUT_INDEX"
  }
}
```

After its confirmation checks, Core broadcasts the setup transaction with the
sequencer at output **0** and the fee-wallet outputs. The CLI derives the final
Bridge address, invokes Core to fund it with the marked Bridge output and
verifies that output. The command waits for the confirmations of these
broadcasts, so rerun it until it completes; completed steps are skipped. Helper funding pays the sequencer output to the sequencing
key's P2PKH, so the CLI records `defaults.migrateSequencerTwoOfTwo = true`: the
opening WF moves it to the sequencing 2-of-2. Keep `.data/bridge-helper-seed`
private and backed up. These broadcasts are not safe to repeat; an interrupted
one becomes `recovery-required`. Inspect the private logs and the chain before
reconciling, and do not delete workflow state.

With `preparation.bridge.production.funding: external`, `setup bridge-funding`
instead waits for confirmed sequencer and fee-wallet outpoints. It displays both
required addresses, amounts and a JSON template. Using your external wallet,
make the payments and record only the actual outpoints in the same file.

The displayed sequencer address is the sequencing 2-of-2,
`P2SH(OP_2 <TEE key> <sequencing key> OP_2 OP_CHECKMULTISIG)` (Core #1768), not
the sequencing key's own address: neither key can spend the genesis sequencer
output alone. The CLI rejects a payment to the sequencing key's P2PKH. The
sequencing key must not also be the TEE key or an attestation, recovery or
fee-wallet key.

No funding file is needed while writing the spec or running plan. Populate the
`sequencer` and `feeWallet` objects with `txid` and `vout`, then rerun
`setup bridge-funding`. For new deployments make the sequencer payment output
**0**; construct it first, put fee-wallet/change outputs after it, and decode the
funded transaction before broadcasting. A wallet may reorder outputs or insert
change, so verify the final signed transaction too. The CLI accepts another
output index, but some WP builds expect output zero, so that does not establish
compatibility. Do not change an existing outpoint index to pretend it is zero.
The CLI checks network, unspent status, transaction bytes, scripts, amounts and
confirmations before using the sequencer outpoint to generate the final Bridge
address.

Keep the existing wallet entries when adding the Bridge entry. The next wait
requests Bridge funding. This transaction must contain the required zero-value
OP_RETURN funding marker; an ordinary payment is insufficient. Use the full
marker script printed by `setup bridge-funding`. Add the confirmed `bridge`
outpoint to the same JSON file and rerun it. Do not edit generated TOML to
supply funding facts.

Completed steps and identities are preserved across these normal resumptions.
Real proof material and partner handoffs add further stages and waits; see the
[operator guide](bridge-operator-deployment.md) for the sequence through
`setup render`, `setup signer-session` and `setup upload-secrets`.

When every selected stage has completed, preparation reports `prepared`: service
configuration, genesis, Bridge artifacts, Secrets and the signer deployment kit
are prepared. It does not mean Helm releases have been installed or that a
running chain has passed acceptance. `setup signer-kit-publish` waits for the
deployment kit's publication to be recorded; `setup render` and
`setup upload-secrets` can proceed while it is pending.

## Install the frontend and monitoring releases

Preparation writes files; it does not run Helm. From the generated deployment
directory, install these two releases explicitly after reviewing their values
and uploading the referenced Secrets:

The SDK monitor template enables public status-page automation by default in
`values/scroll-monitor-production.yaml`; it is not a second switch in the spec.
Before installing monitoring, complete the
[status-page setup](../docs/status-page-automation.md): choose the public environment
and effective source files, configure component health deadlines and heartbeat,
restore or reconcile the existing Instatus page/component bindings, and install
the generated private webhook Secrets. Fill `INSTATUS_API_KEY` in the private
`deployment.env`; `monitoring status-page --plan/--apply` loads it automatically from
the saved preparation environment file, without an extra shell export.
Preparation does not perform the separate Instatus
`monitoring status-page --apply` operation.
Keep private bindings across rebuilds so existing incidents can be evaluated and
recovered when fresh health evidence is available. Only set `statusPage.enabled`
to false when deliberately opting out; otherwise a rebuild can leave old public
incidents open with no service to update them.

```bash
make install-scroll-monitor KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
make install-frontends KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
```

`install-scroll-monitor` uses `values/scroll-monitor-production.yaml` and adds
`values/scroll-monitor-dstack.yaml` when present. Install monitoring early so
Prometheus Operator CRDs and service monitoring are available for the remaining
services. Ensure the Grafana admin Secret referenced by `grafana.admin` exists;
the matching CLI prepares its private credentials during the `secrets` step,
preserves them on resume, and generates `secrets/grafana-admin.env` for the
default reference. Use the same external-store upload as Dogecoin:

```bash
scrollsdk setup push-secrets -N --provider aws \
  --aws-region "$AWS_REGION" \
  --secret-file secrets/grafana-admin.env \
  --values-file values/scroll-monitor-production.yaml
```

A full `push-secrets` invocation already includes this file; the scoped command is
for updating monitoring alone. The remote AWS secret is
`<prefix>/grafana-admin-env`; the shared External Secrets integration creates
`grafana-admin` with `admin-user` and `admin-password` in the release namespace.
Vault uses the same ENV input and `--provider vault`. Configure External Secrets
Operator and its store authentication as for Dogecoin before installation.
Wait for the ExternalSecret to report Ready after installing scroll-monitor:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=Ready externalsecret/grafana-admin --timeout=120s
```

Use the corresponding names if the template selects a custom admin Secret.
Do not apply a standalone Grafana admin Secret YAML. Credentials stay in private
local state and the external store; values contain references only. The generated
password is an initial admin credential, not a password-rotation mechanism for an
existing Grafana database. An existing direct Secret can be adopted only after
uploading its identical credentials and reviewing ExternalSecret ownership;
do not delete or regenerate the live password to migrate it.
This requires scroll-monitor chart **0.1.44-dogeos** (or the matching local chart).
The OCI chart must be published before the new Makefile version can be installed.

`install-frontends` consumes both `values/frontends-production.yaml` and
`values/frontends-config.yaml`. Install it after contract addresses and public
RPC endpoints are finalized. Verify the portal domain and TLS certificate;
frontend availability alone does not establish Bridge transaction acceptance.
The CLI generates the dynamic deposit endpoint and protocol identity from local
Bridge artifacts. Do not enter a static Bridge address in frontend values. See
[frontend configuration](frontend-configuration.md) for identity sources, readiness
requirements, cache handling and rotation behavior.
Blockscout/explorer links require a separately configured Blockscout deployment.
After preparing the database and values, install Blockscout and its contract
verifier explicitly with `make install-blockscout`.

Grafana and Dogecoin ingress are disabled in the SDK example values. They remain
accessible inside the cluster, with local operator access through
`kubectl port-forward`. Their generated hostnames do not enable ingress.
An operator can explicitly enable the corresponding ingress in the values;
subsequent configuration generation preserves that choice.

Use the individual targets above, then check each release's Pods and public
endpoint. `install-scroll-core` also includes monitoring as its first step. See
[monitoring configuration](scroll-monitor-configuration.md) for collection and
alerting details.

## Slack notification configuration

Declare notification intent in the spec and keep the webhook in the private env
file. There is one fixed environment variable; do not copy the webhook into YAML:

```yaml
monitoring:
  slack:
    enabled: true
```

```dotenv
SLACK_WEBHOOK_URL=REPLACE_WITH_SLACK_WEBHOOK_URL
```

`setup render` generates `secrets/scroll-monitor-slack.yaml` with private file permissions.
Generated monitor values reference this Secret and provision the `slack-alerts`
Grafana contact point. Missing or placeholder webhook inputs fail secret
preparation without printing their values. Reruns preserve the Grafana admin
identity. `monitoring.slack.enabled: false` removes only the spec-owned Slack
integration; unrelated contact points remain intact. The existing values template selects the alerting backend: Grafana uses a
Secret-backed contact point; Prometheus/Alertmanager uses its existing Slack
Secret reference and mounted webhook file. Policies, resource limits, storage,
channels and thresholds remain template-owned.

When a Kubernetes context is set (`infrastructure.kubeContext` or
`preparation.secretUpload.kubeContext`), `setup upload-secrets` also uploads
Slack to Kubernetes; with Slack enabled and no context, that step waits. Grafana
is uploaded to the external store by the same stage's `push-secrets` step. To
apply the Slack Secret separately, use the dedicated command before installing or
upgrading scroll-monitor:

```bash
scrollsdk setup monitoring-secrets \
  --apply --kube-context "$KUBE_CONTEXT" --namespace "$NAMESPACE"
make install-scroll-monitor KUBE_CONTEXT="$KUBE_CONTEXT" NAMESPACE="$NAMESPACE"
```

Run from the generated deployment directory. The environment file comes from the
saved plan, or `./deployment.env` when no environment file was recorded; override
with `--env-file` only when needed. The command also prepares Grafana
ENV credentials; upload those with `push-secrets` as described above. Its `--apply`
flag applies only the Slack Secret, never Grafana admin credentials. Enabling this integration enables
alert delivery after the monitor upgrade; no test message is sent by secret
preparation. A webhook change also requires a Grafana restart because the
provisioned URL is read from an environment variable at startup. Use
`kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout restart deployment/grafana`
after updating that Secret on an existing installation.

## Other deployment choices

The starter uses Vast.ai workers and leaves dstack cloud SDK credentials disabled.
Running the controller on EKS does not require enabling AWS worker credentials.
For AWS workers authenticated through IRSA, chart 0.1.3 supports an explicit
`dstackController.defaultCredentialsEnabled: true` with the controller's
`serviceAccount.annotations.eks.amazonaws.com/role-arn`. The matching CLI emits
`AWS_EC2_METADATA_DISABLED=true` for this combination and preserves disabled
Kubernetes API token automount. Supply the native AWS backend (`creds.type:
default`) in the controller projects Secret and the appropriate IAM permissions;
this switch does not provision either. It also enables automatic backend
credential discovery. See the [controller guide](../charts/dstack-controller/README.md).

The example selects existing KMS keys for eth-da-submitter, fee-oracle and both
sequencers, `proofAws.action: reuse` and `archive.action: configure`; none of
these changes AWS resources. `setup upload-secrets` writes runtime Secrets to AWS
Secrets Manager under the derived prefix even without `secretUpload`; optional
`databases` and `secretUpload` operations authorize further changes during the
stages that run them. See the matching CLI's `docs/spec-preparation.md` for their input contracts
and required destinations. Use the standard AWS credential provider chain for
selected KMS operations; do not put cloud credentials in the spec.

## Real proof generation and completion limits

The operator selects `preparation.proofRelease.version`, for example
`v0.3.0-beta.11`. Plan reads the official `DogeOS69/dogeos-core` release
`proof-release-<version>`, downloads `dogeos-proof-release-v1.json` and its
published `.sha256`, verifies the checksum and schema, and caches the verified
manifest by digest. The immutable plan records the manifest path, checksum and
compiler/Worker image digests; the stages use these pins without selecting a newer
release. The checksum verifies the artifact against the publisher's release; it
is not an independent publisher signature. No operator-generated hash is needed.

**Release dependency:** `proof-release-v0.3.0-beta.11` and its manifest/checksum
were published on 2026-12-18. Plan still verifies the published checksum and
freezes the matching image digests; a service tag alone does not select proof
materials. See the [beta.11 image selection](core-beta11-images.md) for the
release pins.

For an offline/private release handoff only, replace `version` with
`manifest: /private/approved/dogeos-proof-release-v1.json` and `sha256` from the
release owner's accompanying checksum. Supply both; do not combine them with
`version`. This is an advanced override, not the normal first step.

After `setup protocol-context` generates this deployment's
`.data/protocol_context.json`, `setup proof-materials` and `setup proof-publish`:

1. Runs the pinned `proof-preparation-producer` through `proof-image-tools
   --action prepare-real`. This generates the deployment-bound
   `bridge/worker-identity-bundle.json`, Bridge program and preparation receipt
   under `.data/proof-release-preparation/`.
2. Exports Chunk/Batch materializers from the matching coordinator image and
   checks the CUDA Worker image against the baked identities without a GPU.
3. Imports the validated real material into `.data/proof-materials/`, builds the
   full real topology and prepares the service configuration.
4. Publishes the verified program bundle using the selected release and generated
   proof-store receipt. `setup signer-kit` then writes the signer deployment kit.

The legacy coordinator chunk/batch/bundle collection timers are removed: they
belong to retired Scroll services, not beta.6 Proof Coordinator. Native proof
materialization policy remains owned by the pinned core compiler/templates.

`setup signer-kit-publish` then pauses for publication. Publish the kit directory (`deployment-kit-k-<12 hex>/`, or an archive of it)
unchanged at an immutable https URL and put the URL and manifest SHA-256 on the
deployment's Governance record. Save
`{"url": "<https URL>", "manifest_sha256": "<sha>"}` as
`.scrollsdk/inputs/deployment-kit/published.json` and rerun `setup signer-kit-publish`;
it records the publication. Then run `setup render` for the final configuration. Signers import the kit with
that SHA-256 ([signer kit README](../partner-kit/attestation-signer/README.md)).
There are no signer receipts. After rollout, `scrollsdk setup deployment-preflight
--proof-live --kube-context <context> --namespace <namespace>` must pass: every
registered attestation signer must show a fresh authenticated TSO poll. Completed
AWS/proving/publication steps are not replayed on resume. Do not edit generated
TOML or the saved plan.

A fresh TSO poll does not establish that a partner signer can sign real traffic. External CUDA Worker startup, actual proving
and deployment acceptance remain separate operations. No proof mode is silently
downgraded to mock or observe.

## Validation

Validation uses disposable inputs in a private temporary directory. Checks cover
placeholder rejection, one-domain endpoint derivation, omitted coordinator fields,
release-derived image pins, real/enforce selection, planned resource effects,
finalized-anchor persistence and Vast.ai environment-key handling.

The previously recorded rc.4/beta.6 container rehearsal used a
`disabled / mock / observe`, local-identity variant. It does not establish real
proof generation, live KMS, program publication or partner enforcing-policy
acceptance for this revised example. See the
[validation record](../docs/spec-configuration-validation.md) for exact scope.

## GPU capacity

`capacityManager` declares Core-managed proving capacity on the dstack controller.
The examples select Vast.ai RTX 3090 Workers (zero minimum, one maximum, $0.80 per
instance-hour and per-hour fleet ceilings). Preparation validates and records this
intent without renting a GPU; `make install-capacity-manager` prepares the empty
fleet before installing the manager. See [Capacity Manager](capacity-manager.md)
and [capacity-manager-spec.example.yaml](capacity-manager-spec.example.yaml) for
the AWS and GCP alternatives and the activation order. The retired `proofWorkers`
intent and `setup proof-workers` commands are no longer accepted by the CLI.
The worker image and proof arguments come from the checked compiler contract.
