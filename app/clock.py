"""A thread inside the web process that does the scheduler's job: tick and poll, once every pause.

Use it on a host that has no scheduler, with one worker process. Leave it off on Cloud Run, which gives no CPU
between requests: there the scheduler calls /internal/tick and /internal/poll.
"""

import logging
import threading
import time

logger = logging.getLogger("clock")


def _log_failure(what, error):
    """Warn with the type of the error only, as its message could hold customer data."""
    logger.warning("%s failed with %s", what, type(error).__name__)


class Clock:
    """Calls tick and poll again and again."""

    def __init__(self, tick, poll=None, seconds=60, sleep=time.sleep):
        """Keep the two functions, the pause between turns and the way to wait."""
        self.tick = tick
        self.poll = poll
        self.seconds = seconds
        self.sleep = sleep
        self._stopped = threading.Event()
        self._start_lock = threading.Lock()
        self._thread = None

    def _call(self, name, function):
        """Run one function and tell whether it worked."""
        try:
            function()
        except Exception as error:  # one failure must not stop the other call or the clock
            _log_failure(name, error)
            return "failed"
        return "ok"

    def run_once(self):
        """Call tick, then poll when there is one, and report how each went."""
        ticked = self._call("tick", self.tick)
        polled = "off" if self.poll is None else self._call("poll", self.poll)
        return {"tick": ticked, "poll": polled}

    def run_forever(self):
        """Wait and take a turn, until stop is called."""
        while not self._stopped.is_set():
            try:
                self.sleep(self.seconds)
                if not self._stopped.is_set():
                    self.run_once()
            except Exception as error:  # only the sleep can get here
                _log_failure("sleep", error)
                self._stopped.wait(1)  # a sleep that always fails must not spin the processor

    def start(self):
        """Run the clock in a background thread. A second call changes nothing."""
        with self._start_lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self.run_forever, name="ndr-clock", daemon=True)
                self._thread.start()
        return self

    def stop(self):
        """Take no more turns. A turn that is running now still finishes."""
        self._stopped.set()
