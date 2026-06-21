#!/bin/bash
# Run this ON THE PROXMOX VE HOST (not inside any container).
#
# Creates an unprivileged Ubuntu LXC container and sets up SSH key-only
# access, so you have a clean target to install Odoo into.
#
# Usage:
#   Edit the variables below (or override via environment, e.g.
#   CTID=125 HOSTNAME=odoo-test ./create-lxc.sh), then run as root:
#     ./create-lxc.sh
#
# Requires: a Proxmox VE host with internet access to download the
# container template, and a local SSH public key to install for root.

set -euo pipefail

# ---- Configuration -- override any of these via environment variables ----
CTID="${CTID:-124}"                                  # Container ID (must be free)
HOSTNAME="${HOSTNAME:-odoo18}"                        # Container hostname
TEMPLATE_NAME="${TEMPLATE_NAME:-ubuntu-24.04-standard_24.04-2_amd64.tar.zst}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"         # Storage holding the template
ROOTFS_STORAGE="${ROOTFS_STORAGE:-local-lvm}"         # Storage for the container disk
DISK_SIZE_GB="${DISK_SIZE_GB:-20}"
MEMORY_MB="${MEMORY_MB:-4096}"
SWAP_MB="${SWAP_MB:-512}"
CORES="${CORES:-2}"
BRIDGE="${BRIDGE:-vmbr0}"
NET_CONFIG="${NET_CONFIG:-ip=dhcp}"                   # or e.g. ip=192.168.0.124/24,gw=192.168.0.1
SSH_PUBKEY_FILE="${SSH_PUBKEY_FILE:-$HOME/.ssh/id_ed25519.pub}"
# ----------------------------------------------------------------------------

if [ ! -f "$SSH_PUBKEY_FILE" ]; then
    echo "ERROR: SSH public key not found at $SSH_PUBKEY_FILE" >&2
    echo "Generate one first, e.g.: ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519" >&2
    exit 1
fi

echo "== Updating container template index =="
pveam update

if ! pveam list "$TEMPLATE_STORAGE" | grep -q "$TEMPLATE_NAME"; then
    echo "== Downloading template $TEMPLATE_NAME =="
    pveam download "$TEMPLATE_STORAGE" "$TEMPLATE_NAME"
fi

echo "== Creating container $CTID ($HOSTNAME) =="
pct create "$CTID" "$TEMPLATE_STORAGE:vztmpl/$TEMPLATE_NAME" \
    --hostname "$HOSTNAME" \
    --cores "$CORES" \
    --memory "$MEMORY_MB" \
    --swap "$SWAP_MB" \
    --rootfs "$ROOTFS_STORAGE:$DISK_SIZE_GB" \
    --net0 "name=eth0,bridge=$BRIDGE,$NET_CONFIG" \
    --unprivileged 1 \
    --features nesting=1 \
    --onboot 1

echo "== Starting container =="
pct start "$CTID"

echo "== Waiting for network =="
for i in $(seq 1 30); do
    if pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1; then
        break
    fi
    sleep 2
done

echo "== Installing openssh-server inside the container =="
pct exec "$CTID" -- bash -c "apt-get update -qq && apt-get install -y -qq openssh-server"

echo "== Installing your SSH public key for root (key-only login) =="
pct exec "$CTID" -- mkdir -p /root/.ssh
pct push "$CTID" "$SSH_PUBKEY_FILE" /root/.ssh/authorized_keys
pct exec "$CTID" -- chmod 700 /root/.ssh
pct exec "$CTID" -- chmod 600 /root/.ssh/authorized_keys

echo "== Disabling SSH password login (key-only) =="
pct exec "$CTID" -- sed -i \
    -e 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' \
    -e 's/^#\?PermitRootLogin.*/PermitRootLogin prohibit-password/' \
    /etc/ssh/sshd_config
pct exec "$CTID" -- systemctl enable --now ssh
pct exec "$CTID" -- systemctl restart ssh

CONTAINER_IP=$(pct exec "$CTID" -- hostname -I | awk '{print $1}')

echo
echo "== Done =="
echo "Container $CTID ($HOSTNAME) is running at: $CONTAINER_IP"
echo "Connect with: ssh root@$CONTAINER_IP"
echo
echo "Next: copy install/*.sh into the container and run them to set up Odoo."
echo "  scp -r ../install root@$CONTAINER_IP:/root/"
