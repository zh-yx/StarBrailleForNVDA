# -*- coding: utf-8 -*-
# Copyright (C) 2026 starBrailleForNVDAAddon contributors
# This file is covered by the GNU General Public License, version 2 or later.

"""Device lifecycle and button polling for the Star Braille display.

The driver owns the open device, the polling thread and the link state.
A display which has been idle goes to sleep and can need up to a minute to answer,
so the first query is a handshake which runs on the polling thread and
is allowed a long timeout; opening a device therefore never blocks user thread.
A display which answers that handshake is reported as ready through a callback.
When the link is lost, the polling thread releases the device and reports it through a callback.
"""

import threading
import time

from logHandler import log

from . import device, protocol, winusb
from .buttonPoller import ButtonPoller
from .frameSender import FrameSender

POLL_INTERVAL = 0.05
STOP_TIMEOUT = 1.0

# Answering the first query after a sleep was measured taking up to about 50 seconds,
# so the wake-up gets a timeout with a wide margin.
AWAKE_TIMEOUT_MS = 100_000

# A timeout is weaker evidence than a hard Win32 error.
# Reset the pipes after a few timeouts.
# Report the device as unavailable only if timeouts continue.
TIMEOUT_RESET_THRESHOLD = 5
TIMEOUT_UNAVAILABLE_THRESHOLD = 10
ERROR_UNAVAILABLE_THRESHOLD = 5

# Special return values from _query_button().
# A real result is a button id, including NO_BUTTON.
QUERY_TIMEOUT = -2
COMMUNICATION_FAILURE = -1


class StarBrailleDriver:
	"""Own the device connection and deliver button events."""

	def __init__(self, on_button=None, on_unavailable=None, on_ready=None):
		self._on_button = on_button
		self._on_unavailable = on_unavailable
		self._on_ready = on_ready

		self._device = None
		self._device_lock = threading.Lock()
		self._poller = ButtonPoller(self._emit_button)
		self._frames = FrameSender(self._write_frame)
		# Whether the last button query reached the device.
		# A failing link is not written to, so a second transfer timeout cannot
		# double the poll cycle and delay unavailability detection.
		self._link_ok = False
		self._stop_event = threading.Event()
		self._poll_thread = None

		self._start()

	def _start(self) -> None:
		"""Connect to the display and start the polling thread.

		Only opening happens here, so this returns at once; whether the display
		answers is decided by the polling thread.
		Called once from __init__: the driver opens one display and never reconnects.
		"""
		found = device.find_device()
		if found is None:
			raise RuntimeError("No Star Braille display found")

		try:
			self._stop_event.clear()
			self._poller.reset()
			self._frames.reset()
			self._link_ok = False
			self._device = found
			self._poll_thread = threading.Thread(
				target=self._run,
				args=(found,),
				name="starBrailleButtonPoller",
				daemon=True,
			)
			self._poll_thread.start()
		except Exception:
			self._close()
			raise

	def _run(self, current: winusb.WinUsbDevice) -> None:
		"""Wake the display, then poll it until stopped or the link is lost.

		The device is passed in so this thread releases the device it was given,
		even if another one has taken its place in the meantime.
		"""
		log.info("Star Braille polling thread started")
		try:
			if self._wake(current):
				self._notify_ready()
				self._poll_buttons(current)
			else:
				self._notify_unavailable()
		except Exception:
			log.error("Star Braille polling thread failed", exc_info=True)
			self._notify_unavailable()
		finally:
			self._release_device(current)
			log.info("Star Braille polling thread stopped")

	def _wake(self, current: winusb.WinUsbDevice) -> bool:
		"""Ask once with the wake-up timeout and report whether the link works.

		The timeout is raised for this query only and restored afterwards, so
		this is the only transfer which may wait a minute.
		The answer is only taken as proof of the link and not fed to the poller,
		because a packet queued before the display slept could report a button
		nobody holds any more.  A display which does not answer at all is left to
		automatic detection instead of being retried.
		"""
		previous = current.timeout_ms
		if not current.set_timeout(AWAKE_TIMEOUT_MS):
			log.debugWarning("Could not raise the Star Braille transfer timeout")
			return False

		started = time.monotonic()
		try:
			status = self._query_button(current)
		finally:
			restored = current.set_timeout(previous)

		if self._stop_event.is_set():
			# The transfer was aborted by _close(), not failed.
			return False
		if not restored:
			# Polling would now wait the wake-up timeout on every query.
			log.debugWarning("Could not restore the Star Braille transfer timeout")
			return False
		if status == QUERY_TIMEOUT:
			log.info("Star Braille display did not answer within %d seconds", AWAKE_TIMEOUT_MS // 1000)
			return False
		if status == COMMUNICATION_FAILURE:
			log.info("Star Braille display failed the wake-up query")
			return False

		elapsed = time.monotonic() - started
		if elapsed > 1:
			log.info("Star Braille display answered after %.1f seconds", elapsed)
		else:
			log.debug("Star Braille display answered at once")

		# The link is proven now, so the newest frame can be shown at once.
		self._frames.send_pending()
		return True

	def _close(self) -> None:
		"""Stop the polling thread and release the device.

		Every transfer happens on that thread, so the device is released here only
		once the thread has ended; a thread which is still running releases the
		device itself, because closing from here would wait for the I/O lock until
		the current transfer times out.
		"""
		self._stop_event.set()
		# Wake the polling thread if it is waiting for the next poll, so the
		# final frame is sent and shutdown does not wait for the full interval.
		self._frames.wake()
		thread, self._poll_thread = self._poll_thread, None

		if (
			thread is not None
			and thread is not threading.current_thread()
			and thread.ident is not None
		):
			thread.join(STOP_TIMEOUT)
			if thread.is_alive():
				with self._device_lock:
					current = self._device
				if current is not None:
					# abort() ends the waiting transfer without taking the I/O
					# lock which the polling thread holds meanwhile.
					current.abort()
				thread.join(STOP_TIMEOUT)
			if thread.is_alive():
				log.debugWarning("Star Braille polling thread did not stop in time")
				return

		with self._device_lock:
			current = self._device
		self._release_device(current)

	def _release_device(self, target: winusb.WinUsbDevice | None) -> None:
		"""Close one device, from whichever thread holds it now."""
		if target is None:
			return
		with self._device_lock:
			if self._device is target:
				self._device = None
		target.close()

	def terminate(self) -> None:
		"""Stop polling and release the device."""
		self._close()

	def display(self, cells) -> None:
		"""Queue up to 40 braille cells for the display.

		Only the newest frame is kept; the polling thread performs the transfer,
		so slow USB writes will not block the calling thread.
		"""
		self._frames.submit(protocol.build_show_packet(cells))

	def _write_frame(self, packet: bytes) -> None:
		"""Write one display packet while keeping the device open for the write."""
		# FrameSender calls this without a device argument; on a single device
		# this is the one the polling thread holds.
		with self._device_lock:
			current = self._device
			if current is None:
				return
			try:
				current.write(packet)
			except OSError:
				# The polling thread detects the broken link later.
				log.debug("Could not write to the Star Braille display", exc_info=True)

	def _flush_pending(self) -> None:
		"""Send the newest queued frame if the link still looks healthy."""
		if self._link_ok:
			self._frames.send_pending()

	def _wait_next_poll(self) -> None:
		"""Wait for the next poll, sending frames as soon as they are submitted."""
		deadline = time.monotonic() + POLL_INTERVAL
		while not self._stop_event.is_set():
			remaining = deadline - time.monotonic()
			if remaining <= 0:
				return
			if not self._frames.wait(remaining):
				return
			self._flush_pending()

	def _poll_buttons(self, current: winusb.WinUsbDevice) -> None:
		"""Poll the current button until stopped or the link is lost."""
		# Failure counters since the last valid answer.
		timeouts = 0
		errors = 0
		# Try at most one pipe reset per failure streak.
		reset_attempted = False

		while not self._stop_event.is_set():
			status = self._query_button(current)
			if self._stop_event.is_set():
				# The transfer was aborted by _close(), not failed.
				break

			# Writing to a link which just failed would add a second transfer
			# timeout to the poll cycle and delay unavailability detection.
			self._link_ok = status not in (QUERY_TIMEOUT, COMMUNICATION_FAILURE)

			if status == QUERY_TIMEOUT:
				# A missing answer is weaker evidence than a hard error.
				timeouts, reset_attempted, unavailable = self._handle_timeout(
					timeouts, reset_attempted, current
				)
				if unavailable:
					self._notify_unavailable()
					return
			elif status == COMMUNICATION_FAILURE:
				# A hard error means the device is likely gone.
				errors += 1
				if errors >= ERROR_UNAVAILABLE_THRESHOLD:
					self._notify_unavailable()
					return
			else:
				# Any valid answer ends the failure streak.
				timeouts = 0
				errors = 0
				reset_attempted = False
				self._poller.update(status)

			self._flush_pending()
			self._wait_next_poll()

		# Send the final frame, e.g. the blank frame NVDA displays on terminate.
		self._flush_pending()

	def _handle_timeout(
		self,
		timeouts: int,
		reset_attempted: bool,
		current: winusb.WinUsbDevice,
	) -> tuple[int, bool, bool]:
		"""Update the consecutive timeout state.

		Return the new timeout count, whether a reset was attempted,
		and whether the device should be reported as unavailable.
		"""
		timeouts += 1

		if timeouts >= TIMEOUT_RESET_THRESHOLD and not reset_attempted:
			reset_attempted = True
			if self._reset_pipes(current):
				log.debug("Reset Star Braille pipes after %d timeouts", timeouts)
				timeouts = 0

		unavailable = timeouts >= TIMEOUT_UNAVAILABLE_THRESHOLD
		return timeouts, reset_attempted, unavailable

	def _query_button(self, current: winusb.WinUsbDevice) -> int:
		"""Return the current button state or a failure value.

		A valid answer is a button id, including NO_BUTTON.
		QUERY_TIMEOUT means the device did not answer.
		COMMUNICATION_FAILURE means a hard error or an invalid answer.
		"""
		try:
			response = current.request(protocol.QUERY_PACKET, protocol.PACKET_SIZE)
		except OSError as error:
			log.debug("Star Braille button query failed: %s", error)
			if winusb.is_timeout_error(error):
				return QUERY_TIMEOUT
			return COMMUNICATION_FAILURE

		if not response:
			log.debug("Star Braille button query timed out")
			return QUERY_TIMEOUT

		button = protocol.parse_button_response(response)
		if button is None:
			log.debug("Unexpected Star Braille response: %r", response[:8])
			return COMMUNICATION_FAILURE
		return button

	def _reset_pipes(self, current: winusb.WinUsbDevice) -> bool:
		"""Try to reset both bulk pipes."""
		try:
			return current.reset_pipes()
		except Exception:
			log.debugWarning("Could not reset Star Braille pipes", exc_info=True)
			return False

	def _notify_ready(self) -> None:
		"""Report a display which answered the wake-up query."""
		if self._stop_event.is_set():
			# terminate() is shutting the driver down.
			return

		log.info("Star Braille display ready")
		if self._on_ready is not None:
			try:
				self._on_ready()
			except Exception:
				log.debugWarning("Error while reporting Star Braille ready", exc_info=True)

	def _notify_unavailable(self) -> None:
		"""Report the lost link through the callback."""
		if self._stop_event.is_set():
			# terminate() is shutting the driver down.
			return

		log.info("Star Braille display unavailable")
		if self._on_unavailable is not None:
			try:
				self._on_unavailable()
			except Exception:
				log.debugWarning("Error while reporting Star Braille unavailable", exc_info=True)

	def _emit_button(self, button: int, repeat: bool) -> None:
		if self._on_button is None:
			return
		try:
			self._on_button(button, repeat)
		except Exception:
			log.error("Error while handling a Star Braille button", exc_info=True)
