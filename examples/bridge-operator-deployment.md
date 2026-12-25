# Bridge operator deployment sequence

This is the spec-based AWS deployment workflow. It separates preparation,
external handoffs, installation, and acceptance. `setup plan` and the staged
preparation commands do not install Helm releases or rent GPUs. A `waiting` result or healthy Pods is not acceptance.
Use the matching SDK and CLI revisions; the monitor external-store path requires
scroll-monitor 0.1.44-dogeos to be published, or a build of the matching local chart.

## 1. Fill the operator inputs

Create a private working directory outside both source repositories, then copy
either `examples/deployment-spec.testnet.example.yaml` or
`examples/deployment-spec.mainnet.example.yaml`, plus `examples/deployment.env.example`,
there as `deployment-spec.yaml` and `deployment.env`. Keep permissions private.

| Location | What the bridge operator supplies |
| --- | --- |
| spec: infrastructure | Existing ALB/listener/target-group references, matching EKS kubeContext and pinned SDK chart revision (see deployment-spec.md); instance name, AWS account/region, existing EKS cluster, namespace, two distinct blob/proof bucket names, create/reuse choices |
| spec: network and endpoints | Dogecoin network, reachable external RPC and matching internal Kubernetes route, L2 chain ID, base domain/DNS, reviewed compatible Reth images; review the selected spec’s public Ethereum RPC defaults for actual blob-broadcast support |
| spec: identities and custody | existing KMS keys and workload roles, CubeSigner role/key reference, three paired attestation/transport public identities from Governance, three recovery slot hashes from the holders' hash cards (never their public keys) |
| spec: bridge and contracts | Future block-height timelock, thresholds, fees, unique deployment salt, dedicated L2 bridge-fee recipient (`L2_BRIDGE_FEE_RECIPIENT_ADDRESS` in `deployment.env`), and independent Dogecoin fee-vault recipient address |
| deployment.env | Owner public address, external/internal Dogecoin RPC credentials, authenticated Ethereum provider URLs when using env references, local fee-wallet WIF, Vast.ai API key; database password only when referenced, optional Slack webhook |
| Existing tools/accounts | AWS profile, kube context, Docker, CLI/SDK, authenticated CubeSigner CLI, GitHub release access; EKS, ingress/DNS/certificate and External Secrets Operator infrastructure |

Do not hand-fill KMS-derived addresses/public keys, fee-wallet public key,
compiler identity, proof manifest checksum, genesis, or generated resource ARN
records. Preparation derives them. Grafana needs no initial password input: it generates
one and puts it through the same external-secret-store flow as Dogecoin.
See [the spec reference](deployment-spec.md) for field semantics and key custody.

Run `setup plan` and the stage commands from your private working directory. Keep the SDK checkout
as its sibling `../scroll-sdk`, or override `--sdk-dir` once when planning. Set `AWS_PROFILE`,
`AWS_REGION`, `KUBE_CONTEXT` and `NAMESPACE` to the reviewed spec values. Do not source deployment.env: the CLI parses it as literal data.
All releases, including dstack and capacity-manager, use `infrastructure.namespace`
(default `default`). The generated Makefile uses this as `NAMESPACE`.

## 2. Plan once; run each stage and resume at external waits

`setup plan` saves the plan. Each stage command then runs only its own stage,
checks that the earlier stages completed, and stops at an external wait. It
never runs another stage for you. Each command prints the next one
(`Continue with: ...`); stages with no steps selected by the plan are skipped.
`setup apply` and its `--until` flag are retired.

To generate and review genesis before completing the rest of the deployment,
run only the first stages and stop:

```bash
scrollsdk setup plan
scrollsdk setup aws
scrollsdk setup genesis
```

`setup aws` reads the existing KMS keys, workload roles, buckets and other
resources selected in the spec, prepares the local identities and pins them;
the CLI creates no AWS resource. `setup genesis` writes
`deployment/.data/genesis.json` and `deployment/values/genesis.yaml`, then stops;
it does not continue into Bridge funding or service installation.
See [Generate genesis first and stop](deployment-spec.md#generate-genesis-first-and-stop).

The complete preparation sequence is:

```bash
scrollsdk setup plan
scrollsdk setup aws
scrollsdk setup genesis
scrollsdk setup bridge-funding
scrollsdk setup protocol-context
scrollsdk setup proof-materials
scrollsdk setup policy-prepare
scrollsdk setup proof-publish
scrollsdk setup signer-kit
scrollsdk setup signer-kit-publish
scrollsdk setup render
```

The session and Secret upload stages follow in section 3. The CLI's
[staged preparation reference](https://github.com/DogeOS69/scroll-sdk-cli/blob/v0.3.0/docs/spec-preparation.md#commands)
describes each stage and its boundary.

The conventional paths are relative to the current working directory:

| Input/output | Default | Optional override |
| --- | --- | --- |
| Spec | `deployment-spec.yaml` | `plan --spec <file>` |
| Private environment | `deployment.env`, when present | `plan --env-file <file>` |
| SDK checkout | `../scroll-sdk` | `plan --sdk-dir <directory>` |
| Preparation output | `deployment/` | `plan --output <directory>` |
| Saved plan | `deployment/` | Any stage: `--dir <directory>` (also `--deployment-dir`) |

Stage commands reuse the environment file recorded by plan. If the default file
is absent, export the required variables in the process environment. An
explicitly selected missing environment file is an error. Paths do not need to
be repeated on resume, except a custom plan output, which needs the matching
`--dir` on each stage.

Review the plan's listed steps before running the stages. Production mode does
not sign or broadcast the operator's own funding payment.

1. New plans use managed helper funding by default
   (`preparation.bridge.production.funding: helper`). At the first
   `setup bridge-funding` wait, send the displayed amount to the displayed helper
   address as an ordinary payment; you do not construct an OP_RETURN. The amount
   covers the sequencer output, ten fee-wallet outputs, Bridge funding and both
   transaction fees; your own payment's fee is extra. Record only the helper
   outpoint in the generated `.scrollsdk/inputs/bridge-funding.json` as
   `{"helper": {"txid": "<txid>", "vout": <output index>}}` and wait for the
   required confirmations.
2. Run `setup bridge-funding` again. After its confirmation checks, Core
   broadcasts the setup transaction (the sequencer at **vout 0** and the
   fee-wallet outputs), the CLI derives the final Bridge address, and Core funds
   it with the marked Bridge output, which the CLI verifies. This output is the
   opening WF's custody. Keep `.data/bridge-helper-seed` private and backed up.
   It waits for the confirmations of those broadcasts, so rerun it until it
   completes; completed broadcast steps are skipped. These are broadcasts: an
   interrupted one becomes `recovery-required`; inspect the logs and the chain
   before reconciling, and do not delete workflow state.
3. Run `setup protocol-context`, `setup proof-materials`, `setup policy-prepare`
   and `setup proof-publish`. They generate the protocol context and the
   Bridge-bound real proof materials, prepare the CubeSigner policy handoff and
   publish the proof bundle. With `bridge.cubesigner.mode:
   production_verifier_key_policy` (both example specs), `setup proof-publish`
   waits until the governed CubeSigner policy receipts are imported. Import them
   as the CLI's
   [CubeSigner preparation](https://github.com/DogeOS69/scroll-sdk-cli/blob/v0.3.0/docs/cubesigner-preparation.md)
   guide describes, then rerun it.
4. For an enforcing deployment, `setup signer-kit` writes the signer deployment
   kit and `setup signer-kit-publish` then pauses: publish the kit directory (`deployment-kit-k-<12 hex>/`)
   unchanged at an immutable https URL and put the URL and manifest SHA-256 on
   the deployment's Governance record. Save
   `{"url": "<https URL>", "manifest_sha256": "<sha>"}` as
   `.scrollsdk/inputs/deployment-kit/published.json` and run
   `setup signer-kit-publish` again. With
   `preparation.deploymentKitPublication.mode: s3`, it publishes the kit itself
   instead of pausing. Signers import the kit with that SHA-256 and start.
5. `setup render` regenerates the final configuration and private Secrets. It
   creates no remote session and installs nothing.

With `preparation.bridge.production.funding: external`, the operator funds the
wallets and the Bridge instead. Fund the initial sequencer with exactly
0.42069 DOGE **at output vout 0**. The sequencer address is the sequencing 2-of-2
of the TEE key and the sequencing key (a P2SH address), not the sequencing key's
own address. Fund the fee wallet separately or later in that transaction, keep
change after the sequencer output, and inspect the final signed transaction
before broadcasting. Record the real `sequencer` and `feeWallet` outpoints in
the same JSON file and rerun `setup bridge-funding`. It then prints the final
Bridge address, amount and exact OP_RETURN marker. Send the full initial Bridge
balance in that one marked output, add the `bridge` outpoint to the file while
preserving the wallet entries, and rerun `setup bridge-funding`.

Each stage returns when it completes or waits; a wait exits with code 2. The
funding, policy-import and kit publication waits above are the normal ones, but
there can be others. Preserve the saved plan; changed intent needs a new reviewed plan, not
edits to generated TOML or frozen state.

## 3. Create the signer session, upload Secrets and prepare an installation directory

Create the deployment namespace before uploading, rather than waiting for the
later Helm installation. Then run the remaining stages from the private working
directory:

```bash
kubectl --context "$KUBE_CONTEXT" create namespace "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl --context "$KUBE_CONTEXT" apply -f -
scrollsdk setup signer-session   # when the plan selects it
scrollsdk setup upload-secrets
```

`setup signer-session` validates and reuses, or creates, the CubeSigner role
session; an authenticated CubeSigner owner authorizes it. It writes the session
under `secrets/`; it is not a spec value. `setup upload-secrets` uploads all
runtime Secrets: the CubeSigner runtime Secrets, and the others through
`push-secrets --exclude-cubesigner`. The destination is
`preparation.secretUpload` when the spec declares it. Otherwise, with
`infrastructure.provider: aws` (both example specs), it uses AWS Secrets Manager
in `infrastructure.aws.region` under the derived Secret prefix. The full upload
includes Dogecoin RPC, Ethereum execution/beacon and Fee Oracle sampling URLs,
monitor balance RPC, and Grafana ENV credentials. The chart's ExternalSecret
creates the corresponding Kubernetes Secret. Configure store authentication as
for Dogecoin. Dstack's generated controller credentials use its existing explicit
Kubernetes publication path, with the Kubernetes context from
`infrastructure.kubeContext` or `preparation.secretUpload.kubeContext`.
Completed upload steps are skipped on rerun. To prepare other services while the
signer session is pending, pass `--defer-cubesigner` to both stages, then rerun
both without the flag to finish the signer steps.

When a Kubernetes context is set, the same stage also applies the monitoring
Secret (`monitoring-secrets --apply`). With Slack enabled and no context, it waits.
To apply the Slack Secret separately, run `scrollsdk setup monitoring-secrets
--apply --kube-context "$KUBE_CONTEXT" --namespace "$NAMESPACE"` from the
deployment directory. It reads the environment file recorded in the plan and
applies the Slack Secret only; Grafana still uses the store.

When the deployment has a CubeSigner signer and every other stage has completed,
the upload stage prints `setup cubesigner-policy verify-activation` as the next
command. Do not run it
yet: it reads the cluster's `protocol-context-config` ConfigMap and the signer's
runtime Secrets, which do not exist on a new cluster at this point. `make
install-cubesigner-signer` (section 4) prepares the runtime Secrets, runs
`verify-activation` and installs the signer only if it passes. The check reads
provider and cluster state and writes only a local activation report.

After the upload stage completes, use a private runtime copy for installation.
This keeps contract-address updates and provider reconciliation from modifying
the preparation workflow's fingerprinted files. Create it only once; do not
overwrite an existing runtime directory on resume:

```bash
test ! -e runtime
cp -a deployment runtime
cd runtime
```

To replace an expired session on a running non-mainnet transport-mode signer,
use `scrollsdk cubesigner refresh-session -N --doge-config .data/doge-config.toml`
and `scrollsdk setup push-secrets --cubesigner-only -N --provider aws --aws-region
"$AWS_REGION"`, following the CLI's
[session recovery steps](https://github.com/DogeOS69/scroll-sdk-cli/blob/v0.3.0/docs/spec-preparation.md#commands).

## 4. Install base services, then contracts, then bridge services

Run these from the private runtime directory. Exporting the destination also
passes it to each Makefile target. Check rollout/health at each stage and stop
on failure; do not run this sequence unattended past failed checks.

```bash
export KUBE_CONTEXT NAMESPACE
make install-scroll-monitor
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" wait \
  --for=condition=Ready externalsecret/grafana-admin --timeout=120s
make install-scroll-common
make install-l1-interface
make install-l2-reth-sequencer
make install-l2-reth-bootnode
make install-l2-reth-rpc
```

A chart version introduced by an unmerged PR may not exist in the normal
release registry yet. Wait for that PR to merge and its publication workflow
to finish before using the normal installation command for that version.
An already-running rehearsal does not need a chart-source change for this reason.
For a rehearsal explicitly using an unpublished local chart, build dependencies
and replace only the monitor installation command above with the local chart:

```bash
helm repo add grafana https://grafana.github.io/helm-charts
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm dependency build ../../scroll-sdk/charts/scroll-monitor
make install-scroll-monitor SCROLL_MONITOR_CHART=../../scroll-sdk/charts/scroll-monitor
```

If the spec uses an already-running shadowfork, use that selected service; do not
install another Dogecoin node and silently switch networks. If deploying a new
Dogecoin node, install/bootstrap it first using its dedicated guide.
Install sequencers before bootnodes and RPC nodes: generated trusted peers point
to sequencer Services, and the current Reth image resolves those names at startup.
After readiness, check `net_peerCount` on each non-sequencer node and confirm it
has peers before deploying contracts. An open RPC port alone does not prove that
submitted transactions can reach a sequencer. If a node started before its peer
Services existed, preserve its PVC and transaction pool, then restart that node
after the Services are available and check peer connectivity again.
Verify all nodes agree on block zero and the selected chain ID. Required genesis
predeploys must exist. Empty blocks remain disabled.

```bash
make install-contracts
```

Wait for transaction receipts and verify deployed contracts, owner assignments,
and bindings. A timed-out or interrupted deployment is a reconciliation task:
do not blindly repeat `install-contracts` after ownership moves.
Retain the deployment logs/broadcast records. After successful deployment, update
the runtime values from the actual contract output:

```bash
scrollsdk setup prep-charts -N
```

Then install the bridge services in this order. Reth and `l1-interface` are already
running from the base step.

1. The DA submitter.
2. The TSO, then the CubeSigner signer. The withdrawal processor registers with
   the TSO at startup and exits if that fails, so the TSO must be listening
   first. `make install-tso` waits for the TSO `/health` probe, which is enough;
   do not wait for anything more, because the TSO's handshake back to the
   withdrawal processor retries. The CubeSigner signer and partner signers poll
   the TSO and need no inbound address.
3. The withdrawal processor, then the proof coordinator and the dstack worker
   controller. Install the withdrawal processor only after `make
   install-cubesigner-signer` has passed and the signer is ready. The
   withdrawal processor proposes its first WF transaction as soon as it has
   one; if the CubeSigner signer cannot sign it, the TSO fails that proposal
   after three dispatch attempts (about 15 minutes), and the withdrawal
   processor does not retry an AdvanceL2 with a proposal on record until
   another WF transaction moves its replay head. While the CubeSigner policy
   attachment is still pending, stop after `make install-tso`. `make
   install-withdrawal-processor` refuses to run while the signer it registers
   with the TSO is missing or not ready.
4. The fee oracle, once its oracle contract and writer permissions are
   confirmed. The eager materializer is optional and goes last, followed by the
   frontends.

```bash
make install-eth-da-submitter
make install-tso
make install-cubesigner-signer
make install-withdrawal-processor
make install-proof-coordinator
make install-dstack-controller
make install-fee-oracle
make install-eager-materializer
make install-frontends
```

The frontend generates `runtime-env.js` when its container starts. After changing
frontend configuration on an existing deployment, run `make install-frontends`
and restart the deployment so the browser receives the updated values:

```bash
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout restart deployment/frontends
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status deployment/frontends
```

Verify the page renders in a browser and that Connect Wallet opens; an HTTP 200
response alone does not establish frontend readiness.

The eager target requires an enabled generated eager contract; omit it when not
selected. Provision transaction funds to the generated DA submitter address on
Sepolia and the fee-oracle address on L2 using the operator's wallet. This is
separate from Dogecoin Bridge funding. Start the three partner signers against
the exported policy and live TSO. After contracts and bridge services are verified,
release the L1 genesis hold. Every new L1 Interface database needs this step: until
it runs, L2 does not credit Dogecoin deposits, although the withdrawal processor
still records them. If you keep L2 nodes from an earlier deployment, first complete
[Retained L2 nodes and the DA blob source](../docs/fresh-deployment-known-issues.md#retained-l2-nodes-and-the-da-blob-source).

```bash
make start-l1-sync
```

The response reports `"success":true`, and the metric
`l1_interface_genesis_mode_active` changes from `1` to `0`.

To install Blockscout, prepare its database and
`values/blockscout-production.yaml`, then run
`make install-blockscout`. This installs both Blockscout and its contract verifier.
Use the explicit targets above for this staged flow so readiness and funding can
be checked between services. Contract deployment, account funding, testnet
activity and `start-l1-sync` remain separate actions. Dogecoin is managed independently of this Makefile.

Grafana and Dogecoin have ingress disabled in the default values. Their services
remain available inside the cluster; generating a hostname does not enable
public access. Use `kubectl port-forward` for local operator access. If public
access is explicitly required, configure and enable `grafana.ingress` in
`values/scroll-monitor-production.yaml` or `ingress` in
`values/dogecoin-production.yaml`. Generation preserves those operator choices.

## 5. Start GPU capacity and collect partner evidence

GPU proof workers run through Capacity Manager. Declare `capacityManager` in the
spec; preparation generates its values and fleet definitions without renting a
GPU. After the proof coordinator and dstack controller are installed, review the
generated values and install the manager explicitly, as described in
[Capacity Manager](capacity-manager.md):

```bash
make install-capacity-manager
scrollsdk capacity-manager status --kube-context "$KUBE_CONTEXT"
```

There is no manual rental session or standalone worker bundle; the retired
`setup proof-worker`, `setup proof-worker-check` and `setup proof-workers`
commands are no longer part of the CLI. `setup proof-materials` already checks
the digest-pinned CUDA Worker image without a GPU. Do not destroy the
controller/cluster before confirming all rented resources are gone.

`capacity-manager`, `deployment-preflight` and `monitoring-secrets` default to
the current deployment directory (`.`); `--deployment-dir` is only an override.

Partner operators follow [the signer guide](../partner-kit/attestation-signer/README.md)
and import the published deployment kit. Use the signer kit from the same SDK
revision as the service images: both select Core `v0.3.0-beta.11` (see the
[image selection](core-beta11-images.md)), and an older kit cannot produce the
ML-DSA-65 transport key these services require. After rollout, run
`scrollsdk setup deployment-preflight --proof-live --kube-context <context> --namespace <namespace>`.
It requires the published kit and a fresh authenticated TSO poll from every
registered attestation signer; the deployment is not accepted until it passes.
See the CLI's [deployment preflight](https://github.com/DogeOS69/scroll-sdk-cli/blob/v0.3.0/docs/deployment-preflight.md).

## 6. Acceptance criteria

Check actual progress, not just Pod readiness: confirmed/finalized Ethereum DA
transactions, successful chunk/batch/bridge proofs, WP replay/AdvanceL1/AdvanceL2,
TSO signed transactions and Dogecoin confirmation, then a small deposit and
withdrawal with expected fees and final balances. Frontend/TLS, Grafana targets,
and selected notification delivery are separate checks.

The October rehearsal exposed two unresolved runtime blockers: ambiguous blob
broadcasts on the selected RPC, and a worker bridge-verifier genesis profile
mismatch for its existing vout-1 deployment. Fixes in SDK/CLI and vout-0 funding
validation do not by themselves prove these runtime issues are resolved. A fresh
end-to-end acceptance run remains required before declaring this path complete.

## Network and IAM launch checks

Follow [network and IAM preparation](network-and-iam.md) before chart preparation.
Production TSO/WP values enable isolation; fill ALB subnet CIDRs and validate
CNI enforcement. Configure ACM for enabled ALB ingresses with `setup tls`.
Grafana and Dogecoin remain internal; Blockscout installation is optional.
