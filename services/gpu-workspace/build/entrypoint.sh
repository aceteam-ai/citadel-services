#!/usr/bin/env bash
# GPU workspace entrypoint: JupyterLab (with its terminal) plus an optional
# key-only sshd, both as the unprivileged workspace user. If either process
# exits, the container exits so the restart policy brings both back.
set -euo pipefail

RUN_DIR="${GPU_WORKSPACE_RUN_DIR:-/run/workspace}"
STATE_DIR="${HOME:-/workspace}/.gpu-workspace"
SSHD_CONFIG="${GPU_WORKSPACE_SSHD_CONFIG:-/etc/gpu-workspace/sshd_config}"

log() { printf 'gpu-workspace: %s\n' "$*" >&2; }

# Key types accepted from the config. Lines with options (command=, from=)
# or anything else are refused so the config cannot smuggle in sshd options.
KEY_LINE_RE='^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+={0,3}( [^[:cntrl:]]*)?$'

# Write SSH_AUTHORIZED_KEYS (one public key per line) to $1. Prints the key
# count on stdout. Fails on any line that is not a plain public key.
write_authorized_keys() {
    local dest="$1" tmp line count=0
    tmp="$(mktemp "${dest}.XXXXXX")" || return 1
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        [[ -z "${line//[[:space:]]/}" || "$line" == \#* ]] && continue
        if ! [[ "$line" =~ $KEY_LINE_RE ]] || ! ssh-keygen -l -f - <<<"$line" >/dev/null 2>&1; then
            rm -f "$tmp"
            log "SSH_AUTHORIZED_KEYS line $((count + 1)) is not a plain public key"
            return 1
        fi
        printf '%s\n' "$line" >>"$tmp"
        count=$((count + 1))
    done <<<"${SSH_AUTHORIZED_KEYS:-}"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$dest"
    printf '%s\n' "$count"
}

start_sshd() {
    local count
    install -d -m 0700 "$RUN_DIR" "$STATE_DIR/ssh"
    if ! count="$(write_authorized_keys "$RUN_DIR/authorized_keys")"; then
        log "fix SSH_AUTHORIZED_KEYS in the workspace config; not starting"
        exit 1
    fi
    if [[ "$count" -eq 0 ]]; then
        log "no SSH_AUTHORIZED_KEYS set; SSH is off (Jupyter and its terminal still run)"
        return 0
    fi
    # The host key lives on the volume so clients see the same key across
    # restarts and image upgrades.
    if [[ ! -s "$STATE_DIR/ssh/ssh_host_ed25519_key" ]]; then
        ssh-keygen -q -t ed25519 -N '' -C gpu-workspace -f "$STATE_DIR/ssh/ssh_host_ed25519_key"
    fi
    chmod 0600 "$STATE_DIR/ssh/ssh_host_ed25519_key"
    if ! /usr/sbin/sshd -t -f "$SSHD_CONFIG"; then
        log "sshd config check failed; not starting"
        exit 1
    fi
    log "starting sshd with $count authorized key(s)"
    /usr/sbin/sshd -D -e -f "$SSHD_CONFIG" &
}

main() {
    if [[ "$(id -u)" -eq 0 ]]; then
        log "refusing to run as root"
        exit 1
    fi
    if [[ -z "${JUPYTER_TOKEN:-}" ]]; then
        log "JUPYTER_TOKEN is empty; refusing to start an unauthenticated JupyterLab"
        exit 1
    fi
    if [[ "${#JUPYTER_TOKEN}" -lt 16 ]]; then
        log "JUPYTER_TOKEN must be at least 16 characters"
        exit 1
    fi
    export JUPYTER_TOKEN

    start_sshd

    log "starting JupyterLab on :8888"
    jupyter lab --config=/etc/jupyter/jupyter_server_config.py &

    # Exit when either child exits; tini forwards the stop signal to both.
    local status=0
    wait -n || status=$?
    log "a workspace process exited (status $status); stopping"
    exit "$status"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
