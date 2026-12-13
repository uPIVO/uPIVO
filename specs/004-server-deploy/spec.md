# Feature Specification: One-Command Server Deployment Automation

**Feature Branch**: `feat/004-server-deploy`
**Created**: 2026-12-13
**Status**: Clarified
**Input**: User description: "Automated one-command deployment of the full UPIVO product (frontend, backend API, background workers, database, cache, and unified HTTP entry point) to a shared rented Ubuntu Linux server on a dedicated configurable port (default 8080) without affecting neighboring services, keeping secrets out of Git, supporting explicit version/branch selection (defaulting to main), and providing reproducible logs and documentation suitable for the Deploy Automation coursework report."

### Clarifications

#### Session 2026-12-13

- **Q**: How should the target revision's source code be delivered to the server (supporting private repositories without storing personal GitHub credentials on the shared VPS)?
  **A**: Export the target remote revision locally from Git (`git fetch` + archive of the exact remote ref) and stream it over SSH to the server. No GitHub deploy keys or tokens are stored on the server, and local uncommitted files are never included.
- **Q**: What should happen if an update fails health checks on an already deployed server?
  **A**: Automatically roll back the application release/containers to the previous working revision (without automatically downgrading database migrations), while still exiting with a non-zero status and printing diagnostic logs for the failed release.
- **Q**: Which secrets are required during preflight validation, and should scheduled background collection be enabled by default in production?
  **A**: Preflight MUST require all core and integration secrets (database password, auth token secret, active AI provider API keys, and Telegram credentials/session), and scheduled background collection MUST be enabled by default in production configuration.
- **Q**: What SSH privilege model and firewall (`ufw`) behavior should the script assume?
  **A**: Assume SSH access as `root` or a user with passwordless `sudo`. Add the allow rule for the configured public HTTP port only when `ufw` is already active; never force-enable an inactive firewall on a shared server.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One-Command Full-Stack Deployment to Linux Server (Priority: P1)

A developer runs a single command from their workstation to deploy or update the complete UPIVO application (web interface, API service, background processing, persistent data stores, and unified HTTP entry point) on a remote Linux server without manually logging into the server to install dependencies, edit files, or restart services.

**Why this priority**: This is the core outcome required both to make UPIVO publicly accessible for the team and to satisfy the Deploy Automation requirement that manual server setup and ad-hoc commands are eliminated.

**Independent Test**: Run the deployment command against a clean target directory on the Linux server; verify that the command finishes without manual server intervention, prints the public application URL, and that a user can open the web interface, register/sign in, and use API-backed screens through that single URL.

**Acceptance Scenarios**:

1. **Given** a Linux server without the container runtime or application directory yet configured and a valid local deployment configuration file, **When** the developer runs the single deployment command, **Then** the server runtime and required firewall rule for the configured application port are provisioned automatically, all application components start in dependency order, database schema updates complete before the API serves traffic, and the command reports healthy status with the public URL.
2. **Given** an already deployed server, **When** the developer pushes new commits to `main` and runs the same single deployment command again, **Then** the server updates to the new revision, applies any pending schema updates, restarts updated components without losing existing database records or stored media files, and passes post-deployment health checks.

---

### User Story 2 - Safe Coexistence on Shared Server & Secret Hygiene (Priority: P1)

The deployment runs on a shared server that already hosts unrelated services (such as a game server and a VPN service on port 443) and must strictly isolate UPIVO's files, network ports, and internal services while keeping all credentials out of version control.

**Why this priority**: Interfering with neighboring services or exposing internal databases or secrets would cause immediate operational damage and violate the security requirements of the deployment task.

**Independent Test**: Inspect the server before and after deployment to confirm neighboring services remain running with unchanged ports and firewall rules, only the single configured public application port is externally reachable for UPIVO, internal data stores are unreachable from the public network, and no secret values exist in Git or world-readable files on the server.

**Acceptance Scenarios**:

1. **Given** a shared server with existing active services and firewall rules, **When** the deployment runs using the configured public port (default `8080`), **Then** all UPIVO files live inside a dedicated directory (e.g., `/opt/upivo`), ports `80`, `443`, and all existing service ports remain untouched, and no unrelated services are restarted or disrupted.
2. **Given** a repository with only a secret-free configuration template committed, **When** the developer provides secrets in a local ignored environment file and runs the deployment command, **Then** required secrets are validated before touching the server, transferred securely to the server with owner-only file permissions, never printed in logs, and never committed to version control.
3. **Given** a running UPIVO deployment, **When** an external client probes the server, **Then** only the single configured public HTTP port responds for UPIVO while database, cache/queue, and raw internal API ports are not exposed on public network interfaces.

---

### User Story 3 - Safe Version Selection (Default `main`, Explicit Override) (Priority: P2)

A developer can deploy the production `main` branch by default, or explicitly target a specific branch, tag, or commit when testing a release candidate, without relying on whichever local branch happens to be checked out on their workstation.

**Why this priority**: Prevents accidental deployment of work-in-progress local branches or uncommitted changes while still allowing controlled testing of specific revisions on the server.

**Independent Test**: Run the deployment command without version arguments from a non-`main` local checkout and verify it deploys `main`; then run it with an explicit target reference and verify it requests confirmation (or requires an explicit non-interactive approval flag) and deploys the requested revision.

**Acceptance Scenarios**:

1. **Given** the developer is currently on a feature branch locally with uncommitted edits, **When** they run the deployment command without version arguments, **Then** the server deploys the latest `main` revision from the remote repository and ignores local uncommitted files.
2. **Given** the developer wants to deploy a specific branch or tag, **When** they invoke the command with an explicit version reference, **Then** the command clearly displays the non-`main` target and requires explicit confirmation (unless an explicit confirmation bypass flag is passed) before updating the server.

---

### User Story 4 - Post-Deployment Verification, Diagnostics, and Operational Controls (Priority: P2)

After every deployment, the command automatically verifies that the web interface, API health, and database connectivity are operational, and provides clear logs plus simple stop/status controls for maintenance and coursework reporting.

**Why this priority**: Ensures broken deployments fail loudly with actionable diagnostics and gives reproducible evidence (logs, health checks, documented commands) for operational reliability and coursework submission.

**Independent Test**: Trigger a deployment with a valid configuration and inspect the structured output log confirming version deployed, service statuses, and health check results; also test an intentional misconfiguration (such as a missing required secret) and confirm fast failure with a clear diagnostic message.

**Acceptance Scenarios**:

1. **Given** a completed deployment run, **When** all services finish starting, **Then** the command verifies public HTTP reachability of the web interface, API liveness, and database readiness, and outputs a concise summary including deployed revision, service status, and public URL.
2. **Given** a deployment where a required component fails to start or fails health verification within the timeout, **When** the check times out or exits with error, **Then** the command exits with a non-zero status and outputs recent diagnostic logs for the failing component without masking the failure as success.
3. **Given** a running deployment on the server, **When** the developer needs to inspect status or stop the application stack without deleting stored data, **Then** a single documented operational command shows status or cleanly stops UPIVO services while preserving database and media volumes.

---

### Edge Cases

- **Missing or invalid secrets before deploy**: If the local environment file is missing, or required secrets (such as database password or auth token secret shorter than 32 characters) are empty or left as placeholders, the command fails immediately before modifying the server and lists the invalid variable names (without printing secret values).
- **Port conflict with existing server services**: If the configured public port is already bound by an unrelated process on the server (e.g., `443`, `22`, `25565`, or another app), the command aborts with a clear conflict message and does not stop the occupying process.
- **HTTP-only access without a domain (cookie authentication)**: When served over plain HTTP (`http://<ip>:<port>`), browser session cookies configured with `Secure=true` would be silently rejected by browsers; the deployment configuration template and validation must explicitly account for HTTP-by-IP mode while keeping HTTPS readiness clear for future domain attachment.
- **Media storage permissions on Linux**: Application services running as a non-root user must be able to write and read uploaded/fetched media files in persistent storage without permission errors on a fresh Linux server.
- **SSH connectivity or authentication failure**: If the server is unreachable or SSH credentials fail, the command exits promptly with a clear error message.
- **Private repository access from the server**: Source code is exported from the resolved remote Git reference on the developer's workstation and streamed over SSH to the server, so both public and private repositories work identically without storing GitHub keys or tokens on the shared VPS.
- **Failed rollout on a live server**: If a new release fails to become healthy on a server that already has a previous working release, the deployment automatically restores the previous release's code and containers (without running destructive database downgrades), prints diagnostic logs for the failed attempt, and exits non-zero.
- **Idempotent repeated runs**: Running the deployment command multiple times in a row when no code changed must complete cleanly without duplicating firewall rules, corrupting data, or failing on already-installed server prerequisites.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The deployment tool MUST deploy and update the full UPIVO application stack (web frontend, API service, background worker, scheduled task runner, database, cache/message broker, schema migration step, and unified HTTP entry point) via a single command invoked from the developer's workstation.
- **FR-002**: The deployment tool MUST automatically and idempotently provision missing server-side runtime prerequisites using `root` or passwordless `sudo` over SSH, and add the firewall allow rule for the configured public HTTP port ONLY when the host firewall is already active (never force-enabling an inactive firewall), without modifying or restarting unrelated services or existing firewall rules.
- **FR-003**: All UPIVO deployment files, configuration, and persistent storage MUST be isolated inside a dedicated server directory (default `/opt/upivo`) and isolated runtime namespace so neighboring applications on the shared server are never affected.
- **FR-004**: The public HTTP entry point MUST bind to a single configurable port (default `8080`, avoiding ports `80` and `443` by default) and route web interface requests (including client-side SPA routes), `/api/*`, `/media/*`, and health endpoints under one origin so cross-origin browser configuration is unnecessary for same-origin use.
- **FR-005**: Internal application components (database, cache/broker, and raw backend API) MUST NOT be exposed on public network interfaces; only the single configured public HTTP entry point may accept external traffic for UPIVO.
- **FR-006**: The deployment workflow MUST store only a secret-free configuration template in version control, validate all required core and integration configuration/secret parameters locally before modifying the server (database password, auth token secret ≥32 chars, active AI provider keys, Telegram credentials/session, and HTTP/HTTPS cookie compatibility), enable scheduled background collection by default in the production template, and transfer the runtime environment file to the server with owner-only (`0600`) permissions without logging secret values.
- **FR-007**: By default, the deployment command MUST resolve and export the remote `main` branch on the developer's workstation and stream that exact revision archive over SSH to the server (ignoring local branch checkout and uncommitted edits, and storing no Git credentials on the server); it MUST also accept an explicit version selector (branch, tag, or commit) with explicit confirmation required for non-`main` targets.
- **FR-008**: Every deployment MUST execute database schema migrations before serving updated API traffic, preserve persistent database and media storage across redeployments, and ensure non-root application processes have write access to persistent media storage.
- **FR-009**: Application services MUST be configured to restart automatically after unexpected crashes or server reboots, while one-shot migration tasks MUST run to completion and exit cleanly.
- **FR-010**: After starting or updating services, the deployment command MUST run automated health verification against the public entry point (frontend root, API liveness, and database readiness). If health verification fails on a server with a previous working release, the deployment MUST automatically roll back the application release/containers to the previous working revision (without automatically downgrading database migrations), output diagnostic logs for the failed release, and exit with a non-zero status.
- **FR-011**: The deployment toolkit MUST include a clean way to check deployment status and stop UPIVO services on the server without deleting persistent data or affecting other server workloads.
- **FR-012**: The deployment workflow MUST be accompanied by clear Russian-language operational documentation in `docs/` covering prerequisites, secret setup, single-command deployment, version switching, verification, rollback/stop, and security measures.

### Key Entities

- **Deployment Configuration (`env` profile)**: The set of runtime variables and secrets required by UPIVO (database credentials, auth token secret, cookie security flag, AI/source API keys, public HTTP port, scheduled pipeline flags), stored outside Git locally and synced securely to the server.
- **Target Revision**: The Git reference (branch, tag, or commit SHA; default `main`) being deployed to the server.
- **Application Stack**: The coordinated group of isolated services (public HTTP entry point, web frontend, API, background worker, scheduler, schema migrator, database, cache/broker) plus their persistent data volumes (database data and media files).
- **Deployment Run Report**: The console output produced by a deployment invocation showing preflight checks, target revision, rollout progress, health check results, and the reachable public URL.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A developer can go from a fresh server directory (without pre-installed container runtime) to a publicly reachable, verified UPIVO instance using a single command in under 10 minutes, with zero manual SSH commands executed by hand.
- **SC-002**: Subsequent code updates to an already provisioned server complete in under 3 minutes via the same single command with zero loss of existing database records or stored media files.
- **SC-003**: 100% of neighboring services on the shared server (existing ports `22`, `443`, `25565`, `24454` and their processes) remain continuously active and unmodified before, during, and after deployment.
- **SC-004**: 100% of required security invariants hold after deployment: zero secrets committed to Git, `0600` permissions on the server environment file, zero public exposure of database/cache/raw API ports, and non-root execution of backend application processes.
- **SC-005**: End-to-end user verification through the single public URL (`http://<server-ip>:<port>`) succeeds for loading the web interface, registering/logging in with session cookies, and reading API-backed data without browser console or permission errors.
- **SC-006**: Invalid configurations (missing secrets, weak auth secret, or port conflict) are detected and rejected in under 15 seconds before mutating running services.

## Assumptions

- The target server is Ubuntu 24.04 LTS with SSH key access already configured on the developer's workstation, at least 4 GB of available RAM, at least 10 GB of free disk space, and direct outbound internet connectivity to GitHub and external APIs.
- No custom domain name is attached in v1; users access the application via `http://<server-ip>:<HTTP_PORT>` (default `8080`). Supporting a custom domain with automatic HTTPS later is expected to be a configuration change rather than a redesign.
- Automated CI/CD deployment via GitHub Actions is explicitly out of scope for v1; deployments are triggered manually by a developer running the single command.
- Automated off-server database backups and high-availability multi-node scaling are out of scope for v1, though persistent volumes remain intact across redeploys and container restarts.
- Automated unit tests for the deployment tooling validate local preflight/validation/argument-parsing behavior without requiring live SSH connections to the production VPS.
