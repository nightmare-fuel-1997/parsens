# Parsense (`parsense`) — Agent & Workspace Rules

## Language Requirement (MANDATORY)
- Communicate with the user exclusively in **Persian (Farsi)** unless the user explicitly asks to switch languages.
- Technical identifiers, API routes, SQL/MQTT keywords, library names, and code snippets remain in English inside backticks.
- All product and architecture specifications under `docs/` are written in Persian.

## Workspace & Remote Test Boundary (MANDATORY)
- This repository (`m:\projects\tempRevised`) is the standalone **Parsense (`parsense`)** codebase with its own independent Git repository.
- **NEVER** connect to, modify, pull into, or interfere with `/opt/morghdari` on any server (`morghdari` is an unrelated separate project).
- **NEVER run Django/pytest tests on the local Windows machine** unless the user explicitly asks to run them locally.
- When ready for remote integration tests (`migrate-gate`, `pytest`, `e2e-bootstrap`), coordinate with the user to deploy into an **isolated Parsense directory** (e.g., `/opt/parsense` with `parsense_ci` Compose project name) via `ssh-mcp` (`ssh_exec`, `ssh_upload`, etc.) — never ad-hoc Python `paramiko` scripts.

## Architecture Invariants (Parsense v1.0)
1. **Domains:** Environmental monitoring ONLY (`temp`, `humidity`, auto-discovered `pressure`). Zero poultry concepts (`farms`, `saloons`, `flocks`, `reports`, `compat`).
2. **Device Model:** Logical `SensorSlot` (+ optional `SensorGroup`) is decoupled from physical `DeviceUnit` (`SensorHardwareHistory`), with immutable `org_id` on `SensorSlot`.
3. **Auth & RBAC:** Controlled B2B `Organization` creation; `User` supports dual auth (email/password + SMS/email OTP) and multi-org switching; 3 tenant roles (`owner`, `operator`, `viewer`) + `AccountRoleScope` per group/slot; `is_platform_staff` + TOTP MFA + audited `support_session` / `installer_session`.
4. **MQTT `1.5 KB` Buffer Ceiling:** MQTT 3.1.1 on `:1883` (`:8883` ready). All outbound/inbound packets must stay well below `1,536 bytes` (server hard guard `<= 1024 B`, normal packets `< 250 B`). `manual_ack=True` + Lua atomic persistence.
5. **Alerting & Retention:** 60s lighter-test smart velocity grace (`55s` default for 4G jitter tolerance) with Plateau Protection, 3-tier escalation, `LOS Watchdog`, pluggable `NotificationDispatcher`, `90d` compression / `180d` retention on `sensor_telemetry`, permanent hourly/daily aggregates, and Jalali `CSV`/`XLSX` exports (`Asia/Tehran`).
