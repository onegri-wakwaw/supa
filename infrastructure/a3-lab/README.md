# M5.2.1-A3 isolated API HTTPS lab

This is a disposable **lab-only** HTTPS front door for the A3 enrollment API.
It is not production ingress, does not configure DNS/firewall rules, and never
touches the ESP32. Caddy terminates TLS using its own internal CA; the public
root certificate is exported for the A3 host helper. The Caddy data directory
contains the corresponding private CA key and must remain private.

## Preconditions

- Linux host with Docker Engine/Compose v2, OpenSSL, curl, getent, ip, and PostgreSQL client tools.
- Python 3.14 environment with this repository's refreshed backend dependencies installed.
- A local .env created from the root .env.example, with non-placeholder
  local PostgreSQL owner/runtime passwords. Never use production credentials.
- A disposable PostgreSQL 18 database initialized with its restricted
  supa_runtime role (either the root Compose service or the host PostgreSQL 18 instance). The API process itself runs as that non-owner,
  non-superuser, NOBYPASSRLS role; only migrations run as the local DB owner.
- The isolated step-ca POC initialized using
  infrastructure/pki/step-ca/poc/setup.sh.
- Smallstep CLI 0.30.2 installed on the host and available as step.
  The pinned archive SHA-256 is
  abf5ffe9a39c01c7b4e777d50a96f30f33f5bd8eeafa2dfeef22b8a4abeee14a.

Install the pinned CLI if it is not already available:

~~~bash
mkdir -p "$HOME/.local/bin" "$HOME/.cache/supa"
curl -fsSL -o "$HOME/.cache/supa/step.tgz" \
  https://github.com/smallstep/cli/releases/download/v0.30.2/step_linux_0.30.2_amd64.tar.gz
echo "abf5ffe9a39c01c7b4e777d50a96f30f33f5bd8eeafa2dfeef22b8a4abeee14a  $HOME/.cache/supa/step.tgz" | sha256sum -c -
tar -xzf "$HOME/.cache/supa/step.tgz" -C "$HOME/.cache/supa"
install -m 0755 "$HOME/.cache/supa/step_0.30.2/bin/step" "$HOME/.local/bin/step"
export PATH="$HOME/.local/bin:$PATH"
step version
~~~

## Start sequence

1. Choose exactly one PostgreSQL endpoint. The recommended isolated Docker service uses PostgreSQL 18.7 on host port 55432 (the new Compose volume is separate from any older PG17 volume):

   ~~~bash
   POSTGRES_PORT=55432 docker compose up -d postgres
   ~~~

   Ensure POSTGRES_HOST=127.0.0.1 and POSTGRES_PORT=55432 in the local .env when using this container. If using the already-installed host PostgreSQL 18 instead, do not start the Compose postgres service; set POSTGRES_HOST=127.0.0.1 and POSTGRES_PORT=5432, and initialize the local database/runtime role there.\n\n2. Initialize/start the isolated step-ca POC if it has not already been
   initialized. Do not use --reset when state exists:

   ~~~bash
   bash infrastructure/pki/step-ca/poc/setup.sh
   ~~~

3. Activate the project's Python virtual environment, ensure the step
   CLI is on PATH, then start the API in a dedicated terminal:

   ~~~bash
   source .venv/bin/activate
   bash infrastructure/a3-lab/start-api.sh
   ~~~

   The script applies pending migrations using the local PostgreSQL owner,
   verifies the runtime role is not a table owner/superuser and does not bypass
   RLS, then starts Django bound only to 127.0.0.1:8000. Keep this
   terminal open. It exports no production service and uses the disposable
   step-ca root/provisioner files under the ignored POC state directory.

4. Configure local DNS so supa-api.home.arpa resolves to the laptop's
   private LAN IPv4 address. Then, in another terminal, start the TLS proxy:

   ~~~bash
   export A3_API_BIND_ADDRESS=192.168.1.20  # replace with the laptop's actual private LAN IPv4
   export A3_API_HOSTNAME=supa-api.home.arpa
   bash infrastructure/a3-lab/start-https.sh
   ~~~

   The script verifies DNS and local binding, checks the Django upstream,
   starts Caddy on that LAN address only, exports the public internal-CA root
   to $HOME/.local/state/supa/a3-lab/api-root.crt, and performs a
   hostname-verified HTTPS request to the API schema. It does not install the
   CA system-wide or alter firewall/DNS settings.

5. If this disposable database does not yet have a local Platform Admin
   account, create one in another terminal:

   ~~~bash
   source .venv/bin/activate
   bash infrastructure/a3-lab/create-platform-admin.sh
   ~~~

   The command creates a Django superuser using the restricted runtime DB
   identity. Enter a strong unique local password at the hidden prompt. Do not
   reuse a production password.

6. Immediately before the A3 session, create a fresh one-time authorization
   through the HTTPS API:

   ~~~bash
   source .venv/bin/activate
   python infrastructure/a3-lab/authorize-device.py \
     --api-base-url "https://supa-api.home.arpa:8443" \
     --api-ca-file "$HOME/.local/state/supa/a3-lab/api-root.crt" \
     --tenant-id "$TENANT_UUID" \
     --device-id "$DEVICE_UUID"
   ~~~

   The client prompts for the Platform Admin email and hidden password, uses
   the HTTPS session and CSRF protection, and creates authorization only for
   the exact tenant/device pair. It prints the one-time token once to the
   interactive terminal; do not redirect output or save the token. Enter it
   into the A3 helper's hidden token prompt within 15 minutes.

7. Use the API values with send_a3_live_session.py:

   - API base URL: https://supa-api.home.arpa:8443
   - API CA file: $HOME/.local/state/supa/a3-lab/api-root.crt

   Pass them as --api-base-url and --api-ca-file. The host helper trusts this
   CA only for this API request; do not disable TLS verification.

8. When the helper prints "Durable issuance intent: <uuid>", process
   that exact intent promptly in a third terminal. Keep the helper terminal
   open while it polls:

   ~~~bash
   source .venv/bin/activate
   bash infrastructure/a3-lab/process-intent.sh "$TENANT_UUID" "$INTENT_UUID"
   ~~~

   This runs the existing process_device_issuance management command
   with the isolated step-ca adapter and the restricted PostgreSQL runtime
   role. It issues/reconciles only the supplied tenant+intent pair. Do not run
   it with a DB owner/superuser. The helper's certificate polling timeout is
   120 seconds; process the intent as soon as it is printed. The firmware's
   RAM-key live session has its own 180-second deadline. If it times out, the
   key is lost: reconcile/revoke the exact pending credential and start with a
   fresh CSR; never reuse the old certificate for a new RAM key.

## Stop

Stop the Caddy proxy without deleting its PKI state:

~~~bash
A3_API_HOSTNAME=supa-api.home.arpa \
A3_API_BIND_ADDRESS="$A3_API_BIND_ADDRESS" \
A3_CADDY_DATA_DIR="$HOME/.local/state/supa/a3-lab/caddy-data" \
docker compose -f infrastructure/a3-lab/compose.yaml down
~~~

Stop the Django API with Ctrl-C. Stop step-ca with its documented Compose
command. Preserve all POC state until issuance outcomes and evidence are
reconciled. Never delete the Caddy data directory while its CA root is still
needed to verify captured evidence.

## Explicit boundaries

- HTTPS is lab-only and uses a private Caddy internal CA; it is not a public or
  production PKI hierarchy.
- The API is reachable only through the selected private LAN listener; the
  Django upstream remains loopback-only.
- No secrets are placed in helper argv. Wi-Fi password and enrollment token
  continue to be hidden TTY inputs.
- No firewall/DNS changes, board reset, flash/erase, serial provisioning write,
  power-cycle, eFuse operation, production CA, or production tenant is performed
  by these scripts.
- A successful HTTPS health check proves only the API transport path. It does
  not prove physical provisioning or mTLS; those remain separately authorized
  and evidenced tests.
