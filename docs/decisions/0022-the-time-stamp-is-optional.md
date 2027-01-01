# 0022: the time stamp is optional

**Stemplat** is a separate tool. It writes a signed record of the files of a run, and the records form a chain.
VariDex copies no code of it.

**Off by default.** The table `[stemplat]` of the config names the program and its store. `tools/get_db.py` has the
options `--stemplat` and `--stamps`. With none of them, or with no such tool on the computer, one line says so.

**Two records for each step.** The first one names each `SOURCE.json` of the databases, before the step starts. The
last one names each file that the step wrote. For a download, it names the two files that hold the checksums.

**The genome file is in no record.** `step.json` of `read` holds its checksum, and the last record of `read` holds the
checksum of `step.json`.

**No network.** VariDex never gives the options `--send` and `--block`. A person sends the stamp of the newest record
with Stemplat itself. Before that, a record shows only what this computer says.

**A fault of a stamp stops no run.** The result does not depend on it. The line on the screen gives the reason.
