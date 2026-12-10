[![XERJ Corpus Hub contributor](https://hub.xerj.org/contributors/annsterdam2000-oss/badge.svg)](https://hub.xerj.org/contributors/annsterdam2000-oss)

# Geryon Recon

**Self-hosted distributed OSINT and reconnaissance framework.**  
*Three bodies, one purpose.*

> Named after **Geryon**, the three-bodied king of Tartessos.
>
> **Сервер. Агенты. Панель. Три тела — одна цель.**

Geryon Recon is a Python-based platform for collecting and organizing information from open sources. A central server distributes tasks to worker agents, stores their results in SQLite, and presents them in a browser-based control panel.

It is designed to be self-hosted: you run the server, agents, and panel in an environment you control. Some modules still contact external services and public data sources, so network access may be required.

## Project at a glance

- **Server:** FastAPI task coordinator and SQLite-backed state.
- **Agents:** Python workers that execute registered modules and report results.
- **Panel:** lightweight browser UI built with vanilla JavaScript.
- **Deployment:** self-hosted; one machine can run the whole stack, or agents can run on separate machines.
- **License:** GNU AGPL-3.0. Releases before v1.3.1 were published under MIT.

## Architecture

| Component | Responsibility |
|---|---|
| `server/` | FastAPI API, task orchestration, agent registry, SQLite persistence |
| `agent/` | Worker lifecycle, module registry, task execution and result reporting |
| `panel/` | Browser-based interface for agents and tasks |

The server assigns tasks to agents that advertise support for the requested module. Agents execute the task and return a structured result. The panel displays the current state and collected output.

## Modules

| Module | Purpose |
|---|---|
| `email` | Email-related DNS information and Gravatar lookup |
| `email_reg` | Checks public registration signals for an email address using Holehe |
| `domain` | Domain information such as WHOIS, DNS, subdomains, TLS/SSL and HTTP |
| `domain_admin_scan` | Limited inventory of in-scope public subdomains, selected TCP ports and fixed HTTP paths |
| `ssh_check` | Reads an SSH service banner and the SHA-256 fingerprint of the negotiated host key; does not authenticate |
| `http_check` | HTTP endpoint inspection |
| `username` | Checks a username across supported public websites |
| `ip` | IP-related information such as geolocation, ASN, PTR and RIR WHOIS |
| `phone` | Public numbering metadata such as carrier, region and line type |
| `person` | Searches public sources using a name |
| `telegram` | Checks public Telegram account information by username |
| `geo` | Resolves coordinates or an address and looks up nearby places |
| `exif` | Reads metadata embedded in an image, such as GPS, date and device information |
| `sysinfo` | Collects local machine telemetry through LibreHardwareMonitor |

Module availability depends on the agent build and its installed dependencies. External services may impose rate limits, change their APIs, or become unavailable.

### New modules in the current pull request

The open feature pull request adds `ssh_check` and `domain_admin_scan`. These changes are not part of the stable v1.3.1 release until the pull request is reviewed, tested and merged.

- `ssh_check` performs a read-only SSH handshake. It does not try passwords or log in. The reported fingerprint belongs to the host key negotiated for that connection; it is not a complete inventory of every key or algorithm supported by the server.
- `domain_admin_scan` checks a small fixed list of ports and HTTP paths. It uses HEAD requests, does not follow redirects, and does not read response bodies or file contents. An HTTP 200 response is only a candidate signal, not proof of a vulnerability or exposed secret.

## Security and authorized use

Use network-inspection modules only against systems and domains that you own or are explicitly authorized to assess. You are responsible for obtaining permission and complying with applicable laws, service terms and organizational policies.

The newer inspection modules are intentionally limited:

- Targets must resolve to public IP addresses; private, loopback, link-local and other non-public addresses are rejected.
- The feature branch pins connections to the public IP addresses that were validated during resolution, rather than resolving the hostname again for each connection.
- `domain_admin_scan` uses a fixed port/path list, does not authenticate, does not follow redirects and does not read response bodies.
- `ssh_check` performs no authentication attempts.

These safeguards reduce accidental exposure and keep the modules bounded; they do not replace authorization, network controls or a proper security review.

The server uses an API token for protected operations. Configure a strong, unique token in your local `.env` file and do not commit secrets. Treat the server and panel as sensitive services: restrict network access, use trusted networks, and do not expose them publicly without an appropriate deployment security review.

## Installation

### Requirements

- Python 3.10 or newer
- Git
- Network access for modules that query external services
- Optional: LibreHardwareMonitor for the `sysinfo` module

Install the Python dependencies from the repository root:

```bash
python -m pip install -r requirements.txt
```

### Configure the server

Copy the example environment file to `server/.env`:

**Windows (PowerShell):**
```powershell
Copy-Item server/.env.example server/.env
```

**Linux / macOS:**
```bash
cp server/.env.example server/.env
```

Edit `server/.env` and set at least:

- `GERYON_API_TOKEN` — a strong, unique secret used by the server and panel.
- `GERYON_SERVER_URL` — the URL agents use to reach the server. For a single-machine setup, the default loopback address may be suitable.
- `DISCORD_WEBHOOK_URL` — optional, if Discord notifications are configured.

Keep `server/.env` private. Do not paste tokens or webhook URLs into issues, logs, screenshots or public commits.

## Run

Open separate terminals from the repository root.

### 1. Start the server

```bash
cd server
python server.py
```

The development configuration may bind the server to `0.0.0.0:5555`. This makes it reachable through the machine's network interfaces; use firewall rules and a trusted network, and do not assume the service is private merely because it is self-hosted.

### 2. Start an agent

In another terminal:

```bash
cd agent
python agent.py --count 1
```

Use `--count N` to start multiple worker threads on the same machine.

### 3. Open the panel

Open the panel in a browser at:

```text
http://127.0.0.1:5555
```

When prompted, enter the API token configured in `server/.env`.

Useful routes:

- `/menu` — main menu
- `/panel` — agent and task management
- `/about` — project information

For agents on another machine, set `GERYON_SERVER_URL` to an address reachable from that machine. Ensure the server port is intentionally exposed only to the required network.

## Development and tests

Run the test suite from the repository root:

```bash
python -m pytest
```

If pytest is not installed:

```bash
python -m pip install pytest
```

Tests and static checks do not replace integration testing against the actual services and network environment.

## Release notes

The latest stable release documented here is **v1.3.1**. Changes currently under review are recorded in [CHANGELOG.md](CHANGELOG.md) under `Unreleased`.

See the changelog for the history of fixes and features.

## License

Geryon Recon is distributed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See [LICENSE](LICENSE) for the full text.

Previous releases before v1.3.1 were distributed under the MIT License.

## Author

**REP_DOTA 2** — [GitHub](https://github.com/annsterdam2000-oss)
