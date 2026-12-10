"""SceneCheck Blender extension."""

_bridge = None


def get_bridge():
    """Return this extension session's endpoint for Blender-side controls."""
    return _bridge


def register() -> None:
    """Register the audit controls in Blender."""
    from . import panel
    from .rpc import start_bridge

    global _bridge
    panel.register()
    try:
        _bridge = start_bridge()
    except Exception:
        panel.unregister()
        raise


def unregister() -> None:
    """Remove the audit controls and discard the session report."""
    from . import panel
    from .rpc import stop_bridge

    global _bridge
    if _bridge is not None:
        stop_bridge(_bridge)
        _bridge = None
    panel.unregister()
