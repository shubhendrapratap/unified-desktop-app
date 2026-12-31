"""15-second auto-revert confirmation dialog after manual refresh rate changes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


class RevertConfirmDialog(QDialog):
    """Confirms a display refresh rate change; reverts automatically on timeout."""

    def __init__(
        self,
        old_hz: int,
        new_hz: int,
        seconds: int = 15,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._remaining = max(5, int(seconds))
        self.setWindowTitle("Keep Display Settings?")
        self.setModal(True)
        self.setFixedWidth(360)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowStaysOnTopHint
            & ~Qt.WindowType.WindowContextHelpButtonHint
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        heading = QLabel(f"Switched display to {new_hz} Hz")
        heading.setStyleSheet("font-size: 15px; font-weight: 700;")
        layout.addWidget(heading)

        self._countdown_label = QLabel()
        self._countdown_label.setObjectName("muted")
        self._countdown_label.setWordWrap(True)
        layout.addWidget(self._countdown_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()

        revert_btn = QPushButton(f"Revert to {old_hz} Hz")
        revert_btn.clicked.connect(self.reject)

        keep_btn = QPushButton("Keep Changes")
        keep_btn.setObjectName("primaryBtn")
        keep_btn.setDefault(True)
        keep_btn.clicked.connect(self.accept)

        btn_row.addWidget(revert_btn)
        btn_row.addWidget(keep_btn)
        layout.addLayout(btn_row)

        self._old_hz = old_hz
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._update_text()
        self._timer.start()

    def _update_text(self) -> None:
        self._countdown_label.setText(
            f"Do you want to keep these display settings?\n"
            f"Reverting to {self._old_hz} Hz automatically in {self._remaining}s."
        )

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._timer.stop()
            self.reject()
            return
        self._update_text()

    def done(self, result: int) -> None:
        self._timer.stop()
        super().done(result)
