# shellcheck shell=bash disable=SC2034
# Multi-platform Docker Official Image, pinned so a mutable tag cannot change
# the key scripts' runtime. They use only Node's built-in crypto/fs.
node_image='node:22-bookworm-slim@sha256:c3de60bf2f9dd0ac6370e6117950ff62d6e339527e7472301c9c78a017978392'
