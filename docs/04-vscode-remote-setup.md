# 4. Set up VS Code + Claude Code against the server

This sets up a workflow where VS Code runs on your laptop, but actually
edits/runs everything on the server (the container from step 1) over SSH --
so an AI coding assistant working through it has direct access to the real
Odoo install, logs, and database, not just local files.

## 4.1 Install VS Code

Download from <https://code.visualstudio.com/> for your OS and install
normally.

## 4.2 Install the Remote - SSH extension

In VS Code: open the Extensions view (`Ctrl+Shift+X` / `Cmd+Shift+X`),
search for **"Remote - SSH"** (publisher: Microsoft), install it.

## 4.3 Set up key-based SSH access to the server

You should already have an SSH key pair from
[step 1](01-proxmox-lxc-setup.md). On your **local machine** (not the
server), add an entry to `~/.ssh/config`:

```
Host odoo-server
    HostName <container-ip-or-hostname>
    User root
    IdentityFile ~/.ssh/id_ed25519
```

Test it from a regular terminal first, before involving VS Code:

```bash
ssh odoo-server
```

**Never use password authentication for this.** The LXC setup script
already disabled it; if you're connecting to a different host that still
allows password SSH login, fix that first
(`PasswordAuthentication no` in `/etc/ssh/sshd_config` on the server, then
`systemctl restart ssh`). Key-based auth means there is no password to
leak, type into a chat, or accidentally commit anywhere.

## 4.4 Connect VS Code to the server

In VS Code: `Ctrl+Shift+P` / `Cmd+Shift+P` → **"Remote-SSH: Connect to
Host..."** → select `odoo-server` (the entry you just added) → wait for the
remote VS Code server component to install on the target → **File → Open
Folder** and open e.g. `/root/odoo-v11-to-v18-migration-toolkit` or
wherever you put this toolkit on the server.

The integrated terminal (`` Ctrl+` ``) now runs commands **on the server**,
not your laptop.

## 4.5 Install Claude Code

In the **remote** integrated terminal (i.e. after connecting, so this runs
on the server):

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Then in VS Code's Extensions view, search **"Claude Code"** (publisher:
Anthropic) and install it. Because you're connected via Remote-SSH, VS Code
installs it onto the **remote** side automatically -- you'll see it appear
under the "Remote" section of the Extensions view.

Run `claude` in the terminal once to authenticate (follow the login
prompt). Authentication is stored locally on the server under your user's
home directory -- it's tied to your Anthropic account, not something you
need to put in any project file.

## 4.6 Credential hygiene checklist

- SSH: key-based only, private key never leaves your laptop, never
  committed to any repo.
- Odoo/database credentials for the migration scripts: live only in
  `migration/config.ini`, which is gitignored (see
  [`migration/README.md`](../migration/README.md)) -- never typed into a
  chat session, commit message, or this documentation.
- Claude Code's own auth: local to the server/account, not part of any
  project file.
- If you ever need to share a config for someone else to reuse, share the
  `.example` template, not the real file.
