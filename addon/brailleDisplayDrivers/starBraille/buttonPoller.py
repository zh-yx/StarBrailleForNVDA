# -*- coding: utf-8 -*-
# Copyright (C) 2026 starBrailleForNVDAAddon contributors
# This file is covered by the GNU General Public License, version 2 or later.

"""Button state processing for the Star Braille display."""

import time
from collections.abc import Callable

from .protocol import NO_BUTTON

REPEAT_DELAY = 0.5
REPEAT_INTERVAL = 0.1


class ButtonPoller:
	"""Turn consecutive button ids into press callbacks.

	The callback receives the button id and whether the press repeats a button which is still held.
	"""

	def __init__(self, on_press: Callable[[int, bool], None]):
		self._on_press = on_press
		self._previous = NO_BUTTON
		self._repeat_at = None

	def reset(self) -> None:
		"""Forget the held button, e.g. after a reconnect."""
		self._previous = NO_BUTTON
		self._repeat_at = None

	def update(self, button_id: int) -> None:
		"""Feed the currently held button and report a press or a repeat."""
		now = time.monotonic()
		if button_id == NO_BUTTON:
			self._previous = NO_BUTTON
			self._repeat_at = None
			return

		if button_id != self._previous:
			# Every change of id is a new press and restarts the repeat delay.
			self._previous = button_id
			self._repeat_at = now + REPEAT_DELAY
			self._on_press(button_id, False)
			return

		if self._repeat_at is not None and now >= self._repeat_at:
			self._repeat_at = now + REPEAT_INTERVAL
			self._on_press(button_id, True)
