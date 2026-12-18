# Core beta.11 image selection

New-deployment examples select Core `v0.3.0-beta.11`, source commit
`be8c1257c7bb105279638c4465fbb132d0fb442e`. Every Core image is pinned as
`v0.3.0-beta.11@sha256:<multi-platform index digest>`; the digests were read
from the registry on 2026-12-19, and each image's
`org.opencontainers.image.revision` label is that commit.

## Runtime and helper images

| Image | Where it is selected |
| --- | --- |
| withdrawal-processor, l1-interface, tso-service, proof-coordinator, eager-materializer, eth-da-submitter, cubesigner-signer, fee-oracle, dogeos-bridge-history | `values/<service>-production.yaml` and, where the spec models them, `images.services` |
| capacity-manager | `image.digest` in `values/capacity-manager-production.yaml` and `capacity-manager-spec.example.yaml` |
| bridge-genesis-tools | `preparation.bridge.image` in the spec examples |
| attestation-signer, attestation-signer-mainnet | `partner-kit/attestation-signer/.env.example` |

The [partner kit](../partner-kit/attestation-signer/README.md) is pinned to the
beta.11 signer images: `dogeos69/attestation-signer` for testnet and regtest
signers, and `dogeos69/attestation-signer-mainnet` (Core #1891, built without
`testnet-observe`, version tags only) for Dogecoin mainnet signers. Its allowed
binary identity is release version `0.3.0`, Git commit
`be8c1257c7bb105279638c4465fbb132d0fb442e`, signing policy version `1`. It
generates the hybrid transport key of Core #2018; a signer set up with the
beta.10 kit moves to it as the kit's README describes.

The proof release is `proof-release-v0.3.0-beta.11`, published on 2026-12-18;
its `dogeos-proof-release-v1.json` SHA-256 is
`89348a79f699d0508ed013ab37abd2a8e6689bb0e3a6c5792743392c632a4e74`, and its
revision is the commit above. Plan reads the proof images from it; deploy them
only by these digests:

| Image | Digest |
| --- | --- |
| proof-coordinator | `sha256:9842320d7b481281d7d6deff737103bdc516e6d6667112c05984ae42f86e553a` |
| dogeos-proof-topology | `sha256:65d311a164eebde3b68237d15dd497bab8e2df0ca521799a3d6b9ff95719f80c` |
| proof-bundle-publisher | `sha256:f7014a7c554c3aede87e2228c2a9d8840833c80ee8fadfa3b9e1d896275fc51f` |
| proof-preparation-producer | `sha256:638ddfd006605886dc3940f80ff85caa1e77b15ef7b30e6fc1d96402b17daa84` |
| prover-worker-cuda | `sha256:776cd8b84fccd4e38d5df1a7c297d0b10bb606d6646abd2254fe5ecf3eacc746` |

The aggregation and bridge guest identities moved
since beta.10 (Core #2108): prepare new proof materials and CubeSigner policy
inputs instead of reusing beta.10 commitments. Policy compiler selections and
CubeSigner governance approvals remain separate deployment inputs; this image
update does not publish or attach a policy or upgrade a live bridge.

## Reth and contracts

The l2-reth values and the testnet spec example select
`dogeos69/rollup-node:v0.3.0-beta.11@sha256:3093903e7ccf400e69083e7c3e162864b703cc00ba79d1dd790fab4f176563d1`,
the dogeos-rollup-node `v0.3.0-beta.11` release (source commit `fb7e2347c`)
that Core beta.11 is rolled out with. It replaces `tsuki-v0.14.3`, which Core
pins only as its e2e harness image. The release checks peer blocks for signer,
header shape and transaction root before they enter the seen-cache, on both
the scroll-wire and eth-wire paths (rollup-node #124). The mainnet spec example
leaves the three Reth tags as `TODO_QUALIFIED_ROLLUP_NODE_TAG`, which
`setup plan` (and `setup generate-from-spec`) refuse until the operator selects
a reviewed mainnet release; pin it by digest (`<tag>@sha256:<digest>`). Keep
all three roles on the same release. Contracts stay on `dogeos-v0.3.0-rc.12`,
whose genesis template sets `"tsukiV2Time": 0`.

## What changed for operators since beta.10

- **Hashed recovery (Core #2051).** The Bridge script's recovery branch commits
  only to slot hashes: the `HASH160` of each recovery holder's compressed public
  key, in slot order. Holders hand over a hash card, never their public key; a
  holder's key first appears on chain in a recovery spend. The spec field is
  `bridge.recovery.slotHashes`, and `GenerateBridgeInfo.toml` uses
  `[default.recovery].slot_hashes`; the old `publicKeys` / `pubkeys` fields are
  refused. No slot may be the hash of the TEE key, an attestation key or either
  key's negation. Mainnet genesis needs at least 3 slots and a threshold of at
  least 2. Every RotateKey copies the recovery commitment, so replacing a holder
  means a new genesis. Recovery keys created for an earlier Bridge were handed
  over as public keys: use new keys. See the
  [recovery-key guide](../partner-kit/recovery-key/README.md).
- **Signer transport (Core #2018).** Every public `/signer/*` request carries a
  secp256k1 and an ML-DSA-65 transport signature. Each attestation signer has a
  `transportMldsaPubkey`, and the withdrawal processor, TSO and signers upgrade
  in the same maintenance window.
- **Bridge history (Core #2055).** `config.opening_kind` is required:
  `fresh_genesis` for a fresh opening, `upgrade_genesis` with its snapshot
  bundle for a reopening that carries state.
- **Proof identities (Core #2108).** Dependency updates moved the aggregation
  and bridge guest identities and the CubeSigner verifier policy hash; chunk
  and batch are unchanged. For each network:
  - Set the new aggregation commitment
    (`DOGEOS_BATCH_AGGREGATION_PROGRAM_COMMITMENT_RAW`) in the attestation
    signer, withdrawal processor and proof coordinator configuration.
  - Run the beta.11 producer on the network's `protocol_context.json` and
    publish the bundle under a new key prefix. Never reuse an `identity.env`
    or proof materials from an earlier release.
  - Build the verifier policy from beta.11 with the network's pins and
    publish it as a new version for each TEE key; do not reuse beta.10's
    policy.
- **Attestation signer pins.** The signer's allowed Git commit is
  `be8c1257c7bb105279638c4465fbb132d0fb442e`; it refuses to start until its
  binary matches.
- **Databases.** Beta.11 services refuse the shared and replay databases written
  by earlier releases ("fresh database required"; "rebuild the replay sqlite
  database from canonical inputs"). Give every beta.11 service a new database
  and keep the old volumes; never point a beta.11 service at a database written
  by beta.10 or earlier.
- **Withdrawal Processor.** `[dogeos_indexer] scan_blocks_per_request` and
  `scan_concurrency` (Core #2099) read L2 blocks in JSON-RPC batches. Both
  default to 1, which keeps block-by-block reads; larger values need an endpoint
  that accepts batches, and `log_query_batch_size` should be at least their
  product.

Chart defaults keep their own versions, except the fee-oracle chart default,
which this update moves to the beta.11 digest with its production profile. The
other images are selected by the example values and specs.
