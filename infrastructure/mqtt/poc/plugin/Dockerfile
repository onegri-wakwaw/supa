# Test-only Mosquitto plugin build. The broker image pins 2.1.4; the exact
# matching 2.1.4 plugin headers are compiled into the shared object so the
# runtime ABI is not inferred from an unrelated distribution package.
FROM alpine:3.24 AS build

ARG MOSQUITTO_VERSION=2.1.4
ARG MOSQUITTO_SHA256=11de1aac1a700a85031e744ad6a93661835d8e716bc21d1e40c94eb507b670ef

RUN apk add --no-cache cjson-dev curl gcc musl-dev openssl-dev
WORKDIR /src
RUN curl -fsSL \
        "https://github.com/eclipse-mosquitto/mosquitto/archive/refs/tags/v${MOSQUITTO_VERSION}.tar.gz" \
        -o /tmp/mosquitto.tar.gz \
    && echo "${MOSQUITTO_SHA256}  /tmp/mosquitto.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/mosquitto.tar.gz --strip-components=1

COPY registry_cert_binding.c /src/plugins/registry_cert_binding.c
RUN gcc -std=c11 -fPIC -shared -O2 -Wall -Wextra -Werror \
        -Iinclude -o /registry_cert_binding.so \
        plugins/registry_cert_binding.c -lcrypto

FROM eclipse-mosquitto:2.1.4-alpine
COPY --from=build /registry_cert_binding.so \
    /usr/local/lib/mosquitto_registry_cert_binding.so
