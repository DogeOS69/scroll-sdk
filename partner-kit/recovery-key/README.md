# Offline recovery-key handoff for a testnet rehearsal

Each of the three recovery holders prepares one independent key and gives the
deployment operator only its hash card. No Dogecoin node or blockchain sync is
required. This is separate from running an attestation signer.

Since Core `v0.3.0-beta.11` (Core #2051) the Bridge script's recovery branch
holds only slot hashes: the `HASH160` of each holder's compressed public key.
A normal Bridge spend reveals no recovery key, and a holder's public key first
appears on chain in a recovery spend that uses it. Keep it that way: hand over
the hash card, never the public key.

Use a trusted Linux/macOS/WSL machine and an installed scroll-sdk-cli build
whose `scrollsdk helper recovery-key --help` mentions the hash card.
Installation requires obtaining the software and dependencies first; key
generation and inspection can then run without a network connection. This
helper uses software keys for rehearsal. It does not integrate a hardware
wallet/HSM or implement emergency spending.

## Create your key

Confirm the network with the deployment operator. For this testnet deployment:

```bash
scrollsdk helper recovery-key --network testnet --output "$HOME/.dogeos-recovery-key"
```

Choose a new directory outside version control whose parent already exists. The
command creates a private directory (0700) and two files (0600):

| File | What to do with it |
| --- | --- |
| `recovery-key.private.json` | Keep it private and back it up under your custody. It contains an unencrypted WIF private key. Never send it to the operator or another holder. |
| `recovery-slot-hash.json` | Your hash card. Send this file to the deployment operator through your agreed, authenticated handoff channel. |

The hash card follows Core's shared format:

```json
{"version": 1, "kind": "recovery-slot-hash", "network": "testnet", "hash160": "<40 hex>", "created": "2026-12-19T10:00:00Z"}
```

It carries no public key, signature or certificate. The terminal shows the
`hash160` value in five groups of eight hex characters; the `--json` output
carries the hash and file locations, never the public or private key.
Generating a key sends no transactions. A repeated create refuses an existing
directory instead of replacing your key.

## Verify your saved key or backup

Back up both files privately. Restore them to a private directory and inspect:

```bash
scrollsdk helper recovery-key --action inspect --network testnet --output "$HOME/.dogeos-recovery-key"
```

For a restored copy, point `--output` at that copy. Preserve directory mode 0700
and file mode 0600 when restoring. The command checks the private key, that the
hash card matches it, the declared network and file permissions without
changing the files or printing either key. Confirm the displayed hash matches
the one you handed over. It does not sign a recovery transaction.

A directory created by an earlier CLI holds `recovery-key.public.json` instead
of a hash card. Its public key was handed over, so it is not fit for a
hashed-recovery Bridge: `--action inspect` refuses it. Create a new key.

## Operator handoff

Collect one hash card from each independent holder. Confirm all three use the
intended network and carry distinct hashes. Copy their `hash160` values into
`bridge.recovery.slotHashes` in the agreed slot order, keeping
`bridge.recovery.threshold: 2` for this 2-of-3 policy. Have a second person
read each recorded hash back to its holder, in the five groups the holder's
terminal shows, before planning.

Do not ask one operator to generate all three keys for the holders: the slots
are only hashes, so nothing in the script shows that they belong to different
people. Before production use, agree on the custody mechanism and validate that
it can sign the actual DogeOS Bridge recovery script. Holders also need the
final public Bridge configuration (the full script, slot order, threshold and
timelock); a private-key backup alone is not a complete recovery procedure. The
recovery commitment is fixed for the Bridge's life: every RotateKey copies it,
so replacing a holder means a new genesis.
