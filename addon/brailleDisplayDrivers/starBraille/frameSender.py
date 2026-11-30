# -*- coding: utf-8 -*-
# Copyright (C) 2026 starBrailleForNVDAAddon contributors
# This file is covered by the GNU General Public License, version 2 or later.

"""Latest-frame coalescing for braille refreshes.

``display()`` submits frames from any NVDA thread and the button poll thread
sends them.  Only the newest frame is kept, so intermediate frames are
discarded instead of queueing up behind a slow transfer.
"""

import threading
from collections.abc import Callable


class FrameSender:
	"""A one-frame mailbox which wakes the I/O thread when a frame arrives."""

	def __init__(self, send: Callable[[bytes], None]):
		self._send = send
		self._lock = threading.Lock()
		self._pending: bytes | None = None
		self._ready = threading.Event()

	def submit(self, frame: bytes) -> None:
		"""Replace the pending frame and wake the I/O thread.

		Never blocks on device I/O, so it is safe on NVDA's braille thread.
		"""
		with self._lock:
			self._pending = frame
		self._ready.set()

	def send_pending(self) -> None:
		"""Send the newest pending frame, if any.

		Must only be called from the thread which owns the device.
		The wake-up signal is consumed together with the frame; clearing it
		before taking the frame cannot lose a frame submitted meanwhile.
		"""
		self._ready.clear()
		with self._lock:
			frame, self._pending = self._pending, None
		if frame is not None:
			self._send(frame)

	def wait(self, timeout: float) -> bool:
		"""Wait up to ``timeout`` for a frame or for :meth:`wake`.

		The wake-up signal is cleared before returning ``True`` so a frame
		submitted afterwards still wakes the next wait.
		"""
		if not self._ready.wait(timeout):
			return False
		self._ready.clear()
		return True

	def wake(self) -> None:
		"""End :meth:`wait` early without submitting a frame, e.g. when stopping."""
		self._ready.set()

	def reset(self) -> None:
		"""Forget the pending frame and the wake-up signal, e.g. after a reconnect."""
		with self._lock:
			self._pending = None
		self._ready.clear()
