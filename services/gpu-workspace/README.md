# gpu-workspace

A GPU workspace for training with your own code on your own node or a shared
one. It gives you a JupyterLab with a browser terminal and, if you add a key,
SSH with scp and sftp.

- **Stack:** CUDA 12.8, cuDNN 9, PyTorch (official `pytorch/pytorch` runtime
  image), JupyterLab, OpenSSH server.
- **Non-root:** everything runs as the `workspace` user (uid 1000). The root
  filesystem is read-only, all capabilities are dropped and
  no-new-privileges is set. There is no sudo.
- **Loopback only:** Jupyter and SSH are published on the host's 127.0.0.1.
  Reach them from the node itself or through Citadel.
- **One volume:** `/workspace` is the home directory and the only writable
  persistent path. Code, datasets, checkpoints, `pip install` packages and the
  SSH host key all live there and survive restarts and image upgrades.

## Requirements

- An NVIDIA GPU (Ampere, such as an RTX 3090, or newer) with 8 GB of VRAM or
  more.
- An NVIDIA driver from the 570 series or newer, and the NVIDIA Container
  Toolkit.

## Quick start

```bash
export JUPYTER_TOKEN="$(openssl rand -hex 24)"
export SSH_AUTHORIZED_KEYS="$(cat ~/.ssh/id_ed25519.pub)"
docker compose up -d --build
```

Then:

- **Jupyter:** open `http://127.0.0.1:8221/lab?token=$JUPYTER_TOKEN`. Use
  File, New, Terminal for a shell.
- **SSH:** `ssh -p 8222 workspace@127.0.0.1`
- **Copy a checkpoint out:**
  `scp -P 8222 workspace@127.0.0.1:/workspace/ckpt.pt .`, or right click the
  file in Jupyter's file browser and choose Download.
- **Check the GPU:** `python -c "import torch; print(torch.cuda.get_device_name(0))"`

Install extra packages with `pip install <package>`. pip installs them under
`/workspace/.local` because the system site-packages is read-only.

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `JUPYTER_TOKEN` | (required) | Jupyter token, at least 16 characters. Citadel mints one if you supply none. |
| `SSH_AUTHORIZED_KEYS` | empty | Public keys allowed to log in over SSH, one per line. Empty turns SSH off. |
| `GPU_WORKSPACE_SHM_SIZE` | `8g` | Shared memory for PyTorch DataLoader workers. |
| `CITADEL_GPU_WORKSPACE_HOST_PORT` | `8221` | Loopback host port for Jupyter. |
| `CITADEL_GPU_WORKSPACE_SSH_HOST_PORT` | `8222` | Loopback host port for SSH. |

## SSH

The sshd runs as the `workspace` user, so `workspace` is the only account it
can log in. It accepts public keys only: no passwords, no keyboard
interactive auth, no root login, no agent or X11 forwarding. Local port
forwarding (`ssh -L`) is allowed so you can reach TensorBoard or similar
inside the workspace.

The keys come from `SSH_AUTHORIZED_KEYS` alone. On every start the workspace
writes them to a tmpfs, so removing a key from the config and restarting
revokes it; a key added to a file on the volume has no effect. A line with key
options (such as `command=` or `from=`) or anything else that is not a plain
public key stops the workspace from starting.

The host key is created on first start and kept on the volume, so clients see
the same host key after a restart or upgrade.

## Data

```bash
docker volume inspect citadel-gpu-workspace
```

`docker compose down` keeps the volume. `docker compose down -v` deletes it
with everything in it.

## Testing

From the repo root:

```bash
python -m unittest tests/test_gpu_workspace.py -v
```

The tests check the compose, manifest and sshd settings and run the
entrypoint's key parsing. They need no image, Docker or GPU.
