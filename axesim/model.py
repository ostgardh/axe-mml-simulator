"""Fictitious exchange data. dump/load carry the changeable state between runs."""
from dataclasses import asdict, dataclass, field



@dataclass
class Cell:
    name: str
    lac: int
    ci: int
    bsic: str
    bcchno: int
    tg: int
    dchno: list
    neighbours: list
    state: str = "ACTIVE"
    bspwrb: int = 43
    bspwrt: int = 43


@dataclass
class MO:
    name: str
    cell: str = ""
    blocked: bool = False


@dataclass
class Device:
    name: str
    route: str          # "" or route names joined with &
    busy: bool = False
    blocked: bool = False
    snt: str = ""
    in_service: bool = True
    misc1: str = ""

    @property
    def routes(self):
        return self.route.split("&") if self.route else []


@dataclass
class Route:
    name: str
    fnc: int
    lvb: int            # blocking supervision limit
    detail: str
    sp: str = ""


@dataclass
class SNT:
    name: str
    sntv: str
    sntp: str = ""
    extp: str = ""
    mg: str = ""
    mode: str = ""
    blocked: bool = False


@dataclass
class Point:
    """CCITT7 signalling point."""
    sp: str
    spid: str = ""
    own: bool = False


@dataclass
class Link:
    """CCITT7 signalling link."""
    ls: str
    slc: int
    st: str
    active: bool = True

    @property
    def name(self):
        return f"{self.ls}/{self.slc}"


@dataclass
class Dip:
    name: str
    blocked: bool = False
    snt: str = ""


@dataclass
class RP:
    number: int
    type: str
    twin: int           # 0 when there is none
    blocked: bool = False
    units: list = field(default_factory=list)


@dataclass
class EM:
    rp: int             # lower RP of the controlling pair
    twin: int
    number: int
    dev: str            # device type and first and last individual
    first: int
    last: int
    blocked: bool = False


@dataclass
class CP:
    UPDATE_SECONDS = 10

    ex: str = "A"       # executive side
    sb_state: str = "WO"    # WO working, SE separated, HA halted, UP updating
    wo_at: float = 0.0  # when an update of the standby side is ready
    fault: str = ""     # faulty board in the standby side
    prepared: bool = False  # REMCI has been given for that board

    @property
    def sb(self):
        return "B" if self.ex == "A" else "A"

    def state(self, now):
        if self.sb_state == "UP" and now.timestamp() >= self.wo_at:
            if self.fault:
                self.sb_state = "HA"    # failed updating
            else:
                self.normalize()
        return self.sb_state

    def normalize(self):
        """Parallel operation, with CP-A executive as is normal."""
        self.sb_state, self.ex = "WO", "A"


@dataclass
class Alarm:
    number: int
    cls: str
    time: str
    key: tuple
    lines: list = field(default_factory=list)


GROUPS = {"cells": Cell, "mos": MO, "devices": Device, "routes": Route, "dips": Dip,
          "rps": RP, "ems": EM, "cps": CP, "snts": SNT, "points": Point, "links": Link}


def apz_data():
    """Settings and logs handled by the commands in apz.py."""
    return {
        "events": [], "event_no": 0, "restart_alarm": False, "cp_events": [],
        "pending": {}, "limits": {},
        "recovery": {"FORLOPPRES": "ACTIVE", "SMALLMINUTES": "4", "LARGEMINUTES": "4",
                     "SMALLNUM": "1", "LARGENUM": "1"},
        "forlopp": {"FLSTATUS": "PASSIVE", "FLECF": "OFF", "FLERROR": "OFF",
                    "FLMODE": "TEST"},
        "duration": None,
        "forlopps": {"H'001B 0000": ["NORMAL", 1, 0], "H'004D 0000": ["NORMAL", 1, 0],
                     "H'031C 0001": ["NORMAL", 12, 6]},
        "acl": {"AMUFAULT": "A1", "SIDEFAULT": "A1", "FANFAULT": "A2",
                "TEMPORARY": "A2", "BITFAULT": "A3"},
        "routine": {"WEEKLY": ["SUN", "0100"], "DAILY": ["-", "0100"]}}


class Exchange:
    def __init__(self, identity="SIMBSC1/R01A"):
        self.identity = identity
        self.alarms = []
        self._alarm_no = 100
        self.apz = apz_data()
        self.local = self.cpt = False   # terminal in local mode, CPT connected
        self.cells, self.mos = {}, {}
        sites = [("STO001", 1001, 0), ("STO002", 1001, 1), ("GBG001", 2001, 2)]
        for site, lac, n in sites:
            names = [site + s for s in "ABC"]
            for s, name in enumerate(names):
                tg = n * 3 + s
                base = 60 + tg * 2
                self.cells[name] = Cell(
                    name, lac, 10001 + n * 10 + s, f"{n + 1}{s}", base, tg,
                    [base + 20], [x for x in names if x != name])
                for mo in [f"RXOTG-{tg}", f"RXOCF-{tg}", f"RXOIS-{tg}",
                           f"RXOTF-{tg}", f"RXOCON-{tg}"]:
                    self.mos[mo] = MO(mo)
                for t in range(2):
                    for kind in ("TRX", "TX", "RX"):
                        mo = f"RXO{kind}-{tg}-{t}"
                        self.mos[mo] = MO(mo, name)
                    for ts in range(8):
                        mo = f"RXOTS-{tg}-{t}-{ts}"
                        self.mos[mo] = MO(mo, name)
        self.routes = {r.name: r for r in [
            Route("MSC1O", 3, 4, "SI=ISUP4"), Route("MSC1I", 3, 4, "SI=ISUP4"),
            Route("RALT", 3, 8, "SI=BSSAP")]}
        self.devices = {}
        for prefix, count, route in [("MALT", 32, "MSC1O"), ("MBLT", 32, "MSC1I"),
                                     ("RALT", 64, "RALT"), ("RBLT", 64, "")]:
            for n in range(count):
                if n % 32 == 0:
                    continue    # time slot 0 carries synchronisation
                name = f"{prefix}-{n}"
                self.devices[name] = Device(
                    name, route, busy=n % 5 == 0, snt=f"ET{prefix}-{n // 32}")
        self.snts, self.dips = {}, {}
        for i, (dip, snt) in enumerate([
                ("0RALT", "ETRALT-0"), ("1RALT", "ETRALT-1"), ("0MALT", "ETMALT-0"),
                ("0MBLT", "ETMBLT-0"), ("RBL2-0", "ETRBLT-0"), ("RBL2-1", "ETRBLT-1")]):
            self.snts[snt] = SNT(snt, "1", sntp=f"XM-0-0-{i + 4}")
            self.dips[dip] = Dip(dip, snt=snt)
        self.points = {p.sp: p for p in [
            Point("2-3390", "SIMBSC1", True), Point("2-3800", "MSC1")]}
        self.links = {x.name: x for x in [
            Link("2-3800", n, f"C7ST2-{n}") for n in range(2)]}
        self.rps = {n: RP(n, t, n + 1 if n % 2 else n - 1) for n, t in
                    [(1, "RPSCB1C"), (2, "RPSCB1C"), (32, "RPG3A"), (33, "RPG3A")]}
        for rp, twin in ((32, 33), (33, 32)):
            self.rps[rp].twin = twin
        self.ems = {}
        for rp, number, dev, first in [
                (1, 0, "MALT", 0), (1, 1, "MBLT", 0),
                (32, 0, "RALT", 0), (32, 1, "RALT", 32),
                (32, 2, "RBLT", 0), (32, 3, "RBLT", 32)]:
            self.ems[f"{rp}-{number}"] = EM(rp, self.rps[rp].twin, number,
                                            dev, first, first + 31)
        self.cps = {"CP": CP()}
        # One fault from the start, so there is something to find.
        self.dips["RBL2-1"].blocked = True
        self.devices["MALT-7"].blocked = True

    def dump(self):
        state = {group: {str(key): asdict(obj)
                         for key, obj in getattr(self, group).items()}
                 for group in GROUPS}
        state["version"] = 2
        state["apz"] = self.apz
        state["alarms"] = [asdict(a) for a in self.alarms]
        state["alarm_no"] = self._alarm_no
        return state

    def load(self, state):
        for group, cls in GROUPS.items():
            if group not in state:
                continue
            objects = getattr(self, group)
            if "version" in state:
                objects.clear()
                for key, saved in state[group].items():
                    objects[int(key) if cls is RP else key] = cls(**saved)
            else:   # version 1 held changes to the built-in objects only
                for key, obj in objects.items():
                    vars(obj).update(state[group].get(str(key), {}))
        self.apz.update(state.get("apz", {}))
        self.alarms = [Alarm(**{**a, "key": tuple(a["key"])}) for a in state["alarms"]]
        self._alarm_no = state["alarm_no"]

    @property
    def cp(self):
        return self.cps["CP"]

    def controller(self, em):
        """Number of the RP in control of the EM, or None."""
        for n in (em.rp, em.twin):
            if n in self.rps and not self.rps[n].blocked:
                return n
        return None

    def em_of(self, device):
        dev, _, n = device.name.rpartition("-")
        for em in self.ems.values():
            if em.dev == dev and em.first <= int(n) <= em.last:
                return em
        return None

    def auto_blocked(self, device):
        """Blocked because the SNT or EM is, or because no RP controls the EM."""
        if device.snt in self.snts and self.snts[device.snt].blocked:
            return True
        em = self.em_of(device)
        return em is not None and (em.blocked or self.controller(em) is None)

    def dip_state(self, dip):
        if dip.blocked:
            return "MBL"
        return "ABL" if dip.snt in self.snts and self.snts[dip.snt].blocked else "WO"

    def trx_up(self, cell, t):
        tg = cell.tg
        return not any(self.mos[m].blocked for m in (
            f"RXOTG-{tg}", f"RXOCF-{tg}", f"RXOTRX-{tg}-{t}",
            f"RXOTX-{tg}-{t}", f"RXORX-{tg}-{t}"))

    def timeslots(self, cell):
        """Yield (trx, ts, channel type, in service)."""
        for t in range(2):
            up = cell.state == "ACTIVE" and self.trx_up(cell, t)
            for ts in range(8):
                kind = "TCH"
                if t == 0 and ts < 2:
                    kind = ("BCCH", "SDCCH")[ts]
                yield t, ts, kind, (
                    up and not self.mos[f"RXOTS-{cell.tg}-{t}-{ts}"].blocked)

    def refresh_alarms(self, now):
        """Raise and cease alarms according to the current state."""
        wanted = {}
        sb_state = self.cp.state(now)
        if sb_state != "WO":
            wanted["CP", self.cp.sb] = ("A2", [
                "CP STATE NOT NORMAL", "SB   SBSTATE",
                f"{self.cp.sb:<5}{sb_state}"])
        if self.cp.fault:
            wanted["CPFAULT", self.cp.sb] = (self.apz["acl"]["SIDEFAULT"], [
                "CP FAULT", "FAULTTYPE  SIDE", f"{'SIDEFAULT':<11}{self.cp.sb}"])
        if self.apz["restart_alarm"]:
            event = self.apz["events"][0]
            wanted["RESTART", event["no"]] = ("A1", [
                "SYSTEM RESTART", "EVENT  RANK", f"{event['no']:<7}{event['rank']}"])
        for dip in self.dips.values():
            state = self.dip_state(dip)
            if state != "WO":
                wanted["DIP", dip.name] = ("A2", [
                    "DIGITAL PATH FAULT SUPERVISION", "DIP      DIPPART  FAULT",
                    f"{dip.name:<18}{state}"])
        for link in self.links.values():
            if not link.active:
                wanted["C7", link.name] = ("A2", [
                    "CCITT7 SIGNALLING LINK FAILURE", "LS        SLC",
                    f"{link.ls:<10}{link.slc}"])
        for route in self.routes.values():
            devs = [d for d in self.devices.values() if route.name in d.routes]
            blocked = sum(d.blocked or self.auto_blocked(d) for d in devs)
            if blocked >= route.lvb:
                wanted["R", route.name] = ("A2", [
                    "BLOCKING SUPERVISION", "R        LVB   NDV   NBLOCK",
                    f"{route.name:<9}{route.lvb:<6}{len(devs):<6}{blocked}"])
        for cell in self.cells.values():
            if cell.state != "ACTIVE":
                continue
            slots = [up for _, _, kind, up in self.timeslots(cell) if kind == "TCH"]
            if not all(slots):
                wanted["CELL", cell.name] = ("A1" if not any(slots) else "A2", [
                    "CELL LOGICAL CHANNEL AVAILABILITY SUPERVISION",
                    "CELL     CHTYPE  AVAIL  DEFINED",
                    f"{cell.name:<9}{'TCH':<8}{sum(slots):<7}{len(slots)}"])
        self.alarms = [a for a in self.alarms if a.key in wanted]
        known = {a.key: a for a in self.alarms}
        for key, (cls, lines) in wanted.items():
            if key in known:
                known[key].cls, known[key].lines = cls, lines
            else:
                self._alarm_no += 1
                self.alarms.append(Alarm(
                    self._alarm_no, cls, now.strftime("%y%m%d   %H%M"), key, lines))
