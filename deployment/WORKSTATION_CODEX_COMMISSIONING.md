# Workstation Codex commissioning

## Activation checkpoint - 2026-10-14

Limited maintenance access v1 was installed from package v2 and independently
verified through a second SSH connection, including rejected command forms.
The original four commands and exactly three maintenance forms are now allowed
for the pinned migration; no general shell or sudo access is granted.
[Activation evidence](../docs/evidence/2026-10-14-maintenance-access.md)
records the backup, temporary connection failures and subsequent successful
Hub-readiness recovery. Original failed migration receipts remain historical.
Earlier pending-activation wording below describes the pre-installation stage.


Weather/playlist candidate procedure: [weather operations](../docs/operations/weather-assisted-shower.md) and [exact repository validation](../docs/evidence/2026-10-03-weather-plan-validation.md). Existing physical/SSH gates remain mandatory. Later candidate staging keeps manual_timed and weather disabled; back up the matching SQLite weather-identity sentinel with its database when present. These source changes do not authorize deployment, timed commands, 24 V connection or flash.

This guide defines the workstation-led commissioning route. Use only the
dedicated `freezeprotect-commission` account for remote access.
`freezeprotect` remains the non-login service identity; it owns the Hub's
state and environment and must never be used for SSH. Do not configure an
automation runner or use a privileged remote login. The 24 V valve supply
remains disconnected until Danijel explicitly approves the physical test in
the current session. Keep Pi SSH private-LAN-only; do not expose it publicly.
The bootstrap allows the commissioning account only from the trusted
workstation LAN `192.168.111.0/24` and Pi LAN `192.168.114.0/24`;
do not add a router port-forward for TCP 22.

## Planned limited maintenance access - documentation decision, 2026-10-14

**Status: original documentation decision; limited implementation prepared,
activation pending.** Danijel first requested documentation only and subsequently
asked Codex to carry out the setup. The scoped implementation is described in
[maintenance access v1](maintenance-access/README.md): fixed diagnostics and the
pinned paired-GPIO migration, with no general install or restart interface.
This is not a Pi installation receipt; current remote permissions remain the
original four commands until verified activation. The broader intended route
below remains design guidance for later separately reviewed extensions.

The intended workflow lets Codex collect diagnostics and carry out an already
authorized maintenance task directly from the workstation, reducing operator
copy/paste. A separately reviewed implementation and activation is required.
Until then, the existing four exact helper subcommands remain the complete
remote allowlist: `inventory`, `status`, `diagnose-pair-gpio`, and `drain`.
Other installation and recovery steps still use the trusted local console.

Pi operator instructions: [limited maintenance access](PI_MAINTENANCE_ACCESS.md).
The guide separates currently executable read-only checks from the planned
activation procedure.

The future maintenance interface should provide these bounded operations:

- Read predefined service status, artifact identities and sanitized diagnostics.
  Return useful failure codes without credentials, environment contents or
  unrestricted journal output.
- Back up and install an explicitly selected, reviewed package after verifying
  its expected hash, target device, installed baseline and required idle state.
  Preserve unrelated configuration and record the backup and result.
- Restart only the named services required by that authorized installation or
  recovery procedure, then verify readiness and the required GPIO state.

Use the dedicated key and forced-command dispatcher over the private LAN.
Define exact operations, validated arguments and permitted paths before
activation; do not provide an arbitrary shell, arbitrary sudo, arbitrary file
access, port forwarding or direct device-group membership. Retain host-key
verification and secret handling. A failed operation must leave a diagnostic
receipt and stop for assessment; it must not trigger a blind retry or rollback.

Physical approval remains separate. Maintenance must respect the procedure's
load-disconnection and DRAIN/light-OFF gates; it must not silently re-enable
weather AUTO or resume an actuator action after restart. Valve SUPPLY, a timed
shower, lamp activation, reconnecting the 24 V valve supply or lamp mains, and
physical acceptance tests retain their explicit authorization gates. A GPIO
readback still does not prove the physical valve or lamp state.

Before this route is used, its separate implementation task must verify allowed
and rejected commands, backup/recovery behavior and a second restricted login,
and record exactly which version and permissions were activated. Update
[`AGENTS.md`](../AGENTS.md), the
[local Codex prompt](workstation-codex/CODEX_COMMISSIONING_PROMPT.md) and the
[project state register](../docs/PROJECT_STATE.md) against that activation
receipt. This documentation change alone does not satisfy those requirements.

## 1. Windows workstation prerequisites

Install Codex CLI, Git, OpenSSH client and PlatformIO Core on the Windows
workstation. This deployment's DietPi host is `192.168.114.192` on the private
LAN. Do not expose port 22 through the router.

The following procedure requires the OpenSSH service already verified on port
22. First try the normal connection without changing `known_hosts`:

```powershell
ssh root@192.168.114.192
```

On first contact, `The authenticity of host ... can't be established` is a
trust gate, not an authentication failure. Do not use `StrictHostKeyChecking=no`
or `accept-new`. At the trusted local console, obtain the Pi's ED25519 host-key
fingerprint:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

Compare the complete fingerprint with the PowerShell prompt. Only after an
exact match may the operator accept it interactively. Record the verified
fingerprint in the commissioning evidence without copying any private key.

Only after a changed-host-key error, compare the replacement fingerprint
through a trusted existing session or trusted local console. Do not accept the
replacement key merely because SSH prompted for it. After the fingerprint
matches, run this in PowerShell and reconnect:

```powershell
ssh-keygen -R 192.168.114.192
ssh root@192.168.114.192
```

Keep this root SSH session open throughout the bootstrap. It is the recovery
session; do not stop, restart, mask, or close it while a new commissioning key
is being tested.

## 2. Pi bootstrap over OpenSSH

From the root SSH session on the Windows workstation (or a local console if
available), first create and preserve the non-login
`freezeprotect` service account from
[`COMMISSIONING.md` step 1](COMMISSIONING.md#1-make-the-pi-service-files).
It has home `/var/lib/rpi-freeze-protect` and an `nologin` shell. Bootstrap
refuses to convert or migrate it: that account owns service state and receives
the Hub's environment tokens.

Before bootstrap, ensure the DietPi `nodered` account and paired-GPIO service
prerequisites from [`COMMISSIONING.md` step 2](COMMISSIONING.md#2-bind-node-red-to-loopback-then-add-the-bridge)
exist. Bootstrap fails closed if it cannot validate `nodered`, because the
commissioning identity must be proven distinct from the actuator identity.

Bootstrap creates a separate `freezeprotect-commission` login with home
`/home/freezeprotect-commission`, non-interactive POSIX shell `/bin/sh`, and
only its own dedicated primary group. Its numeric UID and GID must differ from both `freezeprotect`
and `nodered`; it never receives `gpio`, `dialout`, `nodered`, service-data
ownership, service environment files, or a service unit. If either existing
account does not match that profile, bootstrap removes the standard legacy
commissioning grants and does not restore commissioning access. The
administrator's root OpenSSH session remains available. Remediate the reported
account state as root; do not delete service data.

Copy a reviewed, trusted repository revision to `/opt/rpi-freez-protect`.
Keep deployment assets and service execution paths root-owned and not writable
by `freezeprotect`; never recursively hand over the entire checkout. Bootstrap
copies the standard-library-only GPIO client to the root-owned
`/usr/local/lib/freeze-protect-commission/paired_gpio_client.py`, invoked by
`/usr/bin/python3 -I`, not from the checkout. Its directory, the outer helper,
and their ancestors must remain root-controlled and non-user-writable.
Updates to either installed artifact are root-controlled deployment work only.

Bootstrap makes the commissioning home root-owned `0750`, `.ssh` root-owned
`0710`, and `authorized_keys` root-owned `0640`, using the commissioning
account's primary group. It installs a key-only `sshd` policy for this user,
disables password/interactive authentication, forwarding and TTYs, and forces
every SSH request through a root-owned dispatcher. The dispatcher allows only
the four documented helper commands; it never opens a remote shell or permits
access to local-only Node-RED. On an upgrade bootstrap first verifies the
root-controlled legacy grant paths and removes their old key and sudo grant.
It then validates the commissioning identity before signalling its UID and
terminates its processes. A temporary `DenyUsers` quarantine follows, then
cleanup and recheck of user-service/cron/at state, then activation of the
final restricted policy. This prevents a failed cleanup or policy validation
from leaving an old key or deferred user service usable.

DietPi must provide `crontab`, `atq`, `atrm`, and `awk` for this cleanup and
recheck; bootstrap treats any missing or unreadable deferred-job tooling as
unsafe and does not restore commissioning access. If a later validation fails,
the commissioning key and sudo grant remain absent; once quarantine is
active, it remains in force. The root SSH recovery session stays available.

Keep firmware/build work separate: the workstation clone is writable. The
commissioning account must never read `include/secrets.h` or run a Pi-side
firmware build because the display token is able to request a timed shower.
If the USB cable is physically attached to the Pi, the upload is a
trusted-local-console-only task described below. Do not make the home,
deployment scripts, service virtual environment, or privileged execution paths
writable to enable builds.

In a second PowerShell window, create a dedicated commissioning key once and
copy only its public half to the root-controlled Pi path:

```powershell
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\freezeprotect_commission" -C "freezeprotect-commission"
scp "$env:USERPROFILE\.ssh\freezeprotect_commission.pub" root@192.168.114.192:/root/.ssh/freezeprotect-commission-workstation.pub
ssh root@192.168.114.192 'chown root:root /root/.ssh/freezeprotect-commission-workstation.pub && chmod 0600 /root/.ssh/freezeprotect-commission-workstation.pub'
```

Return to the still-open root SSH session and run this one command. The public
key must be a root-owned regular file in `/root/.ssh`; do not use `/tmp` or a
symlink.

```bash
/opt/rpi-freez-protect/deployment/workstation-codex/bootstrap-freezeprotect-access.sh \
  /root/.ssh/freezeprotect-commission-workstation.pub
```

Without closing the root SSH session, use the second PowerShell window to
verify the restricted account and helper over the private LAN:

```powershell
ssh -i "$env:USERPROFILE\.ssh\freezeprotect_commission" -o BatchMode=yes freezeprotect-commission@192.168.114.192 sudo -n /usr/local/sbin/freeze-protect-commission inventory
```

Only after that succeeds should later hardening of root SSH access be planned
as a separate change. Keep the root session available for the remaining
software-only preflight, and remove the temporary public-key file from
`/root/.ssh` only after the restricted account has been rechecked.

## 3. Local Codex handoff

The preferred controller is Codex in the ChatGPT desktop app on the Windows
workstation. Sign in to the same ChatGPT account and workspace, select Codex,
choose `This computer`, and open the workstation clone's repository root. Do
not connect the app directly to the Pi. Do not install Codex on the Pi. The
local Codex process uses the workstation's Git checkout, OpenSSH client, and
commissioning key; the Pi continues to expose only the restricted
`freezeprotect-commission` command boundary.

Codex automatically loads the repository-root [`AGENTS.md`](../AGENTS.md) at
the start of a new run. It directs Codex to this guide and the focused
[`workstation-codex/CODEX_COMMISSIONING_PROMPT.md`](workstation-codex/CODEX_COMMISSIONING_PROMPT.md),
so copying the prompt into every session is no longer required. Restart the
Codex session after changing instruction files because instruction discovery
occurs at session start.

Before any network action in the desktop app, ask Codex to summarize the active
repository instructions without accessing the network or Pi. The summary must
include the 24 V stop gate, prohibition on SUPPLY, dedicated commissioning
identity, first-contact host-key verification, and prohibition on installing
Codex on the Pi. If any item is absent, stop and restart Codex from the
repository root rather than proceeding with partial instructions.

The standalone Codex CLI remains a supported fallback. Start it from the
repository root, then verify instruction discovery before any network action:

```powershell
Set-Location 'C:\Users\danik\Projects\rpi-freez-protect'
codex --ask-for-approval never "Summarize the active repository instructions; do not access the network or Pi."
```

Apply the same summary gate to the CLI response before proceeding.

## 4. Staged acceptance

### Mandatory deployment and cutover prerequisites

Keep the 24 V valve supply disconnected. The trusted-console operator performs
the service installation/restarts, environment configuration, Node-RED edits,
and deployment preflight from
[`COMMISSIONING.md` steps 1–4](COMMISSIONING.md#1-make-the-pi-service-files).
Those actions are outside the remote account's four-command sudo allowlist;
local Codex must hand them off, not widen the allowlist or use arbitrary sudo.
Do not copy secrets into the Codex session or its logs.

Before acceptance or any timed-shower request, record all these gates:

1. Export the legacy relay flow to a rollback file outside the active flow set.
   Disable its tab containing individual GPIO 26/20 outputs and old `/trigger`
   routes before deploying the constrained paired bridge. Do not run both flows.
2. At the trusted console, run the mandatory
   [deployed-flow preflight in step 2](COMMISSIONING.md#2-bind-node-red-to-loopback-then-add-the-bridge)
   against `/mnt/dietpi_userdata/node-red/flows.json`, not just repository JSON.
   Require `Preflight passed` and exit zero: enabled legacy GPIO 26/20 or
   `/trigger` paths, and missing/duplicate bridge routes block cutover.
3. Verify `node-red.service`, the paired GPIO daemon and Hub are active; Node-RED
   is loopback-only and the old `nodered.service` is not active. Confirm startup
   `DRAIN` and BCM 26 and 20 each report output/high (`op` and `hi`) after restart.
   For a cutover explicitly staged in `manual_timed`, require `MANUAL_DRAIN` / `manual_idle`,
   command `DRAIN` and zero remaining seconds. The bridge must no longer be in
   its unverified startup/503 state. No firmware or physical test substitutes
   for these startup checks. Confirm the selected mode independently. A
   `weather_assisted` hold for `cold_forecast` can clear automatically and
   cannot substitute for a persistent operator STOP. Follow the
   [weather procedure](../docs/operations/weather-assisted-shower.md)
   before considering any mode-specific acceptance.

Stop on any failed preflight, service result, receipt, or GPIO readback. Keep
24 V disconnected and the requested state at `DRAIN`; a failed readback is not
proof that physical DRAIN was achieved. Have the trusted-console operator
investigate before continuing; do not retry `SUPPLY` or enable legacy routes.

Run these fixed Pi-helper checks in this exact order from PowerShell. Always
name the dedicated key; do not rely on whichever identity the SSH agent offers:

```powershell
ssh -i "$env:USERPROFILE\.ssh\freezeprotect_commission" -o BatchMode=yes freezeprotect-commission@<Pi-LAN-IP> sudo -n /usr/local/sbin/freeze-protect-commission inventory
ssh -i "$env:USERPROFILE\.ssh\freezeprotect_commission" -o BatchMode=yes freezeprotect-commission@<Pi-LAN-IP> sudo -n /usr/local/sbin/freeze-protect-commission status
ssh -i "$env:USERPROFILE\.ssh\freezeprotect_commission" -o BatchMode=yes freezeprotect-commission@<Pi-LAN-IP> sudo -n /usr/local/sbin/freeze-protect-commission diagnose-pair-gpio
ssh -i "$env:USERPROFILE\.ssh\freezeprotect_commission" -o BatchMode=yes freezeprotect-commission@<Pi-LAN-IP> sudo -n /usr/local/sbin/freeze-protect-commission drain
```

`diagnose-pair-gpio` is read-only and fixed to
`freeze-protect-pair-gpio.service`. It reports bounded systemd state, the
validated main-process identity, and metadata plus SHA-256 for three fixed
installed artifacts. It deliberately omits journal messages because arbitrary
service output cannot be proven free of credentials. It accepts no additional
arguments and does not restart services or read or write GPIO.

The Pi helper deliberately has no `usb`, firmware or provisioning command. The
active Waveshare dial is built and configured from the separate `roon-knob`
repository on the workstation. Follow
[`DISPLAY_COMMISSIONING.md`](DISPLAY_COMMISSIONING.md) for the exact revision,
credential rotation, Roon-only acceptance and the separately approved 24 V
disconnected GPIO test. Do not copy the display token into this repository,
Codex prompts, logs or screenshots.

The former CrowPanel on workstation port `COM6` is retired from this
installation. Its USB identity, recovery and flash procedure is retained only in
[`CROWPANEL_COMMISSIONING.md`](CROWPANEL_COMMISSIONING.md). Do not provision it
with the rotated display token or use it as a current acceptance gate.

### Final physical test — blocked until explicit current-session approval

Stop and ask Danijel. This guide does not grant approval to connect 24 V or
exercise valves. Only after Danijel explicitly approves the physical test in
the current conversation, and all previous gates pass, may the trusted-console
operator follow [the water-isolated test](COMMISSIONING.md#5-connect-and-test-the-valves-with-water-isolated).
First isolate water, confirm the safe physical `Tuš` to `Izpust` path, and
confirm the supply label/rating and wiring are ready. The controlled approved
sequence is one minute `SUPPLY` through the authenticated paired control path,
then immediate `DRAIN`; observe both valves together and record the actual
plumbing paths plus both output/high readbacks. No `SUPPLY` helper or additional
sudo permission is introduced. Any failed receipt/readback stops the test:
request DRAIN, have the local operator safely disconnect valve power, and
investigate without repeating SUPPLY or assuming safe physical position.
PT100/MAX31865 commissioning is a separate requirement for `automatic` mode and
must pass before `sensor_commissioned` can be enabled. DS18B20 is rollback code
only.

## GPIO21 diagnostic update activated — 2026-10-15

The reviewed status-only extension was installed by the operator and verified
through a separate restricted SSH connection; additional arguments were rejected. It adds sanitized historical bench evidence to the existing exact
maintenance status command. No new SSH command, path argument, permission, device
access, service restart or actuation is introduced. Do not invoke prepare/install
for this update. The new field is available through the existing status command. The separate
root-console updater is already applied; do not rerun it.

[Operator instructions](maintenance-access/LIGHT_BENCH_DIAGNOSTICS.md).

## Controller diagnostics extension prepared — 2026-10-18

At the owner's request to remove repeated diagnostic copy/paste, a bounded
status-only extension is prepared in
[controller diagnostics](maintenance-access/CONTROLLER_DIAGNOSTICS.md).
After verified root-console installation and a second restricted SSH check,
the existing maintenance `status` command may return the fixed controller
status/history fields and categorized journal described there. No new command
form, arbitrary shell/sudo, installation, restart or actuator authority is added.
Activation remains pending; preparation alone does not change Pi permissions.

## Activation verified — 2026-10-18

Owner reported installation complete. Two separate restricted SSH status requests
succeeded and returned diagnostic_version1 and the exact candidate helper hash
dd390a553688b1dc208d2f871e5b3fd17d7cf5ef8cff272f23ac055bc0691a92.
The form `status extra` was independently rejected by the forced dispatcher.
Controller diagnostics are now available through the existing status command.
No shell, generic deployment/restart or actuator authority was added.
This supersedes pending-activation wording in the preparation record.
