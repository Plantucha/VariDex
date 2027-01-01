# 0019: The download of the public databases

**The tool:** `tools/get_db.py`. A person starts it. No step of the program starts a download, and `tools/fetch.py` is
the only module of the repository that can open a connection. A test keeps both.

**What goes out:** the addresses of `tools/public-files.toml` and a general name, `public-file-download`. The tool
reads no config and no genome, and it asks for whole public files only. Only `https` counts, also when a source sends
us to another address.

**Folder:** `<downloads>/<day>/<source>/` with `SHA256SUMS` and `DOWNLOAD.json` (version, licence, checksum of the
source). It appears only after the proof of each file. The same version comes once, and no older folder changes.

**Whole file:** the source names the length, or it sends chunks with a last one. With neither, a cut file looks whole,
so the tool refuses it. `DOWNLOAD.json` names which one it was. The same holds for a page with versions or checksums.

**Checksum:** a wrong one stops. An absent one stops where the table says that the source gives one. The table says
"none" for ClinGen, GenCC and RepeatMasker. Ensembl gives the old 16-bit sum of the command `sum`, which is weak.

**Version:** "newest" for a source that changes by itself. Else the version that the program is built for, so that a
new one comes with a commit. `--check` downloads nothing: exit 0 is current, 1 is old or absent, 2 is "cannot tell".
