#!/usr/bin/env bash
# Generates the private key and the certificate request (CSR) to upload to ARCA.
# Usage: ./tools/generate_csr.sh <CUIT> [alias]
set -euo pipefail

CUIT="${1:?Usage: $0 <CUIT> [alias]}"
ALIAS="${2:-factud2}"
DIR="certs"

mkdir -p "$DIR"
chmod 700 "$DIR"

if [ -f "$DIR/arca.key" ]; then
  echo "$DIR/arca.key already exists; not overwriting it." >&2
  exit 1
fi

openssl genrsa -out "$DIR/arca.key" 2048
chmod 600 "$DIR/arca.key"

openssl req -new -key "$DIR/arca.key" \
  -subj "/C=AR/O=$ALIAS/CN=$ALIAS/serialNumber=CUIT $CUIT" \
  -out "$DIR/arca.csr"

echo
echo "Created $DIR/arca.key (keep it secret) and $DIR/arca.csr."
echo "Upload arca.csr to ARCA, download the certificate and save it as $DIR/arca.crt."
