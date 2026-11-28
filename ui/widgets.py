"""Small reusable widgets."""
from __future__ import annotations

import customtkinter as ctk


class Spinner(ctk.CTkLabel):
    """Tiny text spinner. Replaces the two copy-pasted spinners in the old app,
    and no longer edits the status text to draw itself."""

    FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, master, **kwargs):
        super().__init__(master, text="", width=20, **kwargs)
        self._running = False
        self._index = 0
        self._after_id = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._tick()

    def _tick(self) -> None:
        if not self._running:
            return
        self.configure(text=self.FRAMES[self._index])
        self._index = (self._index + 1) % len(self.FRAMES)
        self._after_id = self.after(80, self._tick)

    def stop(self) -> None:
        self._running = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        try:
            self.configure(text="")
        except Exception:
            pass
