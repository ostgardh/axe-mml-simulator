# AXE MML simulator

Unofficial simulator of the Ericsson AXE MML command line, for training.
Not affiliated with Ericsson. Requires only Python 3.9 or later.

    python3 -m axesim                # interactive
    python3 -m axesim < commands.txt
    python3 -m axesim --reset        # forget the saved state
    python3 -m axesim --state FILE   # use another state file
    python3 -m axesim --baud 9600    # line speed, default 2400, 0 for no delay
    python3 -m unittest              # run the tests

| Input | Meaning |
|---|---|
| `CODE:PAR=value,PAR=value;` | command, may span several lines |
| `&` / `&&` | several values / range: `DEV=MALT-1&&-9` |
| `! text !` | comment |
| `;` | confirms a command that has been echoed back |
| Ctrl-D | fetches printouts after `ORDERED` |
| Ctrl-C | cancels the input or skips the rest of a printout |
| `HELP;` / `EXIT;` | list commands (simulator only) / leave |

Example:

    RLCRP:CELL=STO001A;
    RXBLI:MO=RXOTRX-0-1,SUBORD;
    ;
    ALLIP;

`SIMFLT;` (simulator only) causes a CP fault to troubleshoot with `REPCI`, `REMCI` and
`RECCI`. `MCLOC:USR=x,PSW=y;` enters local mode for CPT commands, `EXIT;` leaves it.

All data is fictitious. The state is saved in `~/.axesim.json` after each executed command.

The `DP*`, `SY*`, `RE*`, `PT*` and `DIRCP` commands are based on the course module
"APZ 212", with some simplifications. Other printout formats and all fault codes imitate
AXE but have not been verified against Ericsson documentation.
