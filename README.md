# AXE MML-simulator

En simulator av Ericsson AXE:s MML-dialog. Kräver bara Python 3.9 eller senare.

    python3 -m axesim                # interaktivt
    python3 -m axesim < kommandon.txt
    python3 -m axesim --reset        # glöm sparat tillstånd
    python3 -m axesim --state FIL    # annan tillståndsfil
    python3 -m unittest              # tester

| Inmatning | Betydelse |
|---|---|
| `KOD:PAR=värde,PAR=värde;` | kommando, får delas på flera rader |
| `&` / `&&` | flera värden / intervall: `DEV=MALT-1&&-9` |
| `! text !` | kommentar |
| `;` | bekräftar ett kommando som ekats tillbaka |
| Ctrl-D | hämtar utskrifter efter `ORDERED` |
| Ctrl-C | avbryter inmatningen |
| `HELP;` / `EXIT;` | kommandolista (finns bara i simulatorn) / avsluta |

Exempel:

    RLCRP:CELL=STO001A;
    RXBLI:MO=RXOTRX-0-1,SUBORD;
    ;
    ALLIP;

All data är påhittad. Tillståndet sparas i `~/.axesim.json` efter varje kommando.
`DP*`, `SY*`, `RE*`, `PT*` och `DIRCP` följer kursmodulen "APZ 212". Övriga utskriftsformat
och alla felkoder efterliknar AXE men är inte verifierade mot Ericssons dokumentation.

`SIMFLT;` (finns bara i simulatorn) skapar ett CP-fel att felsöka med `REPCI`, `REMCI` och
`RECCI`. `MCLOC:USR=x,PSW=y;` öppnar lokalt läge för CPT-kommandon, `EXIT;` lämnar det.
