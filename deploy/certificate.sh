#!/bin/bash
# The CA and server private keys stay on Strix. Export only trust.pem.
set -euo pipefail
umask 077
dest="${1:?Specify private identity directory}"
mkdir -p "$dest"
if [[ ! -e "$dest/ca.key" && ! -e "$dest/trust.pem" ]]; then
  stage=$(mktemp -d "$dest/.new.XXXXXXXX")
  cat > "$stage/tls.cnf" <<'EOF'
[req]
distinguished_name=subject
prompt=no
[subject]
CN=Roleplay Desk LAN Authority
[root]
basicConstraints=critical,CA:true,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid:always
[leaf]
subjectAltName=DNS:roleplay-desk.local,DNS:localhost
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
basicConstraints=critical,CA:false
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid:always
EOF
  (
    cd "$stage"
    openssl req -config tls.cnf -extensions root -newkey rsa:3072 -nodes -x509 -sha256 -days 3650 \
      -keyout ca.key -out trust.pem 2>generation.log
    openssl req -config tls.cnf -newkey rsa:3072 -nodes -new -sha256 -subj "/CN=roleplay-desk.local" \
      -keyout server.key -out server.csr 2>>generation.log
    openssl x509 -req -in server.csr -CA trust.pem -CAkey ca.key -CAcreateserial \
      -extfile tls.cnf -extensions leaf -days 730 -sha256 -out server.pem
    openssl verify -CAfile trust.pem server.pem
    mv ca.key server.key server.pem trust.pem ../
    unlink tls.cnf
    unlink server.csr
    unlink trust.srl
    unlink generation.log
  )
  rmdir "$stage"
fi
test -s "$dest/server.key"
openssl verify -CAfile "$dest/trust.pem" "$dest/server.pem"
openssl x509 -checkend 604800 -in "$dest/server.pem" -noout
