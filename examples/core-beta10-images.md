# Core beta.10 image selection

New-deployment examples select Core `v0.3.0-beta.10`, source commit
`9f5a109c04d3c0239f6b7b28346819f7c92573a0`. Every Core image is pinned as
`v0.3.0-beta.10@sha256:<multi-platform index digest>`; the digests were read
from the registry on 2026-12-04.

## Runtime and helper images

| Image | Where it is selected |
| --- | --- |
| withdrawal-processor, l1-interface, tso-service, proof-coordinator, eager-materializer, eth-da-submitter, cubesigner-signer, fee-oracle, dogeos-bridge-history | `values/<service>-production.yaml` and, where the spec models them, `images.services` |
| capacity-manager | `image.digest` in `values/capacity-manager-production.yaml` and `capacity-manager-spec.example.yaml` |
| bridge-genesis-tools | `preparation.bridge.image` in the spec examples |
| attestation-signer | `partner-kit/attestation-signer/.env.example` of an SDK revision from before the hybrid transport key |

The current partner kit needs a later Core release, with the hybrid transport key
of Core #2018. For beta.10, use the partner kit of an earlier SDK revision, such
as commit `a812595`; its allowed binary identity is release version `0.3.0`, Git
commit `9f5a109c04d3c0239f6b7b28346819f7c92573a0`, signing policy version `1`.
Dogecoin mainnet signers use `dogeos69/attestation-signer-mainnet` (Core #1891):
the same commit and pins, built without `testnet-observe`, published with
version tags only. Pin it by digest; see the
[partner kit](../partner-kit/attestation-signer/README.md).

The proof release is `proof-release-v0.3.0-beta.10`, published on 2026-12-04;
its `dogeos-proof-release-v1.json` SHA-256 is
`87750b5940d28fb192edd8b509475ea1d76d4f680978995eb9cabc4108fb6c4c`. The bridge
and aggregation guest identities moved since beta.8: prepare new proof
materials and CubeSigner policy inputs instead of reusing beta.8 commitments.
Policy compiler selections and CubeSigner governance approvals remain separate
deployment inputs; this image update does not publish or attach a policy or
upgrade a live bridge.

## Reth and contracts

The l2-reth values and the testnet spec example select
`dogeos69/rollup-node:tsuki-v0.14.3@sha256:83fc65bf2457732522e18395b25dcf3b53e5d80b6963af3a6ded9b1f41c1a961`,
the TsukiV2 (codec v12) image Core beta.10 pins for its e2e harness. Core
qualifies it as a harness process/mock image only: real proving needs a
separately qualified rollup-node image. The mainnet spec example therefore
leaves the three Reth tags as `TODO_QUALIFIED_ROLLUP_NODE_TAG`, which
`setup plan` (and `setup generate-from-spec`) refuse until the operator selects
a qualified image; pin it by digest (`<tag>@sha256:<digest>`). The testnet
example keeps tsuki-v0.14.3 for mock/observe rehearsal and warns that real/enforce
proving needs a qualified image. Contracts move to
`dogeos-v0.3.0-rc.12`, whose genesis template sets `"tsukiV2Time": 0`.

## What changed for operators since beta.8

- **Genesis.** Core services require `tsukiV2Time` when `tsukiTime` is set and
  refuse the retired `tsukiFeeParamsTime`. Every batch of a fresh chain is
  codec v12.
- **Protocol seed.** `protocol_config.min_deposit_sats` must be at least
  1,000,000 sat (Core #1585); the example uses the CLI default 100,000,000.
  `key_rotation_min_grace_blocks` replaces `key_rotation_min_grace_wf_txs`, and a
  RotateKey carries a deposit cutoff height.
- **Withdrawal Processor.** `[transitions]` is required and the old `*_V2`
  switches are refused (Core #1828). `max_withdrawal_outputs_per_tx` is now only
  the AdvanceL1 deposit-scan reserve. Single custody and the sequencing 2-of-2
  need `[[opening_bridge_custody]]` and the 2-of-2 genesis seed.
- **Ethereum DA submitter.** `batch.cutover.state_root` became
  `batch.cutover.endpoint_block_hash` (the block hash, not its state root) and
  `batch.min_codec_version` is no longer read. Fee spikes are waited out by
  `publish.fee_spike_tiers` (Core #1736), so the example fee caps sit far above
  real spikes and only stop bad fee data.
- **Fee oracle.** Live mode requires both spike caps (Core #1735); the example
  uses Core's 3-hour median window, and scroll-monitor alerts when either cap
  clamps the published fee.
- **Attestation signers.** A quorum must be a strict majority of its sources
  (Core #1812), no two sources in one set may share an RPC host (Core #1793),
  and L2 sources default to `rollup_node = true` (Core #1732).

Chart defaults keep their own versions, except the fee-oracle chart default,
which this update moves to the beta.10 digest with its production profile. The
other images are selected by the example values and specs.
