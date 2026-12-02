"""Command implementations. Each returns the answer printout as text."""
import random
import re
import time
from dataclasses import dataclass
from typing import Callable

from .mml import format_error, not_accepted, unreasonable


@dataclass
class Command:
    run: Callable
    required: tuple
    optional: tuple
    confirm: bool
    help: str


DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


class Ordered:
    """ORDERED now; the printout is fetched with Ctrl-D."""

    def __init__(self, printout):
        self.printout = printout


COMMANDS = {}


def command(code, required="", optional="", confirm=False, help=""):
    def register(fn):
        COMMANDS[code] = Command(fn, tuple(required.split()),
                                 tuple(optional.split()), confirm, help)
        return fn
    return register


def table(title, columns, rows):
    """columns: [(heading, width)]; the last column is not padded."""
    def line(values):
        return "".join(f"{v!s:<{w}}" for v, (_, w) in zip(values, columns)).rstrip()
    out = [title, "", line([h for h, _ in columns])]
    return "\n".join(out + [line(r) for r in rows] + ["", "END"])


def single(params, name):
    if len(params[name]) != 1:
        raise format_error()
    return params[name][0]


def select(params, name, objects, default_all=False):
    """Objects named by a parameter; ALL selects every object."""
    if name not in params and default_all:
        return list(objects.values())
    names = params[name]
    if not names:
        raise format_error()
    if names == ["ALL"]:
        return list(objects.values())
    for n in names:
        if n not in objects:
            raise unreasonable(n)
    return [objects[n] for n in dict.fromkeys(names)]


def select_rps(ex, params):
    return select(params, "RP", {str(n): rp for n, rp in ex.rps.items()}, True)


# --- System ---------------------------------------------------------------

@command("IOEXP", help="Exchange identity")
def ioexp(ex, p, now):
    return table("EXCHANGE IDENTITY DATA", [("IDENTITY", 1)], [[ex.identity]])


@command("CACLP", help="Calendar clock")
def caclp(ex, p, now):
    return table("TIME", [("DATE", 8), ("TIME", 8), ("SUMMERTIME", 12), ("DAY", 5),
                          ("DCAT", 1)],
                 [[now.strftime("%y%m%d"), now.strftime("%H%M%S"),
                   "YES" if time.localtime(now.timestamp()).tm_isdst > 0 else "NO",
                   DAYS[now.weekday()], 0]])


@command("PLLDP", help="Processor load")
def plldp(ex, p, now):
    rows = []
    for i in range(1, 13):
        load = random.randint(12, 38)
        rows.append([i, load, 120000, load * 190, load * 70, load * 188, load * 69])
    return table("PROCESSOR LOAD DATA",
                 [("INT", 5), ("PLOAD", 7), ("CALIM", 8), ("OFFDO", 8),
                  ("OFFDI", 8), ("FTCHDO", 8), ("FTCHDI", 1)], rows)


def require_sb(ex, now, *states):
    state = ex.cp.state(now)
    if state not in states:
        raise not_accepted(4, f"SB SIDE {ex.cp.sb} IN STATE {state}")


@command("DPWSP", help="CP state")
def dpwsp(ex, p, now):
    cp, state = ex.cp, ex.cp.state(now)
    if state in ("SE", "HA") and not cp.fault:
        state += "-FM"
    normal = cp.ex == "A" and state == "WO"
    return table("CP STATE", [("MAU", 5), ("SB", 3), ("SBSTATE", 1)],
                 [["NRM" if normal else "AAM", f" {cp.sb}", f"{state:^7}"]])


@command("DPSWI", confirm=True, help="Switch executive CP side")
def dpswi(ex, p, now):
    require_sb(ex, now, "WO")
    ex.cp.ex = ex.cp.sb
    return dpwsp(ex, p, now)


@command("DPSES", confirm=True, help="Separate the standby CP side")
def dpses(ex, p, now):
    require_sb(ex, now, "WO", "HA")
    ex.cp.sb_state = "SE"
    return dpwsp(ex, p, now)


@command("DPHAS", confirm=True, help="Halt the standby CP side")
def dphas(ex, p, now):
    require_sb(ex, now, "WO", "SE")
    ex.cp.sb_state = "HA"
    return dpwsp(ex, p, now)


@command("DPPAI", help="Start parallel operation (updates the standby side)")
def dppai(ex, p, now):
    require_sb(ex, now, "SE", "HA")
    ex.cp.sb_state = "UP"
    ex.cp.wo_at = now.timestamp() + ex.cp.UPDATE_SECONDS
    return dpwsp(ex, p, now)


@command("ALLIP", optional="ACL", help="Alarm list (ORDERED, fetch with Ctrl-D)")
def allip(ex, p, now):
    classes = p.get("ACL")
    if classes == []:
        raise format_error()
    for c in classes or []:
        if c not in ("A1", "A2", "A3", "O1", "O2"):
            raise unreasonable(c)
    out = ["ALARM LIST", ""]
    for a in ex.alarms:
        if classes and a.cls not in classes:
            continue
        out += [f"{a.cls}/APT \"{ex.identity}\" {a.number:03} {a.time}", *a.lines, ""]
    return Ordered("\n".join(out + ["END"]))


@command("EXRPP", optional="RP", help="Regional processor data")
def exrpp(ex, p, now):
    return table("RP DATA",
                 [("RP", 6), ("STATE", 8), ("TYPE", 10), ("TWIN", 6), ("MAINT.STATE", 1)],
                 [[r.number, "MB" if r.blocked else "WO", r.type, r.twin or "",
                   "BLOCKED" if r.blocked else "IDLE"] for r in select_rps(ex, p)])


def set_blocked(objects, blocked):
    for o in objects:
        if o.blocked == blocked:
            state = "ALREADY BLOCKED" if blocked else "NOT BLOCKED"
            name = getattr(o, "name", None) or f"RP {o.number}"
            raise not_accepted(3, f"{name} {state}")
    for o in objects:
        o.blocked = blocked
    return "EXECUTED"


def check_twins(ex, rps):
    going_down = {r.number for r in rps}
    for r in rps:
        if r.twin and (r.twin in going_down or ex.rps[r.twin].blocked):
            raise not_accepted(7, f"TWIN OF RP {r.number} NOT AVAILABLE")


@command("BLRPI", "RP", confirm=True, help="Block regional processor")
def blrpi(ex, p, now):
    rps = select_rps(ex, p)
    check_twins(ex, rps)
    set_blocked(rps, True)
    return Ordered(table("RP BLOCKING RESULT", [("RP", 6), ("RESULT", 1)],
                         [[r.number, "BLOCKED"] for r in rps]))


@command("BLRPE", "RP", help="Deblock regional processor")
def blrpe(ex, p, now):
    rps = select_rps(ex, p)
    set_blocked(rps, False)
    return Ordered(table("RP DEBLOCKING RESULT", [("RP", 6), ("RESULT", 1)],
                         [[r.number, "DEBLOCKED"] for r in rps]))


def select_ems(ex, p):
    """EM numbers are per RP pair, so RP may name either twin."""
    rps = select_rps(ex, p)
    if "RPT" in p and any(str(r.twin) != single(p, "RPT") for r in rps):
        raise unreasonable(p["RPT"][0])
    pairs = {r.number for r in rps}
    ems = {str(e.number): [] for e in ex.ems.values()
           if e.rp in pairs or e.twin in pairs}
    for e in ex.ems.values():
        if e.rp in pairs or e.twin in pairs:
            ems[str(e.number)].append(e)
    return [e for group in select(p, "EM", ems) for e in group]


@command("EXEMP", "RP EM", help="Extension module data")
def exemp(ex, p, now):
    rows = []
    for e in select_ems(ex, p):
        control = ex.controller(e) or ""
        rows.append([e.rp, e.number, f"{e.dev}-{e.first}&&-{e.last}", e.twin or "",
                     control, "MB" if e.blocked else "WO"])
    return table("EM DATA",
                 [("RP", 6), ("EM", 5), ("EQM", 18), ("TWIN", 6), ("CNTRL", 7),
                  ("STATE", 1)], rows)


def em_order(ex, p, blocked):
    ems = select_ems(ex, p)
    for e in ems:
        if e.blocked == blocked:
            state = "ALREADY BLOCKED" if blocked else "NOT BLOCKED"
            raise not_accepted(3, f"RP {e.rp} EM {e.number} {state}")
    for e in ems:
        e.blocked = blocked
    word = "BLOCKED" if blocked else "DEBLOCKED"
    return Ordered(table(f"EM {word[:-2]}ING RESULT",
                         [("RP", 6), ("EM", 5), ("RESULT", 1)],
                         [[e.rp, e.number, word] for e in ems]))


@command("BLEMI", "RP EM", "RPT", confirm=True, help="Block extension module")
def blemi(ex, p, now):
    return em_order(ex, p, True)


@command("BLEME", "RP EM", "RPT", help="Deblock extension module")
def bleme(ex, p, now):
    return em_order(ex, p, False)


# --- Cells ----------------------------------------------------------------

@command("RLCRP", "CELL", help="Cell resources")
def rlcrp(ex, p, now):
    cells = select(p, "CELL", ex.cells)
    rows = []
    for c in cells:
        n = {k: sum(up for _, _, kind, up in ex.timeslots(c) if kind == k)
             for k in ("BCCH", "SDCCH", "TCH")}
        rows.append([c.name, n["BCCH"], 0, n["SDCCH"] * 8,
                     f"{n['TCH']}-{n['TCH'] * 2}", 0])
    text = table("CELL RESOURCES",
                 [("CELL", 10), ("BCCH", 6), ("CBCH", 6), ("SDCCH", 7),
                  ("NOOFTCH", 9), ("QUEUED", 1)], rows)
    if len(cells) > 1:
        return text
    c = cells[0]
    detail = []
    for t, ts, kind, up in ex.timeslots(c):
        n = t * 8 + ts
        state = "IDLE" if up else "BLOC"
        if up and (kind == "BCCH" or (kind == "TCH" and n % 5 == 0)):
            state = "BUSY"
        detail.append([1000 + c.tg * 16 + n, f"{kind}-{c.tg * 16 + n}",
                       "FR" if kind == "TCH" else "", state])
    channels = table("", [("BPC", 8), ("CHANNEL", 14), ("CHRATE", 8), ("STATE", 1)], detail)
    return text.removesuffix("\n\nEND") + "\n" + channels.removeprefix("\n")


@command("RLSTP", "CELL", optional="STATE", help="Cell state")
def rlstp(ex, p, now):
    cells = select(p, "CELL", ex.cells)
    if "STATE" in p:
        state = single(p, "STATE")
        if state not in ("ACTIVE", "HALTED"):
            raise unreasonable(state)
        cells = [c for c in cells if c.state == state]
    return table("CELL STATUS", [("CELL", 10), ("STATE", 1)],
                 [[c.name, c.state] for c in cells])


@command("RLSTC", "CELL STATE", confirm=True, help="Change cell state (ACTIVE/HALTED)")
def rlstc(ex, p, now):
    cells, state = select(p, "CELL", ex.cells), single(p, "STATE")
    if state not in ("ACTIVE", "HALTED"):
        raise unreasonable(state)
    for c in cells:
        if c.state == state:
            raise not_accepted(5, f"CELL {c.name} ALREADY {state}")
    for c in cells:
        c.state = state
    return "EXECUTED"


@command("RLDEP", "CELL", help="Cell description data")
def rldep(ex, p, now):
    return table("CELL DESCRIPTION DATA",
                 [("CELL", 10), ("CGI", 20), ("BSIC", 6), ("BCCHNO", 8),
                  ("AGBLK", 7), ("MFRMS", 1)],
                 [[c.name, f"240-99-{c.lac}-{c.ci}", c.bsic, c.bcchno, 1, 4]
                  for c in select(p, "CELL", ex.cells)])


def number(params, name, low, high):
    value = single(params, name)
    if not re.fullmatch(r"\d{1,6}", value) or not low <= int(value) <= high:
        raise unreasonable(value)
    return int(value)


@command("RLDEC", "CELL", optional="BSIC BCCHNO", help="Change cell description")
def rldec(ex, p, now):
    cell = ex.cells.get(single(p, "CELL"))
    if cell is None:
        raise unreasonable(p["CELL"][0])
    if len(p) == 1:
        raise format_error()
    bsic, bcchno = cell.bsic, cell.bcchno
    if "BSIC" in p:
        bsic = single(p, "BSIC")
        if not re.fullmatch(r"[0-7]{2}", bsic):
            raise unreasonable(bsic)
    if "BCCHNO" in p:
        bcchno = number(p, "BCCHNO", 1, 1023)
    cell.bsic, cell.bcchno = bsic, bcchno
    return "EXECUTED"


@command("RLCPP", "CELL", help="Cell power data")
def rlcpp(ex, p, now):
    return table("CELL CONFIGURATION POWER DATA",
                 [("CELL", 10), ("BSPWRB", 8), ("BSPWRT", 1)],
                 [[c.name, c.bspwrb, c.bspwrt] for c in select(p, "CELL", ex.cells)])


@command("RLCPC", "CELL", optional="BSPWRB BSPWRT", help="Change cell power")
def rlcpc(ex, p, now):
    cells = select(p, "CELL", ex.cells)
    if len(p) == 1:
        raise format_error()
    new = {n.lower(): number(p, n, 0, 63) for n in ("BSPWRB", "BSPWRT") if n in p}
    for c in cells:
        vars(c).update(new)
    return "EXECUTED"


@command("RLCFP", "CELL", help="Cell frequency configuration")
def rlcfp(ex, p, now):
    return table("CELL CONFIGURATION FREQUENCY DATA",
                 [("CELL", 10), ("CHGR", 6), ("HOP", 6), ("DCHNO", 1)],
                 [[c.name, 0, "OFF", " ".join(map(str, [c.bcchno, *c.dchno]))]
                  for c in select(p, "CELL", ex.cells)])


@command("RLNRP", "CELL", help="Neighbour relations")
def rlnrp(ex, p, now):
    return table("NEIGHBOUR RELATION DATA",
                 [("CELL", 10), ("CELLR", 10), ("DIR", 1)],
                 [[c.name, n, "MUTUAL"] for c in select(p, "CELL", ex.cells)
                  for n in c.neighbours])


# --- Radio base station managed objects -----------------------------------

def select_mos(ex, p):
    if ("MO" in p) == ("MOTY" in p):
        raise format_error()
    if "MO" in p:
        mos = select(p, "MO", ex.mos)
    else:
        kind = single(p, "MOTY")
        mos = [m for m in ex.mos.values() if m.name.split("-")[0] == kind]
        if not mos:
            raise unreasonable(kind)
    if "SUBORD" in p:
        if p["SUBORD"]:
            raise format_error()
        names = {m.name for m in mos}
        for m in mos:
            kind, _, ident = m.name.partition("-")
            for other in ex.mos.values():
                okind, _, oident = other.name.partition("-")
                if kind == "RXOTG" and oident.split("-")[0] == ident:
                    names.add(other.name)
                elif kind == "RXOTRX" and okind in ("RXOTX", "RXORX", "RXOTS") \
                        and (oident + "-").startswith(ident + "-"):
                    names.add(other.name)
        mos = [m for m in ex.mos.values() if m.name in names]
    return mos


@command("RXMOP", optional="MO MOTY SUBORD", help="Managed object data")
def rxmop(ex, p, now):
    return table("RADIO X-CEIVER ADMINISTRATION\nMANAGED OBJECT DATA",
                 [("MO", 17), ("TYPE", 9), ("CELL", 1)],
                 [[m.name, m.name.split("-")[0], m.cell] for m in select_mos(ex, p)])


@command("RXMSP", optional="MO MOTY SUBORD", help="Managed object status")
def rxmsp(ex, p, now):
    return table("RADIO X-CEIVER ADMINISTRATION\nMANAGED OBJECT STATUS",
                 [("MO", 17), ("STATE", 7), ("BLSTATE", 12), ("BLO", 6),
                  ("BLA", 6), ("LMO", 6), ("BTS", 5), ("CONF", 1)],
                 [[m.name, "COM" if m.blocked else "OPER",
                   "MBL" if m.blocked else "DEBLOCKED",
                   "0001" if m.blocked else "0000", "0000", "0000",
                   "DIS" if m.blocked else "ENA", "UNCONF" if m.blocked else "ENABLED"]
                  for m in select_mos(ex, p)])


def mo_order(ex, p, blocked):
    if p.get("FORCE"):
        raise format_error()
    mos = select_mos(ex, p)
    if "SUBORD" in p:   # subordinate objects may already be in the wanted state
        mos = [m for m in mos if m.blocked != blocked]
        if not mos:
            raise not_accepted(3, "NO MANAGED OBJECT TO CHANGE")
    set_blocked(mos, blocked)
    title = "BLOCKING" if blocked else "DEBLOCKING"
    return Ordered(table(f"RADIO X-CEIVER ADMINISTRATION\nMANAGED OBJECT {title} RESULT",
                         [("MO", 17), ("RESULT", 1)],
                         [[m.name, "COMMAND EXECUTED"] for m in mos]))


@command("RXBLI", optional="MO MOTY SUBORD FORCE", confirm=True, help="Block managed object")
def rxbli(ex, p, now):
    return mo_order(ex, p, True)


@command("RXBLE", optional="MO MOTY SUBORD", help="Deblock managed object")
def rxble(ex, p, now):
    return mo_order(ex, p, False)


# --- Routes, devices and digital paths ------------------------------------

def device_state(ex, d):
    if not d.in_service:
        return "PREPOST"
    return "BLOC" if d.blocked or ex.auto_blocked(d) else "BUSY" if d.busy else "IDLE"


@command("STDEP", "DEV", help="Device state")
def stdep(ex, p, now):
    return table("DEVICE STATE DETAILS",
                 [("DEV", 14), ("STATE", 9), ("BLS", 6), ("R", 1)],
                 [[d.name, device_state(ex, d),
                   "MBL" if d.blocked else "ABL" if ex.auto_blocked(d) else "", d.route]
                  for d in select(p, "DEV", ex.devices)])


@command("STRSP", "R", help="Route state survey")
def strsp(ex, p, now):
    rows = []
    for r in select(p, "R", ex.routes):
        states = [device_state(ex, d) for d in ex.devices.values() if r.name in d.routes]
        rows.append([r.name, len(states), states.count("BUSY"),
                     states.count("IDLE"), states.count("BLOC"), "NORES"])
    return table("DEVICE STATE SURVEY",
                 [("R", 9), ("NDV", 6), ("NOCC", 6), ("NIDL", 6), ("NBLO", 6),
                  ("RSTAT", 1)], rows)


@command("BLODI", "DEV", confirm=True, help="Block device")
def blodi(ex, p, now):
    return set_blocked(select(p, "DEV", ex.devices), True)


@command("BLODE", "DEV", help="Deblock device")
def blode(ex, p, now):
    return set_blocked(select(p, "DEV", ex.devices), False)


@command("EXROP", "R", help="Route data")
def exrop(ex, p, now):
    return table("ROUTE DATA", [("R", 9), ("ROUTE PARAMETERS", 1)],
                 [[r.name, f"FNC={r.fnc}  {r.detail}"]
                  for r in select(p, "R", ex.routes)])


@command("DTSTP", "DIP", help="Digital path state")
def dtstp(ex, p, now):
    return table("DIGITAL PATH STATE", [("DIP", 10), ("TYPE", 7), ("STATE", 1)],
                 [[d.name, "PCM30", ex.dip_state(d)]
                  for d in select(p, "DIP", ex.dips)])


@command("DTBLI", "DIP", confirm=True, help="Block digital path")
def dtbli(ex, p, now):
    return set_blocked(select(p, "DIP", ex.dips), True)


@command("DTBLE", "DIP", help="Deblock digital path")
def dtble(ex, p, now):
    return set_blocked(select(p, "DIP", ex.dips), False)


# --- Simulator only -------------------------------------------------------

@command("HELP", help="List commands (simulator only)")
def help_(ex, p, now):
    rows = [[code, " ".join(list(c.required) + [f"[{o}]" for o in c.optional]),
             c.help + (" (confirm with ;)" if c.confirm else "")]
            for code, c in COMMANDS.items()]
    return table("AVAILABLE COMMANDS",
                 [("CODE", 8), ("PARAMETERS", 30), ("DESCRIPTION", 1)], rows)
