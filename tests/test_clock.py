"""Tests of the clock inside the service, with functions and a sleep that are fakes."""

import threading
import unittest

from app.clock import Clock


def fail():
    """Fail with a message that must not reach the log."""
    raise RuntimeError("private words")


class ClockTest(unittest.TestCase):
    """One turn, the loop and the thread."""

    def setUp(self):
        """Keep the calls in the order they happen."""
        self.calls = []

    def tick(self):
        """Note a tick."""
        self.calls.append("tick")

    def poll(self):
        """Note a poll."""
        self.calls.append("poll")

    def test_one_turn_ticks_then_polls(self):
        """Both are reported."""
        self.assertEqual(Clock(self.tick, self.poll).run_once(), {"tick": "ok", "poll": "ok"})
        self.assertEqual(self.calls, ["tick", "poll"])

    def test_a_failing_tick_does_not_stop_the_poll(self):
        """One warning with the type only."""
        with self.assertLogs("clock", "WARNING") as logs:
            result = Clock(fail, self.poll).run_once()
        self.assertEqual((result, self.calls), ({"tick": "failed", "poll": "ok"}, ["poll"]))
        self.assertEqual(logs.output, ["WARNING:clock:tick failed with RuntimeError"])

    def test_a_failing_poll_is_reported(self):
        """It is not raised."""
        with self.assertLogs("clock", "WARNING"):
            result = Clock(self.tick, fail).run_once()
        self.assertEqual(result, {"tick": "ok", "poll": "failed"})

    def test_without_a_poll(self):
        """The answer says off."""
        self.assertEqual(Clock(self.tick).run_once(), {"tick": "ok", "poll": "off"})

    def test_run_forever_sleeps_before_each_turn_until_stopped(self):
        """The third sleep stops the clock, so there are two turns."""
        def sleep(seconds):
            self.calls.append(seconds)
            if self.calls.count(seconds) == 3:
                clock.stop()

        clock = Clock(self.tick, seconds=7, sleep=sleep)
        clock.run_forever()
        self.assertEqual(self.calls, [7, "tick", 7, "tick", 7])

    def test_a_failing_sleep_is_not_raised(self):
        """The loop goes on to the next sleep."""
        def sleep(seconds):
            self.calls.append(seconds)
            if len(self.calls) == 1:
                fail()
            clock.stop()

        clock = Clock(self.tick, seconds=7, sleep=sleep)
        with self.assertLogs("clock", "WARNING"):
            clock.run_forever()
        self.assertEqual(self.calls, [7, 7])

    def test_start_twice_gives_one_thread(self):
        """The thread is a daemon with the agreed name."""
        release = threading.Event()
        before = set(threading.enumerate())
        clock = Clock(self.tick, sleep=lambda seconds: release.wait(5))
        self.assertIs(clock.start(), clock)
        clock.start()
        started = [thread for thread in set(threading.enumerate()) - before if thread.name == "ndr-clock"]
        clock.stop()
        release.set()
        self.assertEqual([thread.daemon for thread in started], [True])
        started[0].join(5)
        self.assertEqual((started[0].is_alive(), self.calls), (False, []))


if __name__ == "__main__":
    unittest.main()
