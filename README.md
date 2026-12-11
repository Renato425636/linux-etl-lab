# linux-etl-lab

A small production-style ETL on a bare Ubuntu 24.04 server: a Python job collects the USD-BRL exchange rate every 10 minutes, deduplicates it and writes monthly CSV files. It runs as a locked-down service account under **systemd**, sits behind a **ufw** firewall, is reachable only over **key-based SSH**, and raises an alert when a run fails.

Built from scratch, by hand, to practise the Linux, networking and operations side of data engineering. No Docker, no cloud: just the pieces that container platforms and managed schedulers hide.

```
          every 10 min
 meu-etl.timer ───────────► meu-etl.service  (User=etl, ProtectSystem=strict)
                                │
                                ├─ GET economia.awesomeapi.com.br/json/last/USD-BRL
                                ├─ same bid as last row? ── yes ──► log "no change", exit 0
                                └─ no ──► append to /var/lib/etl/cotacao_usd_brl_YYYY-MM.csv
                                │
                       exit != 0│ OnFailure=
                                ▼
                     alerta-etl@meu-etl.service.service
                                └─► /var/log/etl-alertas.log + journal (priority err)
```

## What's in it

| Area | What I did |
|---|---|
| **Access** | Personal sudo user; SSH with an ed25519 key only (`PasswordAuthentication no`, `PermitRootLogin no`) in a drop-in under `sshd_config.d/` |
| **Network** | ufw: default deny incoming, allow only 22 and 8000; verified *timeout* (filtered) vs *connection refused* (nothing listening) from the host |
| **Least privilege** | Dedicated system user `etl` (`nologin`, no sudo); data dir `/var/lib/etl` owned by `etl` with mode `750` |
| **Job** | Python standard library only (Ubuntu 24.04 blocks system-wide `pip`, PEP 668); non-zero exit on any error so systemd records a failure |
| **Scheduling** | `Type=oneshot` service + timer (`OnCalendar=*:0/10`, `Persistent=true` to catch up after downtime) |
| **Hardening** | `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ReadWritePaths=/var/lib/etl` |
| **Idempotency** | Skips the write when the bid equals the last stored bid ("no change" is a success, not a failure) |
| **Rotation** | One CSV per month, chosen by file name (`cotacao_usd_brl_2026-12.csv`); a new month creates a new file with its header |
| **Alerting** | `OnFailure=alerta-etl@%n.service`, a template unit that logs which unit failed; verified by blocking outbound traffic and checking the alert log |
| **Observability** | `journalctl -u meu-etl`, `systemctl list-timers`, failure drills (outbound traffic blocked with ufw) |

## Layout

```
etl/cotacao.py                    -> /opt/etl/cotacao.py           (root:root 755)
systemd/meu-etl.service           -> /etc/systemd/system/
systemd/meu-etl.timer             -> /etc/systemd/system/
systemd/alerta-etl@.service       -> /etc/systemd/system/
```

## Run it

On a fresh Ubuntu 24.04 VM (I used [Multipass](https://multipass.run)):

```bash
sudo useradd --system --home-dir /var/lib/etl --create-home --shell /usr/sbin/nologin etl
sudo chmod 750 /var/lib/etl
sudo install -D -m 755 etl/cotacao.py /opt/etl/cotacao.py
sudo cp systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now meu-etl.timer

systemctl list-timers meu-etl.timer
journalctl -u meu-etl -f
```

## Design decisions

- **Deduplicate on the value, not the source timestamp.** The question I wanted the data to answer is *when did the rate move*, so a repeated bid is skipped. The trade-off: a flat afternoon produces one row, so the file no longer proves that every 10-minute run happened (the journal does).
- **Rotate by file name instead of by reading the previous record.** Putting the month in the path makes "do I need a new file?" a single `exists()` check, with no need to read or list anything. It is the same idea as `dt=YYYY-MM-DD/` partitions in object storage. The month is computed at the top of the script, which is fine because systemd starts a fresh process on every run.
- **Months roll over in UTC.** Consumers can convert; the boundary is documented rather than implicit.
- **"No change" exits 0.** It is a normal outcome, not a failure; a non-zero exit would mark a healthy run as failed and, with `OnFailure=` wired up, page every 10 minutes.
- **Cost of the dedup read.** `last_bid()` reads the current month's file: O(n), but n is capped at about 4,300 rows a month by the rotation. Without rotation I would `seek()` to the end and read only the last bytes (O(1)), as `tail` does.

## What went wrong (and what I learned)

| Symptom | Cause | Fix / lesson |
|---|---|---|
| `Syntax error: "(" unexpected` | Missing shebang, so the kernel ran the file with `/bin/sh` | `#!/usr/bin/env python3` must be line 1; executing a file directly depends on it |
| `TabError` / `IndentationError` | Tabs and spaces mixed after pasting into nano | `cat -A` shows tabs as `^I`; `set tabstospaces` in `.nanorc` |
| `Permission denied` editing a unit as `etl` | `sudo -u etl` runs as the service account, which cannot touch `/etc` | `sudo` to administer the system, `sudo -u etl` to test what the service can do |
| `py_compile` → `Permission denied: __pycache__` | Syntax was fine; it tried to write `.pyc` into a root-owned dir | Check syntax with `ast.parse` instead |
| `IndexError` reading the last row | Code assumes the last line has the expected columns | Validate input before indexing (open item: skip blank lines) |
| Alert never fired | `OnFailure=alerta-elt@...` (typo) pointed at a unit that did not exist | `systemctl show -p OnFailure` + `systemd-analyze verify`; then force a failure to prove the alert path |
| Port 9000 timed out | Rule added for 900, not 9000 | `ufw status numbered`; a timeout means filtered, refused means nothing listening |

## Cloud mapping

| Here | GCP |
|---|---|
| `Type=oneshot` service + timer | Cloud Run Job + Cloud Scheduler |
| `User=etl` | Job service account |
| `ProtectSystem=strict` / `ReadWritePaths` | Ephemeral filesystem + IAM-scoped bucket |
| `journalctl` | Cloud Logging |
| `OnFailure=` | Cloud Monitoring alerting policy |
| Monthly CSV in `/var/lib/etl` | GCS objects under `dt=YYYY-MM/`, or a partitioned BigQuery table |

## Next

- [ ] Send the alert to a real channel (webhook), with the token in an `EnvironmentFile` (mode 600)
- [ ] Skip blank lines when reading the last row
- [ ] Put an nginx reverse proxy + TLS in front of a small API serving the CSV (project L4)
- [ ] Containerise the job and run it with Docker Compose, then as a Kubernetes CronJob
