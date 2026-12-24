#!/bin/bash
# Generate once on the controller. Only server.pem belongs in a client.
set -euo pipefail
umask 077
dest="${1:?Specify private identity directory}"
mkdir -p "$dest"
if [[ ! -e "$dest/server.key" && ! -e "$dest/server.pem" ]]; then
  stage=$(mktemp -d "$dest/.new.XXXXXXXX")
  cat > "$stage/tls.cnf" <<'EOF'
[req]
distinguished_name=subject
x509_extensions=extensions
prompt=no
[subject]
CN=roleplay-desk.local
[extensions]
subjectAltName=DNS:roleplay-desk.local,DNS:localhost
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
basicConstraints=critical,CA:false
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid:always
EOF
  openssl req -config "$stage/tls.cnf" -newkey rsa:3072 -nodes -x509 -sha256 -days 730 \
    -keyout "$stage/server.key" -out "$stage/server.pem" 2>"$stage/generation.log"
  mv "$stage/server.key" "$stage/server.pem" "$dest/"
  unlink "$stage/tls.cnf"
  unlink "$stage/generation.log"
  rmdir "$stage"
fi
test -s "$dest/server.key"
openssl x509 -checkend 604800 -in "$dest/server.pem" -noout
