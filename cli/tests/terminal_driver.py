"""Drive a real terminal client, including terminal cursor-position replies."""

import os
import time

import pexpect
import pyte


class Screen(pyte.Screen):
    def report_device_status(self, mode, **kwargs):
        # tmux probes private terminal capabilities in addition to standard DSR.
        if not kwargs.get("private"):
            super().report_device_status(mode)


class Terminal:
    def __init__(self, executable, arguments, columns=80, rows=24, environment=None):
        self.process = pexpect.spawn(
            str(executable),
            arguments,
            encoding="utf-8",
            dimensions=(rows, columns),
            env={
                key: value
                for key, value in (
                    os.environ | {"TERM": "xterm-256color"} | (environment or {})
                ).items()
                if value is not None
            },
        )
        self.screen = Screen(columns, rows)
        self.stream = pyte.Stream(self.screen)
        self.output = ""

    def pump(self, timeout=0.05):
        try:
            data = self.process.read_nonblocking(65536, timeout=timeout)
        except pexpect.TIMEOUT:
            return ""
        if "\x1b[?6n" in data:
            self.process.send("\x1b[?1;1R")
        if "\x1b[6n" in data:
            self.process.send("\x1b[1;1R")
        self.stream.feed(data)
        self.output = (self.output + data)[-262144:]
        return data

    @property
    def text(self):
        return "\n".join(self.screen.display)

    def wait(self, text, timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.pump()
            if text in self.text:
                return
        raise AssertionError(f"Expected {text!r}\n{self.text}")

    def send(self, text):
        self.process.send(text)

    def resize(self, columns, rows):
        self.screen.resize(lines=rows, columns=columns)
        self.process.setwinsize(rows, columns)

    def quit(self):
        self.send("q")
        self.process.expect(pexpect.EOF, timeout=5)
        self.output += self.process.before
        self.process.close()
        assert self.process.exitstatus == 0, self.output
        for mode in ["\x1b[?1049l", "\x1b[?2004l", "\x1b[?25h"]:
            assert mode in self.output, f"Mode not restored: {mode!r}"

    def close(self):
        if self.process.isalive():
            self.process.terminate(force=True)
