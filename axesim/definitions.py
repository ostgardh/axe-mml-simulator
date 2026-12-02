"""Commands that define and connect equipment, routes and signalling."""
import re

from .commands import (command, select, select_ems, select_rps, set_blocked, single,
                       table)
from .mml import format_error, not_accepted, unreasonable
from .model import EM, RP, SNT, Device, Point, Route


def name_in(params, name, pattern):
    value = single(params, name)
    if not re.fullmatch(pattern, value):
        raise unreasonable(value)
    return value


def text(params, name):
    return single(params, name) if name in params else ""


def defined(what):
    return not_accepted(1, f"{what} ALREADY DEFINED")


# --- Regional processors and extension modules ----------------------------

@command("EXRPI", "RP TYPE", "RPT", help="Define regional processor (RPT=twin)")
def exrpi(ex, p, now):
    number, type_ = int(name_in(p, "RP", r"[1-9]\d{0,3}")), single(p, "TYPE")
    if number in ex.rps:
        raise defined(f"RP {number}")
    twin = 0
    if "RPT" in p:
        twin = int(name_in(p, "RPT", r"\d{1,4}"))
        if twin not in ex.rps:
            raise unreasonable(p["RPT"][0])
        if ex.rps[twin].twin:
            raise not_accepted(2, f"RP {twin} ALREADY HAS A TWIN")
        ex.rps[twin].twin = number
        for em in ex.ems.values():
            if em.rp == twin:
                em.twin = number
    ex.rps[number] = RP(number, type_, twin, blocked=True)
    return "EXECUTED"


@command("EXRPE", "RP", confirm=True, help="Remove regional processor")
def exrpe(ex, p, now):
    rps = select_rps(ex, p)
    for r in rps:
        if not r.blocked:
            raise not_accepted(3, f"RP {r.number} NOT BLOCKED")
        if any(r.number in (e.rp, e.twin) for e in ex.ems.values()):
            raise not_accepted(4, f"RP {r.number} HAS EXTENSION MODULES")
    for r in rps:
        del ex.rps[r.number]
        if r.twin in ex.rps:
            ex.rps[r.twin].twin = 0
    return "EXECUTED"


@command("EXRUI", "RP", "SUNAME SUID", help="Define software unit in RP")
def exrui(ex, p, now):
    rps = select_rps(ex, p)
    if "SUNAME" not in p and "SUID" not in p:
        raise format_error()
    unit = " ".join(single(p, n) for n in ("SUNAME", "SUID") if n in p)
    for r in rps:
        if unit in r.units:
            raise defined(f"UNIT IN RP {r.number}")
    for r in rps:
        r.units.append(unit)
    return "EXECUTED"


@command("EXRUP", "RP", help="Software units in RP")
def exrup(ex, p, now):
    return table("RP SOFTWARE UNIT DATA", [("RP", 6), ("TYPE", 10), ("SOFTWARE UNIT", 1)],
                 [[r.number, r.type, u] for r in select_rps(ex, p)
                  for u in r.units or ["NONE"]])


@command("EXEMI", "EQM RP EM", "RPT", help="Define extension module")
def exemi(ex, p, now):
    if not p["EQM"]:
        raise format_error()
    ends = [re.fullmatch(r"(\w+)-(\d+)", p["EQM"][i]) for i in (0, -1)]
    if not all(ends) or ends[0][1] != ends[1][1]:
        raise unreasonable(p["EQM"][0])
    dev, first, last = ends[0][1], int(ends[0][2]), int(ends[1][2])
    if len(p["EQM"]) != last - first + 1:
        raise unreasonable(p["EQM"][0])
    number = int(name_in(p, "EM", r"\d{1,2}"))
    single(p, "RP")
    rp = select_rps(ex, p)[0]
    if "RPT" in p and single(p, "RPT") != str(rp.twin):
        raise unreasonable(p["RPT"][0])
    for e in ex.ems.values():
        if e.number == number and rp.number in (e.rp, e.twin):
            raise defined(f"RP {rp.number} EM {number}")
        if e.dev == dev and first <= e.last and e.first <= last:
            raise not_accepted(5, f"EQM USED BY RP {e.rp} EM {e.number}")
    ex.ems[f"{rp.number}-{number}"] = EM(rp.number, rp.twin, number, dev, first, last,
                                         blocked=True)
    return "EXECUTED"


@command("EXEME", "RP EM", confirm=True, help="Remove extension module")
def exeme(ex, p, now):
    ems = select_ems(ex, p)
    for e in ems:
        if not e.blocked:
            raise not_accepted(3, f"RP {e.rp} EM {e.number} NOT BLOCKED")
    ex.ems = {k: e for k, e in ex.ems.items() if e not in ems}
    return "EXECUTED"


# --- Switching network terminals ------------------------------------------

@command("NTCOI", "SNT SNTV", "SNTP MODE EXTP MG", help="Connect switching network terminal")
def ntcoi(ex, p, now):
    name = name_in(p, "SNT", r"\w+-\d+")
    if ("SNTP" in p) == ("EXTP" in p):
        raise format_error()
    if name in ex.snts:
        raise defined(f"SNT {name}")
    new = SNT(name, name_in(p, "SNTV", r"\d{1,3}"), text(p, "SNTP"), text(p, "EXTP"),
              text(p, "MG"), text(p, "MODE"), blocked=True)
    for s in ex.snts.values():
        if (s.sntp, s.extp, s.mg) == (new.sntp, new.extp, new.mg):
            raise not_accepted(5, f"POSITION USED BY {s.name}")
    ex.snts[name] = new
    return "EXECUTED"


@command("NTCOE", "SNT", confirm=True, help="Disconnect switching network terminal")
def ntcoe(ex, p, now):
    snts = select(p, "SNT", ex.snts)
    for s in snts:
        if not s.blocked:
            raise not_accepted(3, f"{s.name} NOT BLOCKED")
        if any(d.snt == s.name for d in ex.devices.values()):
            raise not_accepted(4, f"{s.name} HAS DEVICES")
    for s in snts:
        del ex.snts[s.name]
    return "EXECUTED"


def device_ranges(names):
    """[A-1, A-2, A-9] -> ['A-1&&-2', 'A-9']"""
    found = []
    for name in names:
        dev, _, n = name.rpartition("-")
        if found and found[-1][0] == dev and found[-1][2] == int(n) - 1:
            found[-1][2] = int(n)
        else:
            found.append([dev, int(n), int(n)])
    return [f"{d}-{a}" if a == b else f"{d}-{a}&&-{b}" for d, a, b in found]


@command("NTCOP", "SNT", help="Switching network terminal connection data")
def ntcop(ex, p, now):
    rows = []
    for s in select(p, "SNT", ex.snts):
        devs = device_ranges(d.name for d in ex.devices.values() if d.snt == s.name)
        rows.append([s.name, s.sntv, s.sntp, " ".join(devs), s.extp, s.mg])
    return table("SWITCHING NETWORK TERMINAL CONNECTION DATA",
                 [("SNT", 13), ("SNTV", 6), ("SNTP", 13), ("DEV", 20), ("EXTP", 13),
                  ("MG", 1)], rows)


@command("NTSTP", "SNT", help="Switching network terminal state")
def ntstp(ex, p, now):
    return table("SWITCHING NETWORK TERMINAL STATE",
                 [("SNT", 13), ("STATE", 7), ("BLSTATE", 1)],
                 [[s.name, "BLOC" if s.blocked else "WO", "MBL" if s.blocked else ""]
                  for s in select(p, "SNT", ex.snts)])


@command("NTBLI", "SNT", confirm=True, help="Block switching network terminal")
def ntbli(ex, p, now):
    return set_blocked(select(p, "SNT", ex.snts), True)


@command("NTBLE", "SNT", help="Deblock switching network terminal")
def ntble(ex, p, now):
    return set_blocked(select(p, "SNT", ex.snts), False)


# --- Devices and routes ---------------------------------------------------

@command("EXDUI", "DEV", "SNT", help="Connect devices to equipment")
def exdui(ex, p, now):
    if not p["DEV"]:
        raise format_error()
    snt = text(p, "SNT")
    if snt and snt not in ex.snts:
        raise unreasonable(snt)
    for name in p["DEV"]:
        if not re.fullmatch(r"\w+-\d+", name):
            raise unreasonable(name)
        if name in ex.devices:
            raise defined(name)
    for name in p["DEV"]:
        ex.devices[name] = Device(name, "", blocked=True, snt=snt, in_service=False)
    return "EXECUTED"


@command("EXDUE", "DEV", confirm=True, help="Disconnect devices from equipment")
def exdue(ex, p, now):
    devs = select(p, "DEV", ex.devices)
    for d in devs:
        if d.in_service:
            raise not_accepted(3, f"{d.name} IN SERVICE")
        if d.route:
            raise not_accepted(4, f"{d.name} CONNECTED TO ROUTE")
    for d in devs:
        del ex.devices[d.name]
    return "EXECUTED"


def set_service(ex, p, value):
    devs = select(p, "DEV", ex.devices)
    for d in devs:
        if d.in_service == value:
            raise not_accepted(3, f"{d.name} {'ALREADY' if value else 'NOT'} IN SERVICE")
        if not value and not d.blocked:
            raise not_accepted(3, f"{d.name} NOT BLOCKED")
    for d in devs:
        d.in_service = value
    return "EXECUTED"


@command("EXDAI", "DEV", help="Take devices into service")
def exdai(ex, p, now):
    return set_service(ex, p, True)


@command("EXDAE", "DEV", confirm=True, help="Take devices out of service")
def exdae(ex, p, now):
    return set_service(ex, p, False)


@command("EXROI", "R DETY FNC", "SI SP", help="Define route(s)")
def exroi(ex, p, now):
    fnc = int(name_in(p, "FNC", r"\d{1,2}"))
    sp = text(p, "SP")
    if not p["R"] or len(p["R"]) > 2:
        raise format_error()
    if sp and sp not in ex.points:
        raise unreasonable(sp)
    for name in p["R"]:
        if not re.fullmatch(r"[A-Z0-9]{1,7}", name) or name == "ALL":
            raise unreasonable(name)
        if name in ex.routes:
            raise defined(f"ROUTE {name}")
    detail = "  ".join(f"{n}={single(p, n)}" for n in ("DETY", "SI", "SP") if n in p)
    for name in p["R"]:
        ex.routes[name] = Route(name, fnc, 4, detail, sp)
    return "EXECUTED"


@command("EXROE", "R", confirm=True, help="Remove route(s)")
def exroe(ex, p, now):
    routes = select(p, "R", ex.routes)
    for r in routes:
        if any(r.name in d.routes for d in ex.devices.values()):
            raise not_accepted(4, f"ROUTE {r.name} HAS DEVICES")
    for r in routes:
        del ex.routes[r.name]
    return "EXECUTED"


@command("EXDRI", "R DEV", "MISC1 MISC2", help="Connect devices to route(s)")
def exdri(ex, p, now):
    if len(p["R"]) > 2:
        raise format_error()
    routes, devs = select(p, "R", ex.routes), select(p, "DEV", ex.devices)
    misc1 = name_in(p, "MISC1", r"\d{1,5}") if "MISC1" in p else None
    text(p, "MISC2")
    for d in devs:
        if d.route:
            raise not_accepted(5, f"{d.name} ALREADY CONNECTED TO {d.route}")
    for i, d in enumerate(devs):
        d.route = "&".join(r.name for r in routes)
        d.misc1 = str(int(misc1) + i) if misc1 else ""
    return "EXECUTED"


@command("EXDRE", "R DEV", confirm=True, help="Disconnect devices from route(s)")
def exdre(ex, p, now):
    routes, devs = select(p, "R", ex.routes), select(p, "DEV", ex.devices)
    names = "&".join(r.name for r in routes)
    for d in devs:
        if d.route != names:
            raise not_accepted(5, f"{d.name} NOT CONNECTED TO {names}")
        if not d.blocked:
            raise not_accepted(3, f"{d.name} NOT BLOCKED")
    for d in devs:
        d.route, d.misc1 = "", ""
    return "EXECUTED"


@command("EXDEP", "DEV", help="Device data")
def exdep(ex, p, now):
    return table("DEVICE DATA",
                 [("DEV", 14), ("R", 16), ("SNT", 13), ("MISC1", 1)],
                 [[d.name, d.route, d.snt, d.misc1]
                  for d in select(p, "DEV", ex.devices)])


@command("RADEP", "DEV", help="SNT of device")
def radep(ex, p, now):
    return table("DEVICE CONNECTION DATA", [("DEV", 14), ("SNT", 1)],
                 [[d.name, d.snt or "NONE"] for d in select(p, "DEV", ex.devices)])


@command("RADRP", "DEV", help="RP and EM of device")
def radrp(ex, p, now):
    rows = []
    for d in select(p, "DEV", ex.devices):
        em = ex.em_of(d)
        rows.append([d.name] + ([em.rp, em.twin or "", em.number] if em else ["NONE"]))
    return table("DEVICE RP DATA", [("DEV", 14), ("RP", 6), ("RPT", 6), ("EM", 1)], rows)


# --- CCITT7 signalling ----------------------------------------------------

@command("C7SPP", "SP", help="Signalling point data")
def c7spp(ex, p, now):
    return table("CCITT7 SIGNALLING POINT DATA", [("SP", 12), ("SPID", 10), ("TYPE", 1)],
                 [[x.sp, x.spid, "OWNSP" if x.own else "SP"]
                  for x in select(p, "SP", ex.points)])


@command("C7SPI", "SP", "OWNSP", help="Define signalling point")
def c7spi(ex, p, now):
    sp = name_in(p, "SP", r"[0-3]-\d{1,5}")
    if "OWNSP" in p:
        own = ex.points.get(single(p, "OWNSP"))
        if own is None or not own.own:
            raise unreasonable(p["OWNSP"][0])
    if sp in ex.points:
        raise defined(f"SP {sp}")
    ex.points[sp] = Point(sp)
    return "EXECUTED"


@command("C7SPE", "SP", confirm=True, help="Remove signalling point")
def c7spe(ex, p, now):
    points = select(p, "SP", ex.points)
    for x in points:
        if x.own or any(y.ls == x.sp for y in ex.links.values()) or any(
                r.sp == x.sp for r in ex.routes.values()):
            raise not_accepted(4, f"SP {x.sp} IN USE")
    for x in points:
        del ex.points[x.sp]
    return "EXECUTED"


@command("C7PNC", "SPID", "SP OWNSP", help="Name signalling point")
def c7pnc(ex, p, now):
    if ("SP" in p) == ("OWNSP" in p):
        raise format_error()
    name = "SP" if "SP" in p else "OWNSP"
    point = ex.points.get(single(p, name))
    if point is None or point.own != (name == "OWNSP"):
        raise unreasonable(p[name][0])
    spid = name_in(p, "SPID", r"[A-Z0-9]{1,7}")
    if any(x.spid == spid for x in ex.points.values()):
        raise defined(f"SPID {spid}")
    point.spid = spid
    return "EXECUTED"


def select_links(ex, p):
    if "SLC" not in p and p["LS"] == ["ALL"]:
        return list(ex.links.values())
    names = {y.ls for y in ex.links.values()}
    if not p["LS"]:
        raise format_error()
    for ls in p["LS"]:
        if ls not in names:
            raise unreasonable(ls)
    if "SLC" in p:
        by_slc = {str(y.slc): y for y in ex.links.values() if y.ls == single(p, "LS")}
        return select(p, "SLC", by_slc)
    return [y for y in ex.links.values() if y.ls in p["LS"]]


def spid(ex, sp):
    return ex.points[sp].spid if sp in ex.points else ""


@command("C7LDP", "LS", help="Signalling link set data")
def c7ldp(ex, p, now):
    return table("CCITT7 LINK SET DATA", [("LS", 12), ("SPID", 10), ("SLC", 5), ("ST", 1)],
                 [[y.ls, spid(ex, y.ls), y.slc, y.st] for y in select_links(ex, p)])


@command("C7LTP", "LS", help="Signalling link set state")
def c7ltp(ex, p, now):
    return table("CCITT7 LINK SET STATE",
                 [("LS", 12), ("SPID", 10), ("SLC", 5), ("STATE", 1)],
                 [[y.ls, spid(ex, y.ls), y.slc, "ACTIVE" if y.active else "INACTIVE"]
                  for y in select_links(ex, p)])


@command("C7RSP", "DEST", help="Signalling route set state")
def c7rsp(ex, p, now):
    rows = []
    for x in select(p, "DEST", {k: v for k, v in ex.points.items() if not v.own}):
        up = any(y.ls == x.sp and y.active for y in ex.links.values())
        rows.append([x.sp, x.spid, "ACC" if up else "NACC"])
    return table("CCITT7 ROUTE SET DATA", [("DEST", 12), ("SPID", 10), ("DST", 1)], rows)


def set_active(ex, p, value):
    links = select_links(ex, p)
    for y in links:
        if y.active == value:
            raise not_accepted(3, f"LS {y.ls} SLC {y.slc} {'ALREADY' if value else 'NOT'} ACTIVE")
    for y in links:
        y.active = value
    return "EXECUTED"


@command("C7LAI", "LS SLC", help="Activate signalling link")
def c7lai(ex, p, now):
    return set_active(ex, p, True)


@command("C7LAE", "LS SLC", confirm=True, help="Deactivate signalling link")
def c7lae(ex, p, now):
    return set_active(ex, p, False)


# --- Cells in the MSC -----------------------------------------------------

@command("MGCEP", "CELL", help="MT cell data")
def mgcep(ex, p, now):
    return table("MT CELL DATA", [("CELL", 10), ("CGI", 1)],
                 [[c.name, f"240-99-{c.lac}-{c.ci}"] for c in select(p, "CELL", ex.cells)])
