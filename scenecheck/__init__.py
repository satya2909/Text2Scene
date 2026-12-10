"""SceneCheck Blender extension."""


def register() -> None:
    """Register the audit controls in Blender."""
    from . import panel

    panel.register()


def unregister() -> None:
    """Remove the audit controls and discard the session report."""
    from . import panel

    panel.unregister()
