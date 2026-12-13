# -*- coding: utf-8 -*-
# Copyright (C) 2026 starBrailleForNVDAAddon contributors
# This file is covered by the GNU General Public License, version 2 or later.

"""NVDA driver addon for the Star Braille display."""

import addonHandler
import bdDetect
import core
import inputCore
import ui
from logHandler import log

from . import device, driver, protocol

try:
	# NVDA 2026.3 and later.
	from braille.display.driver import BrailleDisplayDriver as _BrailleDisplayDriver
	from braille.display.gesture import BrailleDisplayGesture
except ImportError:
	# NVDA 2024.1 through 2026.2.
	from braille import BrailleDisplayDriver as _BrailleDisplayDriver
	from braille import BrailleDisplayGesture

try:
	from bdDetect import ProtocolType
except ImportError:
	# ProtocolType and CommunicationType replaced DeviceType in NVDA 2025.1.
	# DeviceType remains as the older compatibility name.
	from bdDetect import DeviceType as ProtocolType

addonHandler.initTranslation()

NAME = "starBraille"
# Translators: The name of a braille display.
DESCRIPTION = _("Star Braille Display")

# How long the display gets to answer before the user is told that it is being woken up.
WAKE_HINT_DELAY_MS = 5_000

# Button physical layout:
# The six keys are on the user-facing side, in a plane perpendicular to the
# braille and routing-key surface.
# Left pair: button1 (ID 41), button2 (ID 42).
# Middle standalone keys: button3 (ID 43), button6 (ID 46).
# Right pair: button4 (ID 44), button5 (ID 45).
# Left to right across the device:
# button1, button2, button3, button6, button5, button4.
#
# Button id -> (semantic gesture id, default NVDA command).
# The line and screen navigation keys use semantic gesture ids because their
# default functions are fixed. buttonLeft and buttonRight are neutral,
# user-customizable keys; their default commands are only initial defaults.
_BUTTON_ACTIONS = {
	41: ("previousLine", "braille_previousLine"),
	42: ("previousScreen", "braille_scrollBack"),
	43: ("buttonLeft", "kb:tab"),
	44: ("nextLine", "braille_nextLine"),
	45: ("nextScreen", "braille_scrollForward"),
	46: ("buttonRight", "kb:enter"),
}

_HAS_CELL_INDEXES = hasattr(BrailleDisplayGesture, "cellIndexes")


class StarBrailleGesture(BrailleDisplayGesture):
	"""Base class for gestures produced by the display."""

	source = NAME


class RoutingKeyGesture(StarBrailleGesture):
	"""A routing key press above one braille cell."""

	def __init__(self, cell_index: int):
		super().__init__()
		self.id = "routing"
		if _HAS_CELL_INDEXES:
			self.cellIndexes = [cell_index]
		else:
			self.routingIndex = cell_index


class ButtonGesture(StarBrailleGesture):
	"""One of the six function keys below the braille line."""

	def __init__(self, gesture_id: str):
		super().__init__()
		self.id = gesture_id


# Routing keys use the standard braille_routeTo script.  The six function keys
# use semantic gesture ids: previousLine/previousScreen/nextLine/nextScreen for
# the fixed navigation keys, and buttonLeft/buttonRight for the two keys whose
# default commands can be remapped by users in NVDA's Input Gestures dialog.
_gestureMap = inputCore.GlobalGestureMap(
	{
		"globalCommands.GlobalCommands": {
			"braille_routeTo": (f"br({NAME}):routing",),
			**{
				command: (f"br({NAME}):{gesture_id}",)
				for gesture_id, command in _BUTTON_ACTIONS.values()
			},
		}
	}
)


class BrailleDisplayDriver(_BrailleDisplayDriver):
	"""NVDA braille display driver for the Star Braille display."""

	name = NAME
	description = DESCRIPTION
	isThreadSafe = True
	supportsAutomaticDetection = True
	gestureMap = _gestureMap

	@classmethod
	def registerAutomaticDetection(cls, driverRegistrar: bdDetect.DriverRegistrar) -> None:
		"""Let NVDA's automatic detection find the display by its USB ID."""
		# addUsbDevice was added in NVDA 2025.1.
		# Use addUsbDevices for NVDA 2024.1 through 2024.4.
		if hasattr(driverRegistrar, "addUsbDevice"):
			driverRegistrar.addUsbDevice(ProtocolType.CUSTOM, device.USB_ID)
		else:
			driverRegistrar.addUsbDevices(ProtocolType.CUSTOM, [device.USB_ID])

	@classmethod
	def getManualPorts(cls):
		# The display has no serial or Bluetooth variant.
		raise NotImplementedError

	def __init__(self, port="auto"):
		super().__init__()
		self.numCells = protocol.CELL_COUNT
		self._device_ready = False
		self._wake_hint_sent = False
		self._driver = None
		self._driver = driver.StarBrailleDriver(
			on_button=self._on_button,
			on_ready=lambda: core.callLater(0, self._on_ready),
			on_unavailable=lambda: core.callLater(0, self._on_unavailable),
		)
		core.callLater(WAKE_HINT_DELAY_MS, self._on_wake_deadline)

	def terminate(self) -> None:
		"""Clear the display, then stop polling and release the device."""
		try:
			super().terminate()
		finally:
			current, self._driver = self._driver, None
			# A terminated driver has nothing left to report, so a late callback
			# from the polling thread stays silent.
			self._device_ready = self._wake_hint_sent = False
			if current is not None:
				current.terminate()

	def display(self, cells) -> None:
		"""Send up to 40 braille cells to the display."""
		current = self._driver
		if current is not None:
			current.display(cells)

	def _on_button(self, button: int, repeat: bool) -> None:
		# Routing keys are single-use; do not route the same cell repeatedly.
		if repeat and 1 <= button <= protocol.CELL_COUNT:
			return
		gesture = self._gesture_for_button(button)
		if gesture is None:
			if not repeat:
				log.debug("Unknown Star Braille button id %r", button)
			return
		try:
			inputCore.manager.executeGesture(gesture)
		except inputCore.NoInputGestureAction:
			pass
		except Exception:
			log.error("Error while handling a Star Braille button", exc_info=True)

	def _on_wake_deadline(self) -> None:
		"""Tell the user that the display is being woken up."""
		if self._device_ready or self._driver is None:
			return
		self._wake_hint_sent = True
		# Translators: Spoken when the display has not answered a few seconds after startup.
		ui.message(_("Waking up the display, please wait..."))

	def _on_ready(self) -> None:
		"""Say that the display is ready, and stay quiet if it answered in time."""
		self._device_ready = True
		if self._wake_hint_sent:
			self._wake_hint_sent = False
			# Translators: Spoken when the display answered after the wake-up message above.
			ui.message(_("The display is ready"))

	def _on_unavailable(self) -> None:
		"""Announce a display which went away, then return it to detection."""
		if self._driver is None:
			return
		was_ready = self._device_ready
		hint_sent = self._wake_hint_sent
		self._device_ready = self._wake_hint_sent = False
		if was_ready:
			# Translators: Spoken when a display which had been connected has gone away.
			ui.message(_("The display has disconnected"))
		elif hint_sent:
			# Translators: Spoken when the display never answered, so it was never connected.
			ui.message(_("The display did not wake up"))
		try:
			import braille
			braille.handler.handleDisplayUnavailable()
		except Exception:
			log.debugWarning(
				"Could not notify NVDA that the Star Braille display is unavailable",
				exc_info=True,
			)

	@staticmethod
	def _gesture_for_button(button: int):
		if 1 <= button <= protocol.CELL_COUNT:
			return RoutingKeyGesture(button - 1)
		action = _BUTTON_ACTIONS.get(button)
		if action is None:
			return None
		return ButtonGesture(action[0])
