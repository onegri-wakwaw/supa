# Isolated step-ca A3 proof of concept

This directory contains a disposable Smallstep `step-ca` deployment used only to
exercise the A3 issuer adapter and certificate profile. It does not select a
production CA, define production trust custody, or provide physical ESP32
evidence.

Everything the harness creates lives in `state/` and is ignored by Git. The CA
root, intermediate, provisioner private key, and generated passwords are
disposable test material. Never reuse them outside this POC.

## Requirements

- Docker Engine with Compose v2
- OpenSSL
- Python 3 with the backend test/runtime dependencies (`cryptography`, Django)
- The Smallstep `step` CLI for the adapter exercise (version 0.30.2 was used)

The adapter invokes the `step` CLI to mint a short-lived one-use token and then
posts the CSR to the CA `/sign` endpoint. Pass the CLI path with `--step-cli` or
`SUPA_STEP_CA_CLI` when it is not on `PATH`.

## Run

```bash
bash infrastructure/pki/step-ca/poc/setup.sh
python3 infrastructure/pki/step-ca/poc/exercise_adapter.py \
  --step-cli /path/to/step
```

`setup.sh` creates `state/`, generates random CA and provisioner passwords,
initializes the PKI as the invoking user, patches the JWK provisioner to use the
SUPA device leaf template, starts the pinned image, and waits for its health
check. Use `setup.sh --reset` to discard and recreate the disposable state.

The CA listens on `127.0.0.1:${STEP_CA_POC_PORT:-19443}`. Override the image with
`STEP_CA_IMAGE` only when deliberately testing another pinned version.

Stop and remove the container with:

```bash
docker compose -f infrastructure/pki/step-ca/poc/compose.yaml down --remove-orphans
```

## What the exercise proves

- The adapter creates a CSR-bound one-use token and obtains a certificate for a
  synthetic host-generated P-256 CSR through the real step-ca `/sign` API.
- The returned chain terminates at the pinned root.
- The leaf satisfies the device profile: CN = UUID, exactly one
  `urn:supa:device:{uuid}` URI SAN, ECDSA P-256, digitalSignature-only KeyUsage,
  clientAuth-only EKU, and a lifetime inside the 24-hour ceiling.
- Replaying the same durable request reference returns the same certificate.
- Passive revocation is accepted and `reconcile_revocation` reports the recorded
  outcome.

The default requested lifetime is 23 hours because step-ca backdates `notBefore`
by one minute; this keeps the complete lifetime at or below the 24-hour profile
ceiling.

## Deliberate limitations

- The exercise uses a host-generated synthetic CSR and an in-memory disposable
  key. It is not evidence that an ESP32-generated CSR was issued, installed, or
  used for mTLS.
- Revocation is recorded by this isolated CA. This POC does not prove M5.2.3
  propagation targets, active-session termination, or production CRL delivery.
- The adapter journal is local and operator-reconciled. An ambiguous post-submit
  outcome remains `UNKNOWN`; the exercise does not turn the local journal into a
  CA-side lookup API.
- The CA template and TLS listener are test-only and are not a production
  configuration.
