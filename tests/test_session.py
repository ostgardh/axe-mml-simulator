import os
import tempfile
import unittest
from datetime import datetime, timedelta

from axesim.mml import MMLError, expand, parse
from axesim.session import Session


class ParserTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse("rxbli:mo=rxotg-1,subord"),
                         ("RXBLI", {"MO": ["RXOTG-1"], "SUBORD": []}))

    def test_expand(self):
        self.assertEqual(expand("MBLT-1&&-3&MBLT-9"),
                         ["MBLT-1", "MBLT-2", "MBLT-3", "MBLT-9"])
        self.assertEqual(expand("UPDR-1&-33&-65&&-66"),
                         ["UPDR-1", "UPDR-33", "UPDR-65", "UPDR-66"])
        self.assertEqual(expand("1&&3"), ["1", "2", "3"])

    def test_bad_syntax(self):
        for text in ("A", "RLCRP:", "RLCRP:CELL=", "RLCRP:CELL=A,CELL=B",
                     "RLCRP:CELL=A&", 'RLCRP:CELL="A'):
            with self.subTest(text), self.assertRaises(MMLError):
                parse(text)


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.s = Session()

    def test_every_simple_print_command(self):
        for c in ("IOEXP", "CACLP", "PLLDP", "DPWSP", "EXRPP", "HELP", "EXEMP:RP=ALL,EM=ALL",
                  "SYRAP", "SYRTP", "SYELP", "SYFSP", "SYFDP", "REACP", "DPRTP",
                  "NTCOP:SNT=ALL", "NTSTP:SNT=ALL", "EXRUP:RP=ALL", "EXDEP:DEV=ALL",
                  "RADEP:DEV=RBLT-1", "RADRP:DEV=RBLT-1", "C7SPP:SP=ALL", "C7LDP:LS=ALL",
                  "C7LTP:LS=2-3800", "C7RSP:DEST=ALL", "MGCEP:CELL=ALL",
                  "RLCRP:CELL=ALL", "RLCRP:CELL=STO001A", "RLSTP:CELL=ALL",
                  "RLDEP:CELL=ALL", "RLCPP:CELL=ALL", "RLCFP:CELL=ALL",
                  "RLNRP:CELL=ALL", "RXMOP:MOTY=RXOTG", "RXMSP:MO=RXOTG-1,SUBORD",
                  "STDEP:DEV=MALT-1&&-9", "STRSP:R=ALL", "EXROP:R=ALL", "DTSTP:DIP=ALL"):
            with self.subTest(c):
                self.assertTrue(self.s.feed(c + ";").endswith("END"))

    def test_faults(self):
        for c, reply in (("XXXXX;", "COMMAND UNKNOWN"), ("RLCRP;", "FORMAT ERROR"),
                         ("RLCRP:CELL=NOPE;", "UNREASONABLE VALUE"),
                         ("RLCRP:FOO=1;", "FORMAT ERROR"), (";", "FORMAT ERROR"),
                         ("BLODE:DEV=MALT-1;", "NOT ACCEPTED")):
            with self.subTest(c):
                self.assertTrue(self.s.feed(c).startswith(reply))

    def test_confirmation(self):
        self.s.feed("RLSTC:CELL=STO001A,STATE=HALTED;")
        self.assertIn("ACTIVE", self.s.feed("RLSTP:CELL=STO001A;"))
        self.assertEqual(self.s.feed(";"), "FORMAT ERROR")  # was cancelled
        self.s.feed("RLSTC:CELL=STO001A,STATE=HALTED;")
        self.assertEqual(self.s.feed(";"), "EXECUTED")
        self.assertIn("HALTED", self.s.feed("RLSTP:CELL=STO001A;"))

    def test_confirmation_is_explained(self):
        self.assertIn("CONFIRM WITH ;", self.s.feed("BLRPI:RP=32;"))
        self.assertIn("NOT EXECUTED YET: BLRPI:RP=32;", self.s.feed(""))
        self.assertIn("CANCELLED: BLRPI:RP=32;", self.s.feed("EXRPP:RP=ALL;"))
        self.s.feed("BLRPI:RP=32;")
        self.s.feed("")
        self.assertEqual(self.s.feed(";"), "ORDERED")
        self.assertIn("MB", self.s.feed("EXRPP:RP=32;"))
        self.assertEqual(self.s.feed("BLRPE:RP=32;"), "ORDERED")

    def test_state_is_remembered(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            first = Session(path)
            for line in ("BLRPI:RP=32;", ";", "RLCPC:CELL=STO001A,BSPWRB=40;",
                         "RLSTC:CELL=GBG001A,STATE=HALTED;", ";",
                         "BLODI:DEV=MALT-1&&-4;", ";", "ALLIP;"):
                first.feed(line)
            second = Session(path)
            self.assertEqual(second.exchange.dump(), first.exchange.dump())
            self.assertIn("MB", second.feed("EXRPP:RP=32;"))
            self.assertIn("HALTED", second.feed("RLSTP:CELL=GBG001A;"))
            self.assertIn("40", second.feed("RLCPP:CELL=STO001A;"))

    def test_cp_states_follow_figure_4_12_and_4_13(self):
        def state(reply):
            return tuple(reply.split("\n")[-3].split())

        def do(text):
            self.s.feed(text)
            return self.s.feed(";")

        self.assertEqual(state(self.s.feed("DPWSP;")), ("NRM", "B", "WO"))
        self.assertEqual(state(do("DPSWI;")), ("AAM", "A", "WO"))
        self.assertEqual(state(do("DPSES;")), ("AAM", "A", "SE-FM"))
        self.assertTrue(do("DPSWI;").startswith("NOT ACCEPTED"))
        self.assertEqual(state(do("DPHAS;")), ("AAM", "A", "HA-FM"))
        self.assertEqual(state(do("DPSES;")), ("AAM", "A", "SE-FM"))
        self.s.feed("ALLIP;")
        self.assertIn("CP STATE NOT NORMAL", self.s.release())
        self.assertEqual(state(self.s.feed("DPPAI;")), ("AAM", "A", "UP"))
        cp = self.s.exchange.cp
        self.assertEqual(cp.state(datetime.now() + timedelta(seconds=11)), "WO")
        self.assertEqual(cp.ex, "A")    # normalized

    def test_cp_fault_repair(self):
        self.run_all(self.s, "SIMFLT;", "ALLIP;")
        self.assertIn("CP FAULT", self.s.release())
        self.s.feed("DPPAI;")
        cp = self.s.exchange.cp
        self.assertEqual(cp.state(datetime.now() + timedelta(seconds=11)), "HA")
        self.run_all(self.s, "RECCI;")
        self.assertIn("FAULT REMAINS", self.s.release())
        self.run_all(self.s, "REPCI;")
        out = self.s.release()
        self.assertIn("SPU-B", out)
        self.assertTrue(out.startswith("EX-A"))
        self.run_all(self.s, "REMCI:MAG=CPU,PCB=SPU-B;", "RECCI;", "DIRCP:REC=CP;", "ALLIP;")
        out = self.s.release()
        self.assertIn("H'0182", out)
        self.assertNotIn("CP FAULT", out)
        self.assertIn("NRM", self.s.feed("DPWSP;"))

    def test_restart_and_recovery(self):
        self.run_all(self.s, "SYREI:RANK=LARGE;", "ALLIP;", "SYRIP:LOG;", "SYRIP:SURVEY;")
        out = self.s.release()
        for text in ("SYSTEM RESTARTED", "SYSTEM RESTART\n", "SOFTWARE RECOVERY LOG",
                     "LARGE   COMMAND ORDERED RESTART", "YES"):
            self.assertIn(text, out)
        self.run_all(self.s, "SYRIP:EVENT=1;", "SYRIP:SURVEY;", "SYRAE;", "ALLIP;")
        out = self.s.release()
        self.assertIn("RESTART INFORMATION", out)
        self.assertNotIn("YES", out)
        self.assertNotIn("SYSTEM RESTART\n", out)
        self.assertTrue(self.s.feed("SYRAE;").startswith("NOT ACCEPTED"))

    def test_delayed_restart(self):
        self.run_all(self.s, "SYRTS:RANK=SMALL,TIME=1500;")
        self.assertRegex(self.s.feed("SYRTP;"), "1500 +SMALL")
        self.s.tick(datetime.now() + timedelta(days=1, minutes=1))
        self.assertIn("SYSTEM RESTARTED", self.s.release())
        self.assertIn("NONE", self.s.feed("SYRTP;"))

    def test_forlopp(self):
        self.run_all(self.s, "SYFAP;")
        self.assertIn("NONE", self.s.release())
        self.run_all(self.s, "SYFSC:FLSTATUS=ACTIVE;", "SYFIP:FID=H'31C-0001;",
                     "SYFRI:FID=H'31C-0001,BLOCK=CHMON,FILENUM=1,IND=1;", "SYFAP;")
        self.assertIn("ABORTED", self.s.release())

    def test_settings(self):
        self.run_all(self.s, "SYRAC:SMALLMINUTES=8;", "SYELS:LIMIT=25,DCAT=3;",
                     "DPRTC:TIME=0230,DAY=MON;", "REACC:FAULTTYPE=SIDEFAULT,ACL=A2;",
                     "SYFDC:START,DURATION=2,ALARM=YES;")
        self.assertIn("\n8\n", self.s.feed("SYRAP:SMALLMINUTES;"))
        self.assertIn("MON  0230", self.s.feed("DPRTP;"))
        self.assertTrue(self.s.feed("REACC:FAULTTYPE=SIDEFAULT,ACL=A3;")
                        .startswith("NOT ACCEPTED"))

    def test_local_mode_and_cpt(self):
        self.assertTrue(self.s.feed("PTCOI;").startswith("COMMAND UNKNOWN"))
        self.run_all(self.s, "MCLOC:USR=SYSTEM,PSW=X;")
        self.assertTrue(self.s.feed("DPWSP;").startswith("COMMAND UNKNOWN"))
        self.s.feed("PTSES;")
        self.assertTrue(self.s.feed(";").startswith("NOT ACCEPTED"))
        self.run_all(self.s, "PTCOI;")
        self.s.feed("PTSES;")
        self.assertIn("SE-FM", self.s.feed(";"))
        self.run_all(self.s, "PTITI:CS=B,TEST=2,FORWARD;")
        self.assertIn("NO FAULT", self.s.release())
        self.run_all(self.s, "PTCOE;")
        self.s.feed("EXIT;")
        self.assertFalse(self.s.done)
        self.assertIn("CP STATE", self.s.feed("DPWSP;"))

    def test_blocked_em_blocks_devices(self):
        self.s.feed("BLEMI:RP=2,EM=0;")
        self.assertEqual(self.s.feed(";"), "ORDERED")
        self.assertIn("EM BLOCKING RESULT", self.s.release())
        self.assertRegex(self.s.feed("STDEP:DEV=MALT-1;"), r"BLOC +ABL")
        self.s.feed("BLEME:RP=1,EM=0;")
        self.assertIn("EM DEBLOCKING RESULT", self.s.release())
        self.assertIn("IDLE", self.s.feed("STDEP:DEV=MALT-1;"))

    def test_rp_blocking_moves_em_control_to_twin(self):
        self.s.feed("BLRPI:RP=32;")
        self.s.feed(";")
        self.assertRegex(self.s.feed("EXEMP:RP=32,EM=0;"), r"RALT-0&&-31 +33 +33 +WO")

    def test_state_file_from_older_version(self):
        old = {"rps": {"32": {"blocked": True}}, "cells": {}, "alarms": [], "alarm_no": 101}
        self.s.exchange.load(old)
        self.assertTrue(self.s.exchange.rps[32].blocked)
        self.assertIn("ETRBLT-0", self.s.exchange.snts)

    def run_all(self, session, *lines):
        for line in lines:
            reply = session.feed(line)
            if "CONFIRM WITH" in reply:
                reply = session.feed(";")
            self.assertIn(reply, ("EXECUTED", "ORDERED"), line)

    def test_define_equipment_and_remember_it(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            s = Session(path)
            self.run_all(
                s, "EXRPI : RP=40 , TYPE=RPALI1E; ! STEB Board! ",
                'EXRUI:RP=40,SUID="9000/CXC 146 05 R1A03";',
                "EXEMI : EQM=UPDR- 0&&-31, RP=40, EM=0;",
                "NTCOI:SNT=ETUPDR-0,SNTP=XM-0-1-2,SNTV=1;",
                "EXDUI:DEV=UPDR-1&&-31,SNT=ETUPDR-0;",
                "C7SPI:SP=2-2302,OWNSP=2-3390;", "C7PNC:SP=2-2302,SPID=TSC2302;",
                "EXROI:R=PSTN1O&PSTN1I,DETY=UPDR,FNC=3,SI=ISUP4,SP=2-2302;",
                "EXDRI:R=PSTN1O&PSTN1I,DEV=UPDR-2&&-31,MISC1=2;")
            self.assertIn("PREPOST", s.feed("STDEP:DEV=UPDR-2;"))
            self.run_all(s, "EXDAI:DEV=UPDR-1&&-31;", "BLODE:DEV=UPDR-1&&-31;")
            self.assertRegex(s.feed("STDEP:DEV=UPDR-2;"), "BLOC +ABL")
            self.run_all(s, "NTBLE:SNT=ETUPDR-0;", "BLEME:EM=0,RP=40;", "BLRPE:RP=40;")
            s = Session(path)
            self.assertRegex(s.feed("STDEP:DEV=UPDR-2;"), "IDLE +PSTN1O&PSTN1I")
            self.assertRegex(s.feed("STRSP:R=PSTN1I;"), r"PSTN1I +30 +0 +30 +0")
            self.assertIn("UPDR-1&&-31", s.feed("NTCOP:SNT=ETUPDR-0;"))
            self.assertIn("146 05", s.feed("EXRUP:RP=40;"))
            # and take it all away again
            for bad in ("EXRPE:RP=40;", "EXROE:R=PSTN1O;", "C7SPE:SP=2-2302;",
                        "NTCOE:SNT=ETUPDR-0;", "EXDUE:DEV=UPDR-2;"):
                s.feed(bad)
                self.assertTrue(s.feed(";").startswith("NOT ACCEPTED"), bad)
            self.run_all(
                s, "BLODI:DEV=UPDR-1&&-31;", "EXDRE:R=PSTN1O&PSTN1I,DEV=UPDR-2&&-31;",
                "EXDAE:DEV=UPDR-1&&-31;", "EXDUE:DEV=UPDR-1&&-31;",
                "EXROE:R=PSTN1O&PSTN1I;", "C7SPE:SP=2-2302;", "NTBLI:SNT=ETUPDR-0;",
                "NTCOE:SNT=ETUPDR-0;", "BLEMI:RP=40,EM=0;", "EXEME:RP=40,EM=0;",
                "BLRPI:RP=40;", "EXRPE:RP=40;")
            self.assertNotIn("RPALI1E", Session(path).feed("EXRPP:RP=ALL;"))

    def test_twin_rp_definition(self):
        self.run_all(self.s, "EXRPI:RP=50,TYPE=RPG3A;", "EXRPI:RP=51,TYPE=RPG3A,RPT=50;")
        self.assertRegex(self.s.feed("EXRPP:RP=50;"), r"50 +MB +RPG3A +51")
        self.assertTrue(self.s.feed("EXRPI:RP=50,TYPE=X;").startswith("NOT ACCEPTED"))

    def test_blocked_snt_blocks_dip_and_devices(self):
        self.run_all(self.s, "NTBLI:SNT=ETRALT-0;")
        self.assertRegex(self.s.feed("NTSTP:SNT=ETRALT-0;"), "BLOC +MBL")
        self.assertIn("ABL", self.s.feed("DTSTP:DIP=0RALT;"))
        self.assertIn("ABL", self.s.feed("STDEP:DEV=RALT-1;"))

    def test_signalling_link(self):
        self.run_all(self.s, "C7LAE:LS=2-3800,SLC=0;")
        self.assertIn("ACC", self.s.feed("C7RSP:DEST=2-3800;").split("\n")[-3])
        self.run_all(self.s, "C7LAE:LS=2-3800,SLC=1;", "ALLIP;")
        self.assertIn("NACC", self.s.feed("C7RSP:DEST=2-3800;"))
        self.assertIn("CCITT7", self.s.release())
        self.run_all(self.s, "C7LAI:LS=2-3800,SLC=0&1;")

    def test_multiline(self):
        self.assertEqual(self.s.feed("RLSTP:"), "")
        self.assertIn("ACTIVE", self.s.feed("CELL=STO001A;"))

    def test_blocking_trx_affects_cell_and_alarms(self):
        self.s.feed("RXBLI:MO=RXOTRX-0-1,SUBORD;")
        self.assertEqual(self.s.feed(";"), "ORDERED")
        self.assertIn("COMMAND EXECUTED", self.s.release())
        self.assertIn("6-12", self.s.feed("RLCRP:CELL=STO001A;"))
        self.assertEqual(self.s.feed("ALLIP;"), "ORDERED")
        self.assertIn("CELL LOGICAL CHANNEL", self.s.release())
        self.s.feed("RXBLE:MO=RXOTRX-0-1,SUBORD;ALLIP;")
        self.assertNotIn("CELL LOGICAL CHANNEL", self.s.release())
        self.assertIn("14-28", self.s.feed("RLCRP:CELL=STO001A;"))

    def test_twin_rps_cannot_both_be_blocked(self):
        self.s.feed("BLRPI:RP=1&2;")
        self.assertTrue(self.s.feed(";").startswith("NOT ACCEPTED"))
        self.s.feed("BLRPI:RP=1;")
        self.assertEqual(self.s.feed(";"), "ORDERED")


if __name__ == "__main__":
    unittest.main()
