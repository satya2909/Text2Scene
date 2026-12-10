"""SceneCheck Blender extension."""

_bridge = None
_bridge_error = None


def get_bridge():
    """Return this extension session's endpoint for Blender-side controls."""
    return _bridge


def get_bridge_error():
    """Return a local connection diagnostic if listener startup failed."""
    return _bridge_error


def register() -> None:
    """Register the audit controls in Blender."""
    from . import panel
    from .rpc import start_bridge

    global _bridge, _bridge_error
    panel.register()
    _bridge_error = None
    try:
        _bridge = start_bridge()
    except OSError as error:
        _bridge_error = str(error)
    except Exception:
        panel.unregister()
        raise


def unregister() -> None:
    """Remove the audit controls and discard the session report."""
    from . import panel
    from .rpc import stop_bridge

    global _bridge, _bridge_error
    if _bridge is not None:
        stop_bridge(_bridge)
        _bridge = None
    _bridge_error = None
    panel.unregister()
