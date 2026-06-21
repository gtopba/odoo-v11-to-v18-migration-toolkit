# 1. Create the LXC container on Proxmox VE

Run this whole step **on the Proxmox host itself** (console, or SSH to the
host) -- not inside any container or VM.

## Prerequisites

- A Proxmox VE host with internet access (to download the container
  template and, later, packages inside the container).
- An SSH key pair on the machine you'll administer from. If you don't have
  one yet:
  ```bash
  ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519
  ```
  This generates a private key (`id_ed25519`, **never share or commit
  this**) and a public key (`id_ed25519.pub`, safe to share -- it's what
  gets installed into the container).

## Run it

```bash
git clone https://github.com/<your-username>/odoo-v11-to-v18-migration-toolkit.git
cd odoo-v11-to-v18-migration-toolkit/proxmox
```

Open `create-lxc.sh` and review the variables at the top -- at minimum
decide on a `CTID` (container ID) that isn't already in use on your host,
and check `BRIDGE`/`NET_CONFIG` match your network setup. Defaults assume
DHCP on `vmbr0`.

Then run as root on the Proxmox host:

```bash
CTID=124 HOSTNAME=odoo18 SSH_PUBKEY_FILE=~/.ssh/id_ed25519.pub ./create-lxc.sh
```

This will:
1. Download the Ubuntu 24.04 LXC template (if not already cached).
2. Create an **unprivileged** container with the given resources.
3. Start it and wait for network connectivity.
4. Install `openssh-server` inside it.
5. Install your SSH public key for `root` and switch SSH to **key-only**
   login (password auth disabled).

At the end it prints the container's IP. Confirm you can connect:

```bash
ssh root@<container-ip>
```

If that works, you're done with this step -- continue to
[`02-odoo-install.md`](02-odoo-install.md).

## Notes

- The script is intentionally generic/parameterized. It reflects standard
  Proxmox LXC practice, not a transcript of any specific deployment --
  review the variables for your own environment (storage names, bridge,
  IP scheme) before running.
- Why unprivileged + `nesting=1`: unprivileged containers are the safer
  default; nesting is enabled in case you later want to run anything
  container-aware inside (it's not required for Odoo itself).
- If `pveam list local` doesn't show the Ubuntu 24.04 template, run
  `pveam available | grep ubuntu-24.04` to find the exact current template
  filename and override `TEMPLATE_NAME` accordingly -- Canonical
  periodically republishes templates under a new point-release suffix.
