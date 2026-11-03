# One-shot issuer for the edge's development certificates. A dedicated image rather
# than `apk add openssl` at container start: the init step runs on every `up`, and
# pulling a package from the network there would make a local start depend on an
# internet connection it does not otherwise need.
FROM alpine:3.20

RUN apk add --no-cache openssl

COPY generate-certs.sh /usr/local/bin/generate-certs.sh
RUN chmod 0755 /usr/local/bin/generate-certs.sh

ENTRYPOINT ["/usr/local/bin/generate-certs.sh"]
