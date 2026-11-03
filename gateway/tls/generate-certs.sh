#!/bin/sh
# Issues and rotates the edge's TLS material into /tls/certs.
#
# Runs as the `tls-init` Compose service before nginx starts, on every `docker compose
# up`. It is idempotent: a leaf that is still comfortably valid and still covers the
# configured hosts is left alone, so a normal start does no work. It rotates when the
# leaf is inside the renewal window, when the host list changed, or when FORCE_ROTATE=1
# (`make tls-rotate`).
#
# The certificates are for local development only. No public certificate authority is
# involved and the key is world-readable so the unprivileged nginx user can read it
# through the bind mount.
set -eu

CERT_DIR="${CERT_DIR:-/tls/certs}"
HOSTS="${TLS_HOSTS:-localhost 127.0.0.1 ::1}"
DAYS="${TLS_DAYS:-90}"
RENEW_BEFORE_DAYS="${TLS_RENEW_BEFORE_DAYS:-14}"
FORCE_ROTATE="${FORCE_ROTATE:-0}"
# The CA outlives any single leaf; it is only reissued when it is genuinely running out,
# because replacing it invalidates every trust store the user imported it into.
CA_DAYS="${TLS_CA_DAYS:-3650}"
CA_RENEW_BEFORE_DAYS="${TLS_CA_RENEW_BEFORE_DAYS:-90}"

CA_KEY="$CERT_DIR/ca.key"
CA_CERT="$CERT_DIR/ca.crt"
LEAF_KEY="$CERT_DIR/server.key"
LEAF_CERT="$CERT_DIR/server.crt"

log() { printf '[tls-init] %s\n' "$*"; }

# OpenSSL exits non-zero from -checkend when the certificate expires inside the window.
due_within() {
    # $1 certificate, $2 seconds
    if openssl x509 -checkend "$2" -noout -in "$1" >/dev/null 2>&1; then
        return 1
    fi
    return 0
}

host_kind() {
    case "$1" in
        *:*) echo IP ;;        # IPv6 literal
        *[!0-9.]*) echo DNS ;; # anything with a non-numeric, non-dot character
        *) echo IP ;;
    esac
}

build_san() {
    san=""
    primary=""
    for host in $HOSTS; do
        kind=$(host_kind "$host")
        entry="$kind:$host"
        if [ -z "$san" ]; then
            san="$entry"
        else
            san="$san,$entry"
        fi
        if [ -z "$primary" ] && [ "$kind" = "DNS" ]; then
            primary="$host"
        fi
    done
    printf '%s' "$san"
}

SAN=$(build_san)
if [ -z "$SAN" ]; then
    log "TLS_HOSTS is empty; refusing to issue a certificate no client could verify"
    exit 1
fi
PRIMARY_NAME=$(printf '%s' "$SAN" | cut -d, -f1 | cut -d: -f2-)

mkdir -p "$CERT_DIR" || {
    log "cannot create $CERT_DIR"
    exit 1
}

rotate_ca=0
if [ ! -s "$CA_KEY" ] || [ ! -s "$CA_CERT" ]; then
    log "no development CA yet; creating one"
    rotate_ca=1
elif due_within "$CA_CERT" "$((CA_RENEW_BEFORE_DAYS * 86400))"; then
    log "development CA expires within ${CA_RENEW_BEFORE_DAYS}d; reissuing it and the leaf"
    rotate_ca=1
fi

if [ "$rotate_ca" -eq 1 ]; then
    openssl genrsa -out "$CA_KEY" 4096 >/dev/null 2>&1
    openssl req -x509 -new -key "$CA_KEY" -sha256 -days "$CA_DAYS" -out "$CA_CERT" \
        -subj "/O=Northstar/CN=Northstar Local Dev CA" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -addext "subjectKeyIdentifier=hash" >/dev/null 2>&1
    log "issued CA valid for ${CA_DAYS}d"
fi

rotate_leaf=0
reason=""
if [ "$FORCE_ROTATE" = "1" ]; then
    rotate_leaf=1
    reason="FORCE_ROTATE=1"
elif [ ! -s "$LEAF_CERT" ] || [ ! -s "$LEAF_KEY" ]; then
    rotate_leaf=1
    reason="no leaf certificate yet"
elif due_within "$LEAF_CERT" "$((RENEW_BEFORE_DAYS * 86400))"; then
    rotate_leaf=1
    reason="leaf expires within ${RENEW_BEFORE_DAYS}d"
else
    # A changed TLS_HOSTS is otherwise a silent no-op, and the new name fails to verify
    # with nothing in the logs to say why.
    current_san=$(openssl x509 -noout -ext subjectAltName -in "$LEAF_CERT" 2>/dev/null \
        | tr -d ' \n' | sed 's/^subjectAltName://')
    if [ "$current_san" != "$SAN" ]; then
        rotate_leaf=1
        reason="host list changed (have: $current_san, want: $SAN)"
    fi
fi

if [ "$rotate_leaf" -eq 1 ]; then
    log "issuing leaf: $reason"
    openssl genrsa -out "$LEAF_KEY" 2048 >/dev/null 2>&1
    openssl req -new -key "$LEAF_KEY" -sha256 -out "$CERT_DIR/server.csr" \
        -subj "/O=Northstar/CN=$PRIMARY_NAME" >/dev/null 2>&1
    cat > "$CERT_DIR/server.ext" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=$SAN
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
    openssl x509 -req -in "$CERT_DIR/server.csr" \
        -CA "$CA_CERT" -CAkey "$CA_KEY" -CAcreateserial \
        -out "$LEAF_CERT" -days "$DAYS" -sha256 \
        -extfile "$CERT_DIR/server.ext" >/dev/null 2>&1
    rm -f "$CERT_DIR/server.csr" "$CERT_DIR/server.ext"
    log "leaf valid for ${DAYS}d for $SAN"
else
    log "leaf still valid; nothing to do"
fi

# nginx runs as the unprivileged `nginx` user (uid 101) and these files arrive over a
# bind mount, so a 0600 root-owned key would simply be unreadable and nginx would exit
# with "cannot load certificate key". World-readable is the price of a non-root worker
# holding a development key; it is never a real-world certificate.
chmod 644 "$CA_CERT" "$LEAF_CERT" "$LEAF_KEY" 2>/dev/null || true
chmod 600 "$CA_KEY" 2>/dev/null || true

log "leaf: $(openssl x509 -noout -enddate -in "$LEAF_CERT" | cut -d= -f2)"
log "ca:   $CA_CERT (import this once to trust the edge)"
