# Windows offline recovery installer

`recovery-installer` prepares a checked, public-only handoff for a selected
subset of Light, Freeze Protect and Roon. It can optionally include the
read-only gen4-ESP32-28CT display when it is present in the signed bundle.
The output status is `offline_prepared`: it is not an installed or physically
accepted system.

Install the project's `recovery` extra in a Windows Python 3.12 environment,
then keep the downloaded signed bundle, the independently enrolled 32-byte
Ed25519 public key and the new output directory on local storage. Keep the
age passphrase and signing key outside OneDrive; the installer never needs the
signing key. The bundle's own public key is not trusted by itself.

Guided terminal mode:

```powershell
recovery-installer --bundle C:\recovery\downloaded-bundle --trusted-key C:\trust\recovery.pub --output C:\recovery\prepared-light --age C:\tools\age.exe --scratch C:\EncryptedRecoveryScratch
```

The menu shows signed bundle identity, functions and component receipt grades,
then asks for functions and exact replacement target labels/models. Confirm
the review screen before preparation. For selections with private material,
`age` asks for the passphrase in its own terminal. No private archive or
passphrase is copied to the output. When the selection contains private
material, `--scratch` is required: use an existing encrypted local directory
outside OneDrive and the bundle, with access restricted to the current user.
Temporary decrypted bytes stay there and are removed after verification.

Explicit mode uses a JSON file whose top level maps every selected component
ID to exactly `label` and `hardware_model` strings. Use the schema version in
the signed manifest. Replace each example model with its exact signed value.

**Light, schema v1** uses only the Pi target.

```json
{"pi_light":{"label":"replacement-pi","hardware_model":"Pi 4"}}
```

**Light, schema v2** requires two distinct targets. A Pi capture alone
offers only `freeze` and leaves Light incomplete. The signed bundle must
already include the independently captured adapter VM and list `light`.
Adding a target cannot supply a missing component.

```json
{
  "pi_light": {"label": "replacement-pi", "hardware_model": "Pi 4"},
  "camera_adapter_vm": {"label": "replacement-vm", "hardware_model": "Linux VM"}
}
```

Save the applicable object as `targets.json`. The v2 selection includes
private material and requires both the age executable and encrypted scratch.

```powershell
recovery-installer --bundle C:\recovery\downloaded-bundle --trusted-key C:\trust\recovery.pub --output C:\recovery\prepared-light --functions light --targets C:\recovery\targets.json --age C:\tools\age.exe --scratch C:\EncryptedRecoveryScratch
```

Use `--functions freeze,light,roon` for any captured subset and
`--include-gen4` only when the bundle contains that component. The target
model must exactly match its signed source model. The target label is a
proposed name, never proof of the replacement device's identity. Roon
automatically selects both the Bridge and Waveshare Dial.

The new directory contains canonical `plan.json`, a component-specific
`README.md`, and only the selected verified `public/` files. It never
overwrites an existing output or copies `private.age` or receipts. It checks
the complete signed source and receipt set again before publication. An error
leaves the source intact and no published output.

The emitted README gives local-console checkpoints, including DRAIN/OFF and
disconnected loads. This program opens no SSH, serial, Docker, network or
GPIO connection and sends no actuator or playback command. Later restore,
readback and physical acceptance require separately reviewed procedures,
explicit authority and new evidence for each device. A local fixture test
or prepared package is not a second-machine download or live restore drill.
