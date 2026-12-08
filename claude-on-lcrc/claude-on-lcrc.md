# Running Claude Code on LCRC Bebop via argo-shim

This guide walks through setting up `argo-shim` on LCRC Bebop so you can use Claude Code (CLI and the VS Code plugin) through Argonne GCE resources. Sections 1–6 cover the **login-node** workflow. The login node is both where you verify the bridge and where you run Claude to submit and manage batch jobs (see §6), since scheduler commands only work from a login node. Section 7 then extends the setup to a **compute node**, where you'll do heavy interactive analysis.

## Summary
- You will set up two tmux sessions (these are persistent sessions that will run on a bebop login node).
- Then, whenever you need to invoke Claude to do analysis on a compute node, you'll submit a job to grab a dis condo node and ssh into that via VSCode's Remote capability.
- Run Claude on a **login node** when you want it to submit and manage batch jobs (`qsub` / `qstat` / `qdel` work from login nodes but not from inside a compute-node job), and on a **compute node** for heavy interactive analysis.

## Prerequisites

- A GCE account. See: <https://help.cels.anl.gov/docs/linux/gce-accounts/>
  - You may need to wait a few minutes to make sure your home directory on GCE is setup before continuing
- An SSH key on LCRC for accessing Argonne GCE resources. See: <https://help.cels.anl.gov/docs/linux/ssh/>
  - Add SSH public key to your accounts.cels.anl.gov profile
  - Test access to GCE from Bebop or your local machine before continuing: `ssh -J <your argonne username>@logins.cels.anl.gov <your argonne username>@homes.cels.anl.gov`
- SSH access to Bebop.

## 1. SSH to Bebop

E.g.,
```bash
ssh bebop.lcrc.anl.gov
```

**Note the specific login node you land on** (e.g., `beboplogin5.lcrc.anl.gov`) — you'll need it later, since `argo-shim` runs on a single login node.

## 2. Create a Python venv with argo-shim

```bash
module load python              # loads python-3.11.9
python -m venv argovenv         # create venv with the loaded python
source argovenv/bin/activate    # activate it
pip install argo-shim           # use `pip install -U argo-shim` to update
```

Each subsequent shell that needs `argo-shim` must re-activate the venv:

```bash
source argovenv/bin/activate
```

## 3. Start argo-shim in a tmux session

A tmux session keeps `argo-shim` running after you disconnect.

**Scripted (recommended).** [`start-argo-shim.sh`](start-argo-shim.sh) does all of the manual steps below in one go: it creates the `argo-shim` tmux session, activates the venv, loads your SSH key into an agent (prompting for the passphrase), and starts `argo-shim`, attaching you to the session so you can approve the Duo push.

```bash
/lcrc/project/EMEWS/bebop_setup_kit/claude-on-lcrc/start-argo-shim.sh
```

Re-running it just reattaches, it will not start a second shim.

If you already know you want the compute-node workflow too, `--all` starts both this session and the Section 7 tunnel in one pass, asking for your key passphrase once and Duo once:

```bash
/lcrc/project/EMEWS/bebop_setup_kit/claude-on-lcrc/start-argo-shim.sh --all
```

**Manual equivalent**, if you prefer to run the steps yourself:

```bash
tmux new -s argo-shim                 # new session named "argo-shim"
source argovenv/bin/activate          # make argo-shim visible

# Add your SSH key to the agent before invoking argo-shim
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519             # default name from the CELS docs works

argo-shim                              # start it
```

`argo-shim` will create an SSH tunnel to the CELS hosts and prompt for Duo two-factor authentication. Approve the push, then wait for `✅ All health checks passed`.

> **Ports are per-user.** `argo-shim` derives its ports from your username (different for every user) and prints them at startup, e.g. `Derived port <N> from username` (the shim port) and a `Creating SSH tunnel on port ...` line. You don't need to record these: the Section 7 script derives them for you. You'd only need `<N>` if you start the tunnel by hand (see Section 7).

![argo-shim health-check output in tmux](images/argo-shim-health-check.png)

Detach from tmux:

```
Ctrl-b d
```


`argo-shim` keeps running on that login node. You can now log off Bebop.

### Reattaching to the tmux session later

When you SSH back to the **same login node** (e.g., `ssh b5` if `argo-shim` is on `beboplogin5`), you can list and reattach to your session:

```bash
tmux ls                # list sessions, e.g. "argo-shim: 1 windows ..."
tmux a -t argo-shim    # reattach by name
```

If you forgot which login node hosts the session, check each `bN` host with `tmux ls` — the session lives on the node where you started it.

### Scrolling the tmux output with the keyboard

To scroll back through the `argo-shim` output (e.g., to inspect earlier requests):

1. Enter copy/scroll mode: `Ctrl-b` then `[`
2. Use the arrow keys, `PageUp` / `PageDown`, etc. to move through the scrollback.
3. Press `q` (or `Enter`) to exit copy mode and return to the shell prompt.

## 4. Configure SSH to target the specific login node

Add entries to your local `~/.ssh/config` so you can reach the exact login node where `argo-shim` is running. Bebop is reached through the CELS gateway (`logins.cels.anl.gov`), so every entry below jumps through a `login-gce` host that you also define here.

**Top of the file — shared connection multiplexing:**

Put these lines near the top of `~/.ssh/config`, before any `Host` blocks, so they apply to every connection:

```sshconfig
IgnoreUnknown UseKeychain
ControlPath ~/.ssh/.control_channels/%h:%p:%r
```

`UseKeychain yes` (used in the entries below) is a macOS feature that stores your key passphrase in the login Keychain. It is not a valid keyword on non-macOS OpenSSH, where older builds will error out on it. `IgnoreUnknown UseKeychain` makes SSH silently skip the keyword when it is not recognized, so the same config works on both macOS and Linux. On macOS it takes effect as usual; on Linux it is ignored.

Create the directory once so SSH has somewhere to put the control sockets:

```bash
mkdir -p ~/.ssh/.control_channels
```

With multiplexing, the first connection you open from your machine through the gateway authenticates normally and leaves a master socket behind. Later connections from your machine reuse that socket: a second terminal, an `scp` or `rsync`, a VSCode Remote-SSH window. You authenticate once, and those additional sessions attach without prompting again.

**The gateway jump host (`login-gce`):**

This is the host every Bebop entry jumps through with `ProxyJump login-gce`. `ControlMaster auto` plus `ControlPersist yes` keep the authenticated master alive in the background after your first login.

```sshconfig
Host login-gce
    HostName logins.cels.anl.gov
    User <your-username>
    IdentityFile ~/.ssh/<your-gce-private-key>
    ControlMaster auto
    ControlPersist yes
    LogLevel FATAL
    UseKeychain yes
```

**Generic Bebop entry:**

```sshconfig
Host bebop.lcrc.anl.gov b
    HostName bebop.lcrc.anl.gov
    ProxyJump login-gce
    User <your-username>
    IdentityFile ~/.ssh/<your-lcrc-private-key>
    ForwardX11Trusted yes
    UseKeychain yes
```

**Specific login node entry (e.g., `beboplogin1`):**

```sshconfig
Host b1
    HostName beboplogin1.lcrc.anl.gov
    ProxyJump login-gce
    User <your-username>
    IdentityFile ~/.ssh/<your-lcrc-private-key>
    ForwardX11Trusted yes
    UseKeychain yes
```

Add an analogous entry for whichever login node hosts your `argo-shim` session.

Connect with:

```bash
ssh b1
```

## 5. Install Claude Code on Bebop

On the login node:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Try it from a fresh directory:

```bash
mkdir t1
cd t1
claude         # should NOT prompt you to log into Anthropic
```

## 6. Use the VS Code Claude plugin against Bebop

1. In VS Code, open the **Remote Explorer** sidebar and connect to the host where `argo-shim` is running (e.g., `b5` in the example below).

   ![VS Code Remote Explorer showing SSH hosts with b5 connected](images/vscode-remote-explorer.png)

2. Find the Claude plugin in the Extensions sidebar — it will prompt you to install it on the remote server (separate from your local Claude plugin).
3. Use **Open Folder** to navigate to your project on Bebop.

   ![VS Code File menu with Open Folder highlighted](images/vscode-open-folder.png)

4. Open any file, then click the orange Claude star icon in the editor toolbar (top-right of the open file) to launch the plugin.

   ![Claude star icon in the VS Code editor toolbar](images/vscode-claude-star-icon.png)

### Login-node use case: let Claude submit and manage batch jobs

Running Claude on the login node is not only for verifying the bridge. It is also the place to let Claude drive the **PBS batch workflow**, because Bebop's scheduler commands (`qsub`, `qstat`, `qdel`) work from a login node but **not** from inside a compute-node job. From a login-node Claude session you can have it:

- write and edit `.qsub` / job scripts,
- submit jobs with `qsub` and monitor them with `qstat -u $USER`,
- inspect job output (`.o` / `.e` files) and iterate, or cancel with `qdel`.

The two workflows are complementary: use a **login-node** session when you want Claude to orchestrate HPC jobs, and a **compute-node** session (Section 7) for heavy interactive analysis. Job submission and monitoring are lightweight, so this is an appropriate use of the shared login nodes.

## 7. Use Claude Code on a compute node

To run Claude Code on a Bebop **compute node** (e.g., for heavier workloads), chain through the `argo-shim` instance on a login node using its tunnel mode.

### Prerequisite: start a tunneled argo-shim on the login node

In addition to the regular `argo-shim` from Section 3, start a **second** tmux session on the same login node for the tunneled instance. The easiest way is the same script with `--tunnel`, which creates the `argo-shim-tunnel` session and derives the tunnel port for you (`shim_port + 1`):

```bash
/lcrc/project/EMEWS/bebop_setup_kit/claude-on-lcrc/start-argo-shim.sh --tunnel
```

Approve the Duo push, wait for `Tunnel created on port <PORT>`, then detach with `Ctrl-b d`.

If the Section 3 shim is already running in the same login session, this second one reuses the authentication it established and comes up without a fresh Duo prompt. That is what lets `start-argo-shim.sh --all` bring up both sessions with a single approval. It starts them in sequence for exactly this reason, since two shims authenticating at once can each raise their own Duo prompt.

**Manual equivalent**, if you prefer. `argo-shim` derives the shim port but *not* the tunnel port, so pass `--tunnel-port` explicitly as the `Derived port <N>` value plus one (the same port the compute-node job computes, so the two ends meet):

```bash
tmux new -s argo-shim-tunnel
source argovenv/bin/activate
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519
argo-shim --tunnel --tunnel-port <N+1>
```

Detach with `Ctrl-b d`.

### Get a compute node running argo-shim

Use the submit script in [`agent-bits/`](../agent-bits/) to request a DIS condo compute node, load the environment, and launch `argo-shim` on it pointed back at your login-node tunnel. From any Bebop login node (it does not need to be the one running `argo-shim`), pass the login node that hosts your tunnel as the argument:

```bash
ssh b
/lcrc/project/EMEWS/bebop_setup_kit/agent-bits/submit-argo-shim.sh beboplogin5.lcrc.anl.gov
```

The script submits the batch job, waits for it to start, and prints the compute node it landed on:

```
argo-shim node: dis-00NN
```

**Note that hostname** — you'll need it for the SSH config below (it's also written to `~/argo-shim-node.txt`). The script derives the same ports the login-node tunnel uses, so the two ends connect automatically — there are no port numbers to set by hand on the compute side. If you've cloned your own copy of the repository you can adjust the account/queue/walltime in [`agent-bits/argo-shim.qsub`](../agent-bits/argo-shim.qsub) if your allocation differs.

### Add SSH config entries for the compute node

The DIS nodes accept only hostbased authentication from the Bebop login nodes. They reject SSH keys, so a `ProxyJump` entry that authenticates to the compute node from your laptop fails with `Permission denied (publickey,hostbased)`. Instead, log in to Bebop and run `ssh dis-00NN` there with `RemoteCommand`.

On your **local** machine, add two entries (replace `dis-00NN` with the hostname the submit script printed). `bcn` is for terminal logins and `bcn-vscode` is for VS Code:

```sshconfig
Host bcn
    HostName bebop.lcrc.anl.gov
    ProxyJump login-gce
    User <your-username>
    IdentityFile ~/.ssh/<your-lcrc-private-key>
    ForwardX11Trusted yes
    UseKeychain yes
    RequestTTY yes
    RemoteCommand ssh -Y dis-00NN

Host bcn-vscode
    HostName beboplogin1.lcrc.anl.gov
    ProxyJump login-gce
    User <your-username>
    IdentityFile ~/.ssh/<your-lcrc-private-key>
    UseKeychain yes
    RequestTTY yes
    RemoteCommand ssh -o ExitOnForwardFailure=yes -L <port>:localhost:<port> dis-00NN
```

`ssh bcn` now takes you through Bebop (with Duo) to a shell on the compute node. Because of the `RemoteCommand`, `scp` and `rsync` do not work with these aliases. Use `b` for file transfers instead, since your home directory is shared between the login and compute nodes.

The `bcn-vscode` entry needs the extra port forward because the VS Code server runs on the compute node, while VS Code's own tunnel ends on the Bebop login node. Pinning the server to a fixed `<port>` and forwarding that port from the login node to the compute node connects the two. Pick any unused high port (for example, a number between 20000 and 60000). Choose your own number rather than copying a colleague's, since the port is opened on a shared login node.

`bcn-vscode` names a specific login node (`beboplogin1` here) instead of the round-robin `bebop.lcrc.anl.gov`. The forwarded port then always opens on the same login node, so you know where to go if you need to clean it up (see below). Using the login node that hosts your `argo-shim` session keeps everything in one place.

### Configure VS Code for RemoteCommand

Remote-SSH ignores `RemoteCommand` by default. Add these to your local VS Code `settings.json`, using the same `<port>` as above:

```json
"remote.SSH.enableRemoteCommand": true,
"remote.SSH.useLocalServer": true,
"remote.SSH.serverPickPortsFromRange": { "bcn-vscode": "<port>-<port>" }
```

### Connect from VS Code

In VS Code's Remote Explorer, connect to `bcn-vscode`. Then follow the same Open Folder + Claude star icon steps from Section 6. In the Remote-SSH output log, a successful connection shows `listeningOn==127.0.0.1:<port>==`.

> **Clear stale host keys on Bebop first.** The inner `ssh dis-00NN` runs on the login node and checks the host key against your Bebop `~/.ssh/known_hosts`. If a node was reimaged, that file can hold an outdated entry, and `ssh` stops at a prompt like this:
>
> ```
> Warning: the RSA host key for 'dis-0001' differs from the key for the IP address '10.70.132.91'
> Offending key for IP in /home/<your-username>/.ssh/known_hosts:13
> Are you sure you want to continue connecting (yes/no)?
> ```
>
> VS Code cannot answer this prompt, so the connection hangs. From a Bebop login node, remove the stale entry once with `ssh-keygen -R <IP address from the warning>`. Afterward, `ssh dis-00NN` from the login node should log in with no prompt.

### Clean up a stuck port forward

If VS Code disconnects uncleanly, the inner `ssh` on the login node can keep running and hold `<port>`. The next connection then fails with a forward error such as `bind [127.0.0.1]:<port>: Address already in use`. To clear it, log in to the login node named in `bcn-vscode` (here `ssh b1`) and run:

```bash
# Show your processes holding the forward
pgrep -u $USER -af -- "-L <port>:localhost"

# Kill them
pkill -u $USER -f -- "-L <port>:localhost"

# Confirm the port is free (no output means free)
ss -ltn | grep ":<port> "
```

If `ss` still shows the port in use after the `pkill`, another user holds it. Pick a different port and update it in both the SSH config and `serverPickPortsFromRange`.

If the Remote-SSH log shows the VS Code server listening on a port other than `<port>`, an old server is still running on the compute node. Run `ssh bcn` to get a shell there, run `pkill -u $USER -f vscode-server`, and reconnect.
