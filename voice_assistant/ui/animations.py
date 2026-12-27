"""Fade-in / fade-out animation helpers for Qt widgets."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QObject,
)
from PySide6.QtWidgets import QWidget


def fade_in(
    widget: QWidget,
    duration_ms: int = 200,
    on_finished: Optional[Callable[[], None]] = None,
) -> QPropertyAnimation:
    """Animate *widget* from fully transparent to its target opacity.

    Args:
        widget: The widget to fade in (must have ``windowOpacity``).
        duration_ms: Animation duration in milliseconds.
        on_finished: Optional callback invoked when the animation ends.

    Returns:
        The running :class:`QPropertyAnimation` (keep a reference to
        prevent premature garbage-collection).
    """
    anim = QPropertyAnimation(widget, b"windowOpacity", widget)
    anim.setDuration(duration_ms)
    anim.setStartValue(0.0)
    anim.setEndValue(widget.property("targetOpacity") or 0.95)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    if on_finished:
        anim.finished.connect(on_finished)
    widget.show()
    anim.start()
    return anim


def fade_out(
    widget: QWidget,
    duration_ms: int = 200,
    on_finished: Optional[Callable[[], None]] = None,
) -> QPropertyAnimation:
    """Animate *widget* from current opacity to fully transparent.

    The widget is hidden automatically when the animation finishes
    unless *on_finished* is provided (in which case the caller is
    responsible for hiding).

    Args:
        widget: The widget to fade out.
        duration_ms: Animation duration in milliseconds.
        on_finished: Optional callback invoked when the animation ends.
            If ``None``, the widget is hidden automatically.

    Returns:
        The running :class:`QPropertyAnimation`.
    """
    anim = QPropertyAnimation(widget, b"windowOpacity", widget)
    anim.setDuration(duration_ms)
    anim.setStartValue(widget.windowOpacity())
    anim.setEndValue(0.0)
    anim.setEasingCurve(QEasingCurve.Type.InCubic)

    def _default_hide() -> None:
        widget.hide()

    anim.finished.connect(on_finished or _default_hide)
    anim.start()
    return anim
