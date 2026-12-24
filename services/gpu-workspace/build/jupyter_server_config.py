# JupyterLab for the GPU workspace.
#
# The container listens on all of its own interfaces so Docker can publish the
# port; compose publishes it on the host's 127.0.0.1 only. Access needs the
# token from JUPYTER_TOKEN (the entrypoint refuses to start without one).
c = get_config()  # noqa: F821

c.ServerApp.ip = "0.0.0.0"
c.ServerApp.port = 8888
c.ServerApp.open_browser = False
c.ServerApp.allow_root = False
c.ServerApp.root_dir = "/workspace"
# Requests arrive from the Docker bridge, not 127.0.0.1, so Jupyter would
# otherwise treat every client as remote. Token auth still applies.
c.ServerApp.allow_remote_access = True
# The browser terminal is part of the workspace.
c.ServerApp.terminals_enabled = True
c.ServerApp.terminado_settings = {"shell_command": ["/bin/bash", "-l"]}
