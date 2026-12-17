#!/usr/bin/env bash
# Standalone local-key onboarding. No scrollsdk, Node.js or OpenSSL on the host.
set -euo pipefail
usage() {
  echo 'Usage: init-keys.sh --name <signer-name> --network <mainnet|testnet|regtest> --out <private-directory>'
  echo '  [--signer-image IMAGE@sha256:DIGEST --release-version VERSION --git-commit FULL_SHA --signing-policy-version NUMBER]'
  echo 'Provide the signer image and all three binary pins together, or retain those of the kit'"'"'s .env.example.'
  echo '       init-keys.sh --stage-transport --network <network> --out <private-directory> --signer-image IMAGE@sha256:DIGEST'
  echo 'Generate a new transport key for an existing identity in <private-directory>/transport-next.'
}
signer_name='' signer_network='' output_dir='' signer_image='' stage=false
pins=() kms=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --stage-transport) stage=true; shift; continue ;;
  esac
  [ "$#" -ge 2 ] || { usage >&2; exit 1; }
  case "$1" in
    --release-version|--git-commit|--signing-policy-version) pins+=("$1" "$2") ;;
    --kms-info|--kms-region) kms+=("$1" "$2") ;;
    --name) signer_name=$2 ;;
    --network) signer_network=$2 ;;
    --out) output_dir=$2 ;;
    --signer-image) signer_image=$2 ;;
    *) usage >&2; exit 1 ;;
  esac
  shift 2
done
case "$signer_network" in mainnet|testnet|regtest) ;; *) usage >&2; exit 1 ;; esac
[ -n "$output_dir" ] || { usage >&2; exit 1; }
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=node-image.sh
. "$script_dir/node-image.sh"
if [ "$stage" = false ]; then
  [[ "$signer_name" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] && [ "${#signer_name}" -le 63 ] \
    || { echo 'A stable DNS-label signer name is required.' >&2; exit 1; }
  if [ -z "$signer_image" ] && [ "${#pins[@]}" = 0 ]; then
    default_pin() { sed -n "s/^$1=//p" "$script_dir/../.env.example"; }
    signer_image=$(default_pin SIGNER_IMAGE)
    pins=(--release-version "$(default_pin SIGNER_RELEASE_VERSION)" --git-commit "$(default_pin SIGNER_GIT_COMMIT)"
      --signing-policy-version "$(default_pin SIGNER_POLICY_VERSION)")
  fi
  [ "${#pins[@]}" = 6 ] || { usage >&2; exit 1; }
fi
[[ "$signer_image" =~ ^[^[:space:]]+@sha256:[0-9a-f]{64}$ ]] \
  || { echo 'The signer image must be an approved immutable digest.' >&2; exit 1; }
command -v docker >/dev/null || { echo 'Docker is required.' >&2; exit 1; }
umask 077
mkdir -p -- "$output_dir"
output_dir=$(cd -- "$output_dir" && pwd -P)
bash "$script_dir/protect-output.sh" "$output_dir"
case "$output_dir$script_dir" in *,*) echo 'Docker bind-mount paths must not contain commas.' >&2; exit 1 ;; esac

# A new transport key is generated and described inside the lock directory. Until
# the key script moves it out, nothing has been published, so a failure discards it.
work="$output_dir/.key-init.lock"
mkdir "$work" 2>/dev/null || { echo 'Key initialization is locked. Confirm no initializer is running before removing .key-init.lock.' >&2; exit 1; }
trap 'rm -rf -- "$work"' EXIT
if [ "$stage" = true ]; then
  [ ! -e "$output_dir/transport-next" ] && [ ! -L "$output_dir/transport-next" ] || { echo 'transport-next already exists.' >&2; exit 1; }
  args=(--stage /output/.key-init.lock)
else
  args=(--name "$signer_name" "${pins[@]}")
  [ "${#kms[@]}" = 0 ] || args+=("${kms[@]}")
fi
key_file="$output_dir/transport.key"
if [ "$stage" = true ] || { [ ! -e "$key_file" ] && [ ! -L "$key_file" ]; }; then
  key_file="$work/transport.key"
  [ "$stage" = true ] || args+=(--new-transport-key /output/.key-init.lock/transport.key)
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" --mount "type=bind,src=$work,dst=/output" \
    --entrypoint /usr/local/bin/attestation_signer "$signer_image" generate-transport-key /output/transport.key \
    || { echo 'The signer image could not generate a transport key.' >&2; exit 1; }
fi
identity=$(bash "$script_dir/transport-identity.sh" "$signer_image" "$key_file" "$signer_network") \
  || { echo 'The signer image could not read the transport key.' >&2; exit 1; }
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$script_dir,dst=/keygen,readonly" \
  --mount "type=bind,src=$output_dir,dst=/output" \
  --entrypoint node "$node_image" /keygen/init-keys.mjs \
  --network "$signer_network" --out /output --transport-identity "$identity" "${args[@]}"
if [ "$stage" = true ]; then mv -- "$work" "$output_dir/transport-next"; fi
