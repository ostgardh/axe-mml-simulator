"""APZ commands: restarts, software recovery, CP faults and CPT.

Follows the course module "4 APZ 212" (EN/LZT 108 1473 PA2).
"""
import re
from datetime import timedelta

from .commands import (DAYS, Ordered, command, dpwsp, number, require_sb, single, table)
from .mml import MMLError, format_error, not_accepted, unreasonable


def choice(params, name, *values):
    value = single(params, name)
    if value not in values:
        raise unreasonable(value)
    return value


def clock(params, name):
    value = single(params, name)
    if not re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", value):
        raise unreasonable(value)
    return value


def lines(*text):
    return "\n".join([*text, "", "END"])


def log(ex, now, rec, info):
    """Add to the CP EVENT RECORD, newest first."""
    events = ex.apz["cp_events"]
    no = events[0]["no"] + 1 if events else 1
    events.insert(0, {"no": no, "date": f"{now:%y%m%d}", "time": f"{now:%H%M}",
                      "rec": rec, "info": info})
    del events[50:]


# --- System restart and software recovery ---------------------------------

RANKS = ("SMALL", "LARGE", "RELOAD")


def restart(ex, rank, reason, now):
    apz = ex.apz
    apz["event_no"] = apz["event_no"] % 63 + 1
    apz["events"].insert(0, {
        "no": apz["event_no"], "rank": rank, "reason": reason, "side": ex.cp.ex,
        "state": "PARALLEL" if ex.cp.state(now) == "WO" else "SINGLE",
        "date": f"{now:%y%m%d}", "time": f"{now:%H%M}", "active": True})
    del apz["events"][4:]       # four occasions are stored
    apz["restart_alarm"] = True
    log(ex, now, "RESTART", f"{rank} {reason} ORDERED RESTART")
    return Ordered("SYSTEM RESTARTED")


def due_restarts(ex, now):
    """Perform delayed restarts whose time has come."""
    done = []
    for rank, at in list(ex.apz["pending"].items()):
        if now.timestamp() >= at:
            del ex.apz["pending"][rank]
            done.append(restart(ex, rank, "TIME", now))
    return done


@command("SYREI", "RANK", confirm=True, help="System restart (SMALL/LARGE/RELOAD)")
def syrei(ex, p, now):
    return restart(ex, choice(p, "RANK", *RANKS), "COMMAND", now)


EVENT_COLUMNS = [("EVENT", 7), ("TYPE", 8), ("EXPLANATION", 1)]
CODE_COLUMNS = [("EVENT", 7), ("CODE", 8), ("INF1", 8), ("INF2", 8), ("INF3", 8),
                ("INF4", 8), ("SIDE", 6), ("STATE", 10), ("DATE", 8), ("TIME", 6)]


def event_row(e):
    return [e["no"], e["rank"], f"{e['reason']} ORDERED RESTART"]


def code_row(e):
    return [e["no"], "H'9003", *["H'0000"] * 4, e["side"], e["state"], e["date"], e["time"]]


def without_end(text):
    return text.removesuffix("\n\nEND")


@command("SYRIP", optional="LOG SURVEY EVENT", help="Software recovery information")
def syrip(ex, p, now):
    events = ex.apz["events"]
    if len(p) != 1:
        raise format_error()
    if "EVENT" in p:
        no = single(p, "EVENT")
        for e in events:
            if str(e["no"]) == no:
                break
        else:
            raise unreasonable(no)
        e["active"] = False
        head = ("RESTART INFORMATION\n\nSYSTEM VARIANT\nAPZ 21225 R10\n\n"
                f"RANK\n{e['rank']}\n\nREASON\n{e['reason']}\n\n")
        return Ordered(head + without_end(table("", EVENT_COLUMNS, [event_row(e)])).lstrip()
                       + table("", CODE_COLUMNS, [code_row(e)]).replace("\n", "\n\n", 1))
    if p.get("LOG") or p.get("SURVEY"):
        raise format_error()
    if "LOG" in p:
        out = ["SOFTWARE RECOVERY LOG", "", "SYSTEM RESTART AND SOFTWARE ERROR"]
        for e in events:
            out += [" ".join(map(str, event_row(e))), " ".join(map(str, code_row(e))), ""]
        return Ordered(lines(*out))
    rows = [code_row(e) + ["YES" if e["active"] else "NO"] for e in events]
    return Ordered(
        without_end(table("SOFTWARE RECOVERY SURVEY", EVENT_COLUMNS, map(event_row, events)))
        + "\n" + table("", CODE_COLUMNS + [("ACTIVE", 1)], rows))


@command("SYRAE", optional="RECTYPE", help="Cease alarm SYSTEM RESTART")
def syrae(ex, p, now):
    if "RECTYPE" in p:
        choice(p, "RECTYPE", "SYSRESTART", "SOFTERR")
    if p.get("RECTYPE") == ["SOFTERR"] or not ex.apz["restart_alarm"]:
        raise not_accepted(3, "NO ALARM TO CEASE")
    ex.apz["restart_alarm"] = False
    return "EXECUTED"


RECOVERY = {"FORLOPPRES": "FORLOPP RELEASE",
            "SMALLMINUTES": "SMALL SYSTEM RESTART ESCALATION WINDOW",
            "LARGEMINUTES": "LARGE SYSTEM RESTART ESCALATION WINDOW",
            "SMALLNUM": "NUMBER OF SMALL SYSTEM RESTARTS",
            "LARGENUM": "NUMBER OF LARGE SYSTEM RESTARTS"}


@command("SYRAP", optional=" ".join(RECOVERY), help="System recovery actions")
def syrap(ex, p, now):
    out = ["SYSTEM RECOVERY ACTIONS"]
    for name in p or RECOVERY:
        if p.get(name):
            raise format_error()
        out += ["", RECOVERY[name], ex.apz["recovery"][name]]
    return lines(*out)


@command("SYRAC", optional=" ".join(RECOVERY), help="Change system recovery actions")
def syrac(ex, p, now):
    if not p:
        raise format_error()
    new = {}
    for name in p:
        if name == "FORLOPPRES":
            new[name] = choice(p, name, "ACTIVE", "PASSIVE")
        else:
            new[name] = str(number(p, name, 1, 10 if name.endswith("MINUTES") else 5))
    ex.apz["recovery"].update(new)
    return "EXECUTED"


@command("SYRTS", "RANK", "TIME CANCEL", help="Set or cancel delayed restart")
def syrts(ex, p, now):
    rank, pending = choice(p, "RANK", *RANKS), ex.apz["pending"]
    if ("TIME" in p) == ("CANCEL" in p) or p.get("CANCEL"):
        raise format_error()
    if "CANCEL" in p:
        if rank not in pending:
            raise not_accepted(3, "NO PENDING RESTART")
        del pending[rank]
        return "EXECUTED"
    at = clock(p, "TIME")
    due = now.replace(hour=int(at[:2]), minute=int(at[2:]), second=0, microsecond=0)
    if due <= now:
        due += timedelta(days=1)
    pending[rank] = due.timestamp()
    return "EXECUTED"


@command("SYRTP", help="Pending restarts")
def syrtp(ex, p, now):
    rows = [[f"{now.fromtimestamp(at):%H%M}", rank]
            for rank, at in sorted(ex.apz["pending"].items(), key=lambda x: x[1])]
    return table("TIME FOR PENDING RESTART", [("TIME", 6), ("TYPE OF RESTART", 1)],
                 rows or [["NONE"]])


@command("SYELP", help="Software error intensity limits")
def syelp(ex, p, now):
    limits = ex.apz["limits"]
    out = [f"{c:<5}0000 - 2359   {limits.get(str(c), '1000 (DEFAULT VALUE)')}"
           for c in range(16)]
    return lines("LIMITS FOR SOFTWARE ERROR INTENSITY", "", "DCAT TIME          LIMIT", *out,
                 "", f"CURRENT ERROR LIMIT: {limits.get('0', 1000)}",
                 "CURRENT ERROR INTENSITY: 0")


@command("SYELS", "LIMIT DCAT", help="Set software error intensity limit")
def syels(ex, p, now):
    limit, dcat = number(p, "LIMIT", 0, 65535), number(p, "DCAT", 0, 15)
    ex.apz["limits"][str(dcat)] = limit
    return "EXECUTED"


# --- Forlopp --------------------------------------------------------------

FORLOPP = {"FLSTATUS": ("FORLOPP HANDLING", "ACTIVE", "PASSIVE"),
           "FLECF": ("FORLOPP EXECUTION CONTROL FUNCTION (ECF)", "ON", "OFF"),
           "FLERROR": ("FORLOPP ERROR FUNCTION (FLERROR)", "ON", "OFF"),
           "FLMODE": ("FORLOPP MODE", "OPERATION", "TEST")}
INDIVIDUALS = [("CHCHARG", 1, 1, "ACTIVE1"), ("CHMON", 1, 1, "ACTIVE1"),
               ("CHCOOR", 1, 1, "PASSIVE")]


@command("SYFSP", help="Forlopp execution status")
def syfsp(ex, p, now):
    out = ["FORLOPP EXECUTION STATUS"]
    for name, (title, *_) in FORLOPP.items():
        out += ["", title, ex.apz["forlopp"][name]]
    return lines(*out)


@command("SYFSC", optional=" ".join(FORLOPP), confirm=True, help="Change forlopp status")
def syfsc(ex, p, now):
    if not p:
        raise format_error()
    ex.apz["forlopp"].update({n: choice(p, n, *FORLOPP[n][1:]) for n in p})
    return Ordered(syfsp(ex, {}, now))


@command("SYFAP", help="Active forlopps")
def syfap(ex, p, now):
    rows = []
    if ex.apz["forlopp"]["FLSTATUS"] == "ACTIVE":
        rows = [[fid, *data, "H'0000"] for fid, data in ex.apz["forlopps"].items()]
    return Ordered(table("ACTIVE FORLOPPS",
                         [("FORLOPP IDENTITY", 18), ("STATUS", 9), ("NUMACTIND", 11),
                          ("NUMPASSIND", 12), ("FLPROTYPE", 1)], rows or [["NONE"]]))


def forlopp(ex, p):
    value = single(p, "FID")
    m = re.fullmatch(r"H['\u2019]?([0-9A-F]{1,4})-([0-9A-F]{1,4})", value)
    fid = m and f"H'{int(m[1], 16):04X} {int(m[2], 16):04X}"
    if fid not in ex.apz["forlopps"] or ex.apz["forlopp"]["FLSTATUS"] != "ACTIVE":
        raise unreasonable(value)
    return fid


@command("SYFIP", "FID", help="Individuals connected to forlopp")
def syfip(ex, p, now):
    fid = forlopp(ex, p)
    head = lines("INDIVIDUALS CONNECTED TO FORLOPP", "",
                 "FORLOPP-IDENTITY  STATUS   FLPROTYPE",
                 f"{fid:<18}{ex.apz['forlopps'][fid][0]:<9}H'0000")
    return Ordered(without_end(head) + "\n" + table(
        "", [("BLOCK", 10), ("FILENUMBER", 12), ("INDIVIDUAL", 12), ("STATUS", 1)],
        [[b, f, i, s] for b, f, i, s in INDIVIDUALS]))


@command("SYFRI", "FID BLOCK FILENUM IND", confirm=True, help="Release forlopp")
def syfri(ex, p, now):
    fid = forlopp(ex, p)
    ident = tuple(single(p, n) for n in ("BLOCK", "FILENUM", "IND"))
    if ident not in [(b, str(f), str(i)) for b, f, i, _ in INDIVIDUALS]:
        raise not_accepted(4, "INDIVIDUAL NOT CONNECTED TO FORLOPP")
    if ex.apz["forlopps"][fid][0] == "ABORTED":
        raise not_accepted(3, "FORLOPP ALREADY ABORTED")
    ex.apz["forlopps"][fid][0] = "ABORTED"
    return "EXECUTED"


@command("SYFDC", optional="START STOP DURATION ALARM", help="Forlopp duration supervision")
def syfdc(ex, p, now):
    if ("START" in p) == ("STOP" in p) or p.get("START") or p.get("STOP"):
        raise format_error()
    if "STOP" in p:
        if len(p) > 1:
            raise format_error()
        ex.apz["duration"] = None
        return "EXECUTED"
    if "DURATION" not in p:
        raise format_error()
    alarm = choice(p, "ALARM", "YES", "NO") if "ALARM" in p else "NO"
    ex.apz["duration"] = [number(p, "DURATION", 1, 1024), alarm]
    return "EXECUTED"


@command("SYFDP", help="Forlopp duration supervision status")
def syfdp(ex, p, now):
    d = ex.apz["duration"]
    status = ["ACTIVE", "", "DURATION  ALARM", f"{d[0]:<10}{d[1]}"] if d else ["PASSIVE"]
    return lines("FORLOPP DURATION SUPERVISION STATUS", "", *status)


# --- CP hardware ----------------------------------------------------------

RECORDS = ("CP", "MAU", "BITE", "SVC", "FAN", "RPFAULT", "ALARM", "TEST", "RECOVERY",
           "RESTART", "BOARD", "RPBLOCK", "CPRP", "ALL")


@command("DIRCP", "REC", help="CP event record")
def dircp(ex, p, now):
    rec = choice(p, "REC", *RECORDS)
    events = [e for e in ex.apz["cp_events"] if rec in ("ALL", e["rec"])]
    if rec == "CP":
        return Ordered(table(
            "CP EVENT RECORD",
            [("NO", 5), ("DATE", 8), ("TIME", 6), ("ETYPE", 7), ("ACT", 5), ("REP", 5),
             ("BNR", 8), ("CODE", 6), ("INF1", 8), ("INF2", 8), ("DINO", 1)],
            [[e["no"], e["date"], e["time"], 1, 4, "NO", "H'0182", 303, "H'0001",
              "H'000B", 0] for e in events]))
    return Ordered(table(
        "CP EVENT RECORD",
        [("NO", 5), ("DATE", 8), ("TIME", 6), ("REC", 10), ("INFORMATION", 1)],
        [[e["no"], e["date"], e["time"], e["rec"], e["info"]] for e in events]))


ACL_MIN = {"AMUFAULT": "A2", "SIDEFAULT": "A2", "FANFAULT": "A3", "TEMPORARY": "A3",
           "BITFAULT": "A3"}


@command("REACP", help="CP fault alarm classes")
def reacp(ex, p, now):
    return table("CP FAULT ALARM CLASS", [("FAULTTYPE", 13), ("ACL", 6), ("ACLMIN", 1)],
                 [[f, ex.apz["acl"][f], low] for f, low in ACL_MIN.items()])


@command("REACC", "FAULTTYPE ACL", help="Change CP fault alarm class")
def reacc(ex, p, now):
    fault, acl = choice(p, "FAULTTYPE", *ACL_MIN), choice(p, "ACL", "A1", "A2", "A3")
    if acl > ACL_MIN[fault]:
        raise not_accepted(6, f"LOWEST ALARM CLASS IS {ACL_MIN[fault]}")
    ex.apz["acl"][fault] = acl
    return "EXECUTED"


@command("REPCI", confirm=True, help="Diagnose CP fault")
def repci(ex, p, now):
    if not ex.cp.fault:
        return Ordered(lines("CP DIAGNOSIS", "", "TEST RESULT", "NO FAULT"))
    side = ex.cp.sb
    return Ordered(without_end(lines("CP DIAGNOSIS", "", "TEST RESULT", "FAULT", "",
                                     "FAULTTYPE", "PERMANENT")) + "\n" + table(
        "", [("MAG", 10), ("PCB", 10), ("REPLACED", 10), ("REASON", 1)],
        [["CPU", ex.cp.fault, "", ""], [f"RPH-{side}-0", "RPIRS-0", "", ""]]))


@command("REMCI", "MAG PCB", confirm=True, help="Prepare CP board replacement")
def remci(ex, p, now):
    mag, pcb = single(p, "MAG"), single(p, "PCB")
    require_sb(ex, now, "WO", "SE", "HA")
    if not re.fullmatch(r"CPU|RPH.*", mag) or not re.fullmatch(r"[A-Z]+(-[A-Z0-9]+)?", pcb):
        raise unreasonable(f"{mag} {pcb}")
    if mag == "CPU" and pcb[-2:] == f"-{ex.cp.ex}":
        raise not_accepted(4, f"CP SIDE {ex.cp.ex} IS EXECUTIVE")
    ex.cp.sb_state = "HA"
    ex.cp.prepared = pcb == ex.cp.fault
    log(ex, now, "BOARD", f"REMCI {mag} {pcb}")
    return Ordered(table(
        "CP MANUAL INTERVENTION\n\nINTERVENTION PREPARATION\nSUCCESSFUL",
        [("ACTION", 11), ("MAG", 9), ("PCB", 9), ("NOTE", 1)],
        [["POWER OFF", mag, "", ""], ["REPLACE", mag, pcb, "MOVE CABLES TO NEW BOARD"],
         ["POWER ON", mag, "", ""]]))


@command("RECCI", confirm=True, help="CP repair check (after REMCI)")
def recci(ex, p, now):
    cp = ex.cp
    if cp.fault and not cp.prepared:
        return Ordered(lines("CP REPAIR", "", "UNSUCCESSFUL", "FAULT REMAINS"))
    cp.fault, cp.prepared = "", False
    cp.normalize()
    log(ex, now, "BOARD", "RECCI SUCCESSFUL")
    return Ordered(lines("CP REPAIR", "", "SUCCESSFUL"))


@command("DPRTP", help="Routine test schedule")
def dprtp(ex, p, now):
    r = ex.apz["routine"]
    return table("ROUTINE TEST SCHEDULE", [("TYPE", 8), ("DAY", 5), ("TIME", 6), ("BLOCK", 1)],
                 [["WEEKLY", *r["WEEKLY"], "MISTS1D"], ["DAILY", *r["DAILY"], "MISTA1D"]])


@command("DPRTC", "TIME", "DAY", help="Set routine test time (DAY for weekly)")
def dprtc(ex, p, now):
    at = clock(p, "TIME")
    if "DAY" in p:
        ex.apz["routine"]["WEEKLY"] = [choice(p, "DAY", *DAYS), at]
    else:
        ex.apz["routine"]["DAILY"] = ["-", at]
    return "EXECUTED"


@command("SASTP", help="Store utilization")
def sastp(ex, p, now):
    return Ordered(table(
        "STORE UTILIZATION",
        [("STORE", 7), ("NRWA", 11), ("NRWF", 11), ("NRWT", 9), ("NRKW", 1)],
        [["PS", 11826866, 55106364, 175634, 65536], ["RS", 597524, 1497228, 2400, 2048],
         ["DS", 42895320, 218470438, 2875394, 258048]]))


# --- Local mode and CPT ---------------------------------------------------

LOCAL = ("MCLOC", "PTCOI", "PTCOE", "PTSES", "PTSWI", "PTSRI", "PTITI")


def check_mode(ex, code):
    """In local mode only SP commands work, and CPT commands only there."""
    if code in ("HELP", "MCLOC"):
        return
    if (code in LOCAL) != ex.local:
        raise MMLError("COMMAND UNKNOWN", detail=(
            f"{code} ONLY IN LOCAL MODE, USE MCLOC" if code in LOCAL else
            f"{code} NOT IN LOCAL MODE, USE EXIT"))


@command("MCLOC", "USR PSW", help="Enter local mode (any user), EXIT; leaves it")
def mcloc(ex, p, now):
    single(p, "USR"), single(p, "PSW")
    ex.local = True
    return "EXECUTED"


@command("PTCOI", help="Connect to CPT (local mode)")
def ptcoi(ex, p, now):
    if ex.cpt:
        raise not_accepted(3, "CPT ALREADY CONNECTED")
    ex.cpt = True
    return "EXECUTED"


@command("PTCOE", help="Disconnect from CPT (local mode)")
def ptcoe(ex, p, now):
    ex.cpt = False
    return "EXECUTED"


def require_cpt(ex):
    if not ex.cpt:
        raise not_accepted(3, "CPT NOT CONNECTED")


@command("PTSES", confirm=True, help="Separate the standby CP side (CPT)")
def ptses(ex, p, now):
    require_cpt(ex)
    require_sb(ex, now, "WO", "HA")
    ex.cp.sb_state = "SE"
    return dpwsp(ex, p, now)


@command("PTSWI", confirm=True, help="Switch CP sides (CPT)")
def ptswi(ex, p, now):
    require_cpt(ex)
    require_sb(ex, now, "WO", "SE")
    if ex.cp.fault:
        raise not_accepted(4, f"CP SIDE {ex.cp.sb} FAULTY")
    ex.cp.ex = ex.cp.sb
    return dpwsp(ex, p, now)


@command("PTSRI", "RANK", confirm=True, help="System restart (CPT)")
def ptsri(ex, p, now):
    require_cpt(ex)
    return restart(ex, choice(p, "RANK", *RANKS), "CPT", now)


@command("PTITI", "CS", "TEST FORWARD RP", help="Test separated CP side (CPT)")
def ptiti(ex, p, now):
    require_cpt(ex)
    side = choice(p, "CS", "A", "B")
    if side != ex.cp.sb:
        raise not_accepted(4, f"CP SIDE {side} IS EXECUTIVE")
    require_sb(ex, now, "SE")
    return Ordered(lines("CP TEST", "", "TEST RESULT", "FAULT" if ex.cp.fault else "NO FAULT"))


# --- Simulator only -------------------------------------------------------

@command("SIMFLT", help="Cause a fault in the standby CP side (simulator only)")
def simflt(ex, p, now):
    cp = ex.cp
    cp.state(now)
    if cp.fault:
        raise not_accepted(3, "FAULT ALREADY PRESENT")
    cp.sb_state, cp.fault, cp.prepared = "HA", f"SPU-{cp.sb}", False
    log(ex, now, "CP", f"PERMANENT FAULT SIDE {cp.sb}")
    return "EXECUTED"
