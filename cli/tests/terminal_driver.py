"""Drive a real terminal client, including terminal cursor-position replies."""

import os
import termios
import time

import pexpect
import pyte
from wcwidth import wcwidth


class Screen(pyte.Screen):
    @property
    def display(self):
        # A partial terminal repaint may overwrite a wide glyph before its stub.
        # pyte's stock display crashes on that intermediate empty cell.
        lines = []
        for y in range(self.lines):
            row, skip = [], False
            for x in range(self.columns):
                if skip:
                    skip = False
                    continue
                text = self.buffer[y][x].data or " "
                row.append(text)
                skip = wcwidth(text[0]) == 2
            lines.append("".join(row))
        return lines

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

    def wait_wrapped(self, text, timeout=10):
        expected = "".join(text.split())
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.pump()
            if expected in "".join(self.text.replace("│", "").split()):
                return
        raise AssertionError(f"Expected wrapped {text!r}\n{self.text}")

    def wait_gone(self, text, timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.pump()
            if text not in self.text:
                return
        raise AssertionError(f"Unexpected retained {text!r}\n{self.text}")

    def click(self, text):
        self.wait(text)
        for y, row in enumerate(self.screen.display):
            if text in row:
                x = row.index(text) + 1
                y += 1
                self.send(f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")
                return
        raise AssertionError(f"No visible control {text!r}")

    def resize(self, columns, rows):
        self.screen.resize(lines=rows, columns=columns)
        self.process.setwinsize(rows, columns)

    def quit(self):
        self.send("q")
        self.finish()

    def finish(self, expected_status=0):
        until = time.monotonic() + 5
        while True:
            try:
                self.pump()
            except pexpect.EOF:
                break
            if time.monotonic() >= until:
                raise AssertionError("Terminal did not exit within five seconds")
        modes = termios.tcgetattr(self.process.child_fd)
        assert modes[3] & termios.ICANON and modes[3] & termios.ECHO, modes
        self.process.close()
        assert self.process.exitstatus == expected_status, self.output
        for mode in ["\x1b[?1049l", "\x1b[?2004l", "\x1b[?25h", "\x1b[?1006l"]:
            assert mode in self.output, f"Mode not restored: {mode!r}"

    def close(self):
        if self.process.isalive():
            self.process.terminate(force=True)
