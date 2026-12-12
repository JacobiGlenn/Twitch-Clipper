"""Double-click entry. Finder launches this; the terminal is not required."""

from __future__ import annotations


def main() -> None:
    """Open the ClipForge window."""
    from clipforge.gui.single_instance import prepare_runtime

    prepare_runtime()
    try:
        import faster_whisper  # noqa: F401  # pulled into the double-click app
    except ImportError:
        pass
    from clipforge.gui.app import launch

    launch()


if __name__ == "__main__":
    main()
