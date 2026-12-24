# GPU workspace: CUDA + PyTorch + JupyterLab (with its browser terminal) + an
# optional key-only sshd, all running as one unprivileged user.
#
# Base: the official PyTorch runtime image (CUDA 12.8, cuDNN 9, conda Python).
# Its site-packages is root-owned, so `pip install` as the workspace user falls
# back to a user install under $HOME, which lives on the workspace volume and
# survives restarts and image upgrades.
#
# Driver: CUDA 12.8 wheels need an NVIDIA driver from the 570 series or newer
# on the host. Ampere (RTX 30xx, A-series) and newer are supported.
ARG PYTORCH_IMAGE=pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime

FROM ${PYTORCH_IMAGE}

ARG JUPYTERLAB_VERSION=4.4.10
ARG WORKSPACE_UID=1000

# openssh-server for SSH and scp/sftp, tini as PID 1, git and a few tools a
# training session expects. No sudo: the user stays unprivileged.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        openssh-server tini git curl ca-certificates less vim-tiny htop tmux \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/ssh/ssh_host_*

RUN pip install --no-cache-dir "jupyterlab==${JUPYTERLAB_VERSION}"

# The workspace user. Its home is the data volume. The password field is "*"
# (no password, but not locked) so the non-root sshd accepts key logins.
RUN if getent passwd "${WORKSPACE_UID}" >/dev/null; then \
        userdel -r "$(getent passwd "${WORKSPACE_UID}" | cut -d: -f1)"; \
    fi \
    && useradd --uid "${WORKSPACE_UID}" --user-group --home-dir /workspace \
        --no-create-home --shell /bin/bash workspace \
    && usermod -p '*' workspace \
    && mkdir -p /workspace /run/workspace \
    && chown workspace:workspace /workspace /run/workspace \
    && chmod 0700 /run/workspace

# `pip install` as the user lands in ~/.local on the volume.
ENV PATH=/workspace/.local/bin:${PATH}

# SSH sessions do not inherit the container environment, so record the image
# PATH (conda + CUDA) for login shells.
RUN printf 'export PATH="%s"\nexport LD_LIBRARY_PATH="%s"\n' \
        "$PATH" "${LD_LIBRARY_PATH:-}" > /etc/profile.d/10-gpu-workspace.sh

COPY sshd_config /etc/gpu-workspace/sshd_config
COPY jupyter_server_config.py /etc/jupyter/jupyter_server_config.py
COPY entrypoint.sh /usr/local/bin/gpu-workspace-entrypoint
RUN chmod 0755 /usr/local/bin/gpu-workspace-entrypoint \
    && chmod 0644 /etc/gpu-workspace/sshd_config /etc/jupyter/jupyter_server_config.py

ENV HOME=/workspace \
    SHELL=/bin/bash \
    JUPYTER_PORT=8888 \
    SSH_PORT=2222

USER workspace
WORKDIR /workspace
VOLUME ["/workspace"]

EXPOSE 8888 2222
HEALTHCHECK --interval=30s --timeout=10s --retries=5 --start-period=60s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8888/api').status == 200 else 1)" || exit 1

ENTRYPOINT ["/usr/bin/tini", "-g","/usr/local/bin/gpu-workspace-entrypoint"]
