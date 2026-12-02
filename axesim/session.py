"""The MML dialogue, independent of the terminal."""
import json
import os
from datetime import datetime

from . import definitions  # noqa: F401  (registers its commands)
from .apz import check_mode, due_restarts
from .commands import COMMANDS, Ordered
from .mml import MMLError, format_error, parse, split_quoted, strip_comments
from .model import Exchange


class Session:
    PROMPT = "<"
    CONFIRM = "CONFIRM WITH ;  (ANY OTHER COMMAND CANCELS)"

    def __init__(self, state_file=None):
        """state_file: where to remember the exchange state, None for nowhere."""
        self.exchange = Exchange()
        self.state_file = state_file
        if state_file and os.path.exists(state_file):
            with open(state_file, encoding="utf-8") as f:
                self.exchange.load(json.load(f))
        self.exchange.refresh_alarms(datetime.now())
        self.buffer = ""
        self.pending = None     # command awaiting confirmation
        self.printouts = []
        self.done = False

    def feed(self, line):
        """Accept one input line and return the text to print."""
        if not line.strip() and not self.buffer and self.pending:
            return f"NOT EXECUTED YET: {self.pending[2]}\n{self.CONFIRM}"
        out = []
        *commands, rest = split_quoted(
            self.buffer + strip_comments(line.rstrip("\r\n")) + "\n", ";")
        self.buffer = rest if rest.strip() else ""
        for text in commands:
            if self.done:
                break
            out.append(self.execute(" ".join(text.split())))
        return "\n\n".join(o for o in out if o)

    def execute(self, text):
        if not text:
            if self.pending is None:
                return "FORMAT ERROR"
            (cmd, params, _), self.pending = self.pending, None
            return self.run(cmd, params)
        if self.pending:        # any new command cancels the confirmation
            cancelled, self.pending = self.pending[2], None
            return f"CANCELLED: {cancelled}\n\n{self.execute(text)}".rstrip()
        if text.upper() == "EXIT":
            if self.exchange.local:
                self.exchange.local = False
                return "LOCAL MODE LEFT"
            self.done = True
            return ""
        try:
            code, params = parse(text)
            if code not in COMMANDS:
                raise MMLError("COMMAND UNKNOWN", detail=code)
            check_mode(self.exchange, code)
            cmd = COMMANDS[code]
            allowed = set(cmd.required) | set(cmd.optional)
            if not set(cmd.required) <= set(params) <= allowed:
                raise format_error()
        except MMLError as e:
            return str(e)
        if cmd.confirm:
            self.pending = cmd, params, f"{text.upper()};"
            return f"{text.upper()};\n{self.CONFIRM}"
        return self.run(cmd, params)

    def run(self, cmd, params):
        now = datetime.now()
        self.tick(now)
        try:
            result = cmd.run(self.exchange, params, now)
        except MMLError as e:
            return str(e)
        self.exchange.refresh_alarms(now)
        self.save()
        if isinstance(result, Ordered):
            self.queue(result, now)
            return "ORDERED"
        return result

    def queue(self, ordered, now):
        cp = self.exchange.cp
        state = "WO" if cp.state(now) == "WO" else f"EX-{cp.ex}"
        header = (f"{state:<6}{self.exchange.identity}  AT-0  "
                  f"TIME {now:%y%m%d %H%M}  PAGE    1")
        self.printouts.append(f"{header}\n\n{ordered.printout}")

    def tick(self, now):
        """Let delayed events happen."""
        restarts = due_restarts(self.exchange, now)
        for ordered in restarts:
            self.queue(ordered, now)
        self.exchange.refresh_alarms(now)
        if restarts:
            self.save()

    def save(self):
        if self.state_file:
            temp = f"{self.state_file}.tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(self.exchange.dump(), f, indent=1)
            os.replace(temp, self.state_file)

    def release(self):
        """Ctrl-D: deliver result printouts."""
        self.tick(datetime.now())
        out = "\n\n".join(self.printouts)
        self.printouts.clear()
        return out
