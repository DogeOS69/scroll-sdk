#!/usr/bin/env bash
# Print the signer's --print-identity line for a transport key file, offline.
# Only its network and transport* fields are meaningful: the signer needs some
# signing backend to print an identity, so it gets a disposable key here and the
# real WIF or KMS access is never used.
set -euo pipefail
[ "$#" = 3 ] || { echo 'Usage: transport-identity.sh SIGNER_IMAGE TRANSPORT_KEY_FILE NETWORK' >&2; exit 1; }
signer_image=$1 network=$3
key_file="$(cd -- "$(dirname -- "$2")" && pwd -P)/$(basename -- "$2")"
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=node-image.sh
. "$script_dir/node-image.sh"
[ -f "$key_file" ] && [ ! -L "$key_file" ] || { echo 'The transport key must be a regular file.' >&2; exit 1; }
if grep -qxE '[0-9A-Fa-f]{64}' "$key_file"; then
  echo 'transport.key is the single-hex format of beta.10 and earlier, which this signer release refuses. Keep the file; see "Moving to the hybrid transport key" in README.md.' >&2
  exit 1
fi
wif=$(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --mount "type=bind,src=$script_dir,dst=/keygen,readonly" \
  --entrypoint node "$node_image" /keygen/init-keys.mjs --disposable-wif --network "$network")
ATTESTATION_SIGNER_WIF=$wif docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user "$(id -u):$(id -g)" \
  --env ATTESTATION_SIGNER_WIF --env ATTESTATION_SIGNER_BACKEND=local --env "ATTESTATION_SIGNER_NETWORK=$network" \
  --env ATTESTATION_SIGNER_TSO_TRANSPORT_KEY_FILE=/etc/dogeos-partner/transport.key \
  --mount "type=bind,src=$key_file,dst=/etc/dogeos-partner/transport.key,readonly" \
  --entrypoint /usr/local/bin/attestation_signer "$signer_image" --print-identity
