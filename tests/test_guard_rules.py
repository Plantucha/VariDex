# SPDX-License-Identifier: Apache-2.0
"""Each rule of the genome guard refuses its plant and lets clean text pass."""

import io
import tarfile
import zipfile

import pytest

import guard_rules

VCF_LINE = "##file" + "format=VCFv4.2"
COLUMNS = "#" + "\t".join(("CHROM", "POS", "ID", "REF", "ALT"))
HOME = "/ho" + "me/someone/file"


def rows(form: str, count: int = 21) -> str:
    """Repeat a row form with a running number."""
    return "".join(form.format(n=1000 + n) + "\n" for n in range(count))


def rules(path: str, data: bytes, terms: tuple[str, ...] = ()) -> list[str]:
    """Return the rules that refuse a file."""
    return [finding.rule for finding in guard_rules.check_file(path, data, terms)]


@pytest.mark.parametrize(
    "path",
    [
        "a.vcf",
        "deep/er/A.VCF.GZ",
        "a.g.vcf.bgz",
        "a.bcf",
        "a.bam",
        "a.cram",
        "a.sam",
        "a.ped",
        "a.maf",
        "a.gen",
        "a.fastq.gz",
        "a.fq",
        "a.parquet",
        "a.duckdb",
        "a.zip",
        "a.tar",
        "a.tar.xz",
        "a.gz",
        "a.pdf",
        "a.vcf/readme.txt",
        "tests/made_up/a.vcf",
    ],
)
def test_name_is_refused(path: str) -> None:
    """The guard refuses a forbidden name, in each folder and with capitals."""
    assert any(rule.startswith("name") for rule in rules(path, b"made up\n"))


@pytest.mark.parametrize("path", ["src/make_vcf.py", "docs/target.md", "gz.txt"])
def test_clean_name_passes(path: str) -> None:
    """A name that only looks near can pass."""
    assert rules(path, b"made up\n") == []


@pytest.mark.parametrize(
    "form",
    [
        "rs{n}\t1\t{n}\tAG",
        "rs{n},1,{n},A,G",
        "rs{n} CT",
        '"rs{n}","--"',
        "rs{n}\t0/1",
        "i500{n}\t1\t{n}\tDI",
        "rs{n}(A;G)",
        "| rs{n} | het |",
        '{{"rsid": "rs{n}", "genotype": "AG"}},',
        '{{"rsid": "rs{n}",\n "x": 1,\n "genotype": "AG"}},',
        "rs{n} c/t",
    ],
)
def test_genotype_table(form: str) -> None:
    """The guard refuses more than 20 rows with an rsID and a genotype, and not 20."""
    assert any("rsID" in rule for rule in rules("a.txt", rows(form).encode()))
    assert rules("a.txt", rows(form, 20).encode()) == []


@pytest.mark.parametrize(
    "form",
    [
        "chr1\t{n}\t.\tA\tG\t50\tPASS",
        "1,{n},C,CTT",
        "X {n} {n} g t",
        "chr1:{n}:A:G",
        "1-{n}-A-G",
        "chr7:{n}A>G",
        "chr7:g.{n} A>G",
        "NC_000007.14:g.{n}A>G",
        "chrM\t{n}\tA\t-",
        "chr2\t{n}\t.\tT\t<DEL>",
        "22\t{n}\tAG",
        "22\t{n}\t0/1",
        '{{"chrom": "chr1", "pos": {n}, "ref": "A", "alt": "G"}},',
        '{{"chrom": "chr1",\n "pos": {n},\n "ref": "A",\n "alt": "G"}},',
        "chrom=1 pos={n} ref=A alt=G",
    ],
)
def test_position_table(form: str) -> None:
    """The guard refuses more than 20 rows with a position and alleles, and not 20."""
    assert any("position" in rule for rule in rules("a.txt", rows(form).encode()))
    assert rules("a.txt", rows(form, 20).encode()) == []


def test_json_on_one_line() -> None:
    """The guard counts a table without line breaks too."""
    text = rows('{{"chrom":"1","pos":{n},"ref":"A","alt":"G"}},').replace("\n", "")
    assert any("position" in rule for rule in rules("a.json", text.encode()))


@pytest.mark.parametrize(
    "form",
    [
        "Stage {n} has 3 steps and a limit of 20 lines.",
        "chr{n} 100 200 gene",
        "assert plan({n}, 2) == 'A'",
        "rs{n} is a label only",
        "| `chr1_part` | 1.25, {n} | path/bin |",
    ],
)
def test_clean_rows_pass(form: str) -> None:
    """Usual text and code is no table of a genome."""
    assert rules("a.txt", rows(form, 50).encode()) == []


@pytest.mark.parametrize(
    "header",
    [
        VCF_LINE,
        f'text = "{VCF_LINE}"',
        COLUMNS,
        COLUMNS.replace("\t", " "),
        "# rs" + "id\tchromosome\tposition\tgenotype",
        "RS" + "ID,CHROMOSOME,POSITION,RESULT",
        "# This data file generated " + "by 23andMe at: today",
        "#Ancestry" + "DNA raw data download",
        "GSGT" + " Version,2.0",
    ],
)
def test_header_is_refused(header: str) -> None:
    """One header line is enough."""
    found = rules("a.txt", f"first\n{header}\n".encode())
    assert any("header" in rule for rule in found)


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as file:
        file.writestr("a.txt", "made up")
    return buffer.getvalue()


def _tar() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as file:
        file.addfile(tarfile.TarInfo("a.txt"))
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("data", "word"),
    [
        (_zip(), "zip"),
        (_tar(), "tar"),
        (b"\x1f\x8b\x08\x04rest", "gzip"),
        (b"PAR1rest", "Parquet"),
        (b"12345678DUCKrest", "DuckDB"),
        ("made up".encode("utf-16-le"), "binary"),
        (b"\xff\xfem\x01", "UTF-8"),
    ],
)
def test_packed_data_under_a_clean_name(data: bytes, word: str) -> None:
    """A new name does not hide a packed file, and only text passes."""
    assert any(word in rule for rule in rules("notes.txt", data))


KEY = "0123456789abcdef" * 4
VERSION = "version https://{}.github.com/" + "spec/v1"
POINTER = f"{VERSION.format('git-lfs')}\noid sha256:{KEY}\nsize 12345\n"


@pytest.mark.parametrize(
    "text",
    [
        POINTER,
        POINTER.replace("\n", "\r\n"),
        "\n " + POINTER,
        VERSION.format("git-lfs"),
        VERSION.format("hawser").upper(),
        VERSION.format("git-media"),
        "size 5\noid sha256:" + KEY,
    ],
)
def test_pointer_under_a_clean_name(text: str) -> None:
    """The guard refuses a pointer in each form, and it does not repeat the key."""
    found = rules("notes.txt", text.encode())
    assert found == ["pointer: the content of this file stands outside of git"]


@pytest.mark.parametrize(
    "text",
    [
        "Git LFS is not allowed here. See git-lfs.github.com.",
        "the version https://example.org/spec/v1",
        f"sha256:{KEY}",
        f"oid sha256:{KEY[1:]}",
        "*.txt filter=lfs",
    ],
)
def test_text_about_a_pointer_passes(text: str) -> None:
    """A file can name the program, a checksum and a filter."""
    assert rules("notes.txt", text.encode()) == []


@pytest.mark.parametrize("name", [".gitattributes", "docs/.GitAttributes"])
def test_filter_of_git(name: str) -> None:
    """The guard refuses a filter in each folder. Other attributes pass, also `-filter`."""
    for line in ("*.txt filter=lfs -text", "[attr]big filter=x", "* text filter"):
        found = rules(name, f"* text\n{line}\n*.css text\n".encode())
        assert found == [
            "pointer: a filter can store another content than the file has"
        ]
    for line in ("* text=auto", "*.txt -filter", "*.txt !filter", "filters text"):
        assert rules(name, line.encode()) == []


def test_size_limit() -> None:
    """The guard refuses one byte above 1 MB, and not 1 MB."""
    assert rules("a.txt", b"\n" * 1_000_000) == []
    assert any("size" in rule for rule in rules("a.txt", b"\n" * 1_000_001))


def test_no_folder_and_no_mark_is_an_exception() -> None:
    """The guard refuses a table in each folder, whatever its first line says."""
    table = "# MADE-UP PERSON\n" + rows("rs{n}\tAG")
    for folder in ("tests/made_up", "tests", "docs"):
        assert rules(f"{folder}/a.txt", table.encode()) != []


def page(form: str, join: str, start: str = "", end: str = "") -> tuple[str, str]:
    """Return a table of 30 rows, and the same form with 5 rows."""
    texts = [
        start
        + join.join(form.format(n=5000 + n, g="AG", a="A", b="G") for n in range(count))
        + end
        for count in (30, 5)
    ]
    return texts[0], texts[1]


def columns(first: str, second: str) -> tuple[str, str]:
    """Return a table that holds one column after the other."""
    return tuple(  # type: ignore[return-value]
        "{"
        + first.format(", ".join(str(5000 + n) for n in range(count)))
        + second.format(", ".join(['"AG"'] * count))
        + "}"
        for count in (30, 5)
    )


WHOLE_TEXT = {
    "html rsid, one line": page("<tr><td>rs{n}</td><td>{g}</td></tr>", ""),
    "html rsid, lines": page("<tr>\n<td>rs{n}</td>\n<td>{g}</td>\n</tr>", "\n"),
    "html class": page('<tr><td class="a">rs{n}</td><td><b>{g}</b></td></tr>', ""),
    "html attribute": page('<tr data-rsid="rs{n}" data-gt="{g}"></tr>', ""),
    "html place, one line": page(
        "<tr><td>7</td><td>{n}</td><td>{a}</td><td>{b}</td></tr>", ""
    ),
    "html place, lines": page(
        "<tr>\n<td>7</td>\n<td>{n}</td>\n<td>{a}</td>\n<td>{b}</td></tr>", "\n"
    ),
    "html place, attributes": page(
        '<i data-chrom="7" data-pos="{n}" data-ref="{a}" data-alt="{b}"></i>', ""
    ),
    "html entity": page("<p>chr7:{n}{a}&gt;{b}</p>", ""),
    "html thousands": page("<p>chr7:117,559,{n} {a}&gt;{b}</p>", ""),
    "json map": page('"rs{n}":"{g}"', ",", "{", "}"),
    "json pairs": page('["rs{n}","{g}"]', ",", "[", "]"),
    "json places": page('[7,{n},"{a}","{b}"]', ",", "[", "]"),
    "json places below one chromosome": page('[{n},"{a}","{b}"]', ",", '{"7":[', "]}"),
    "json map of places": page('"{n}":"{a}/{b}"', ",", '{"7":{', "}}"),
    "json escape": page('"7:{n}{a}\\u003e{b}"', ",", "[", "]"),
    "comma list": page("7-{n}-{a}-{b}", ","),
    "underscore list": page("7_{n}_{a}_{b}", ","),
    "sql rsid": page("('rs{n}','{g}')", ",", "INSERT INTO t VALUES ", ";"),
    "sql place": page("('7',{n},'{a}','{b}')", ",", "INSERT INTO t VALUES ", ";"),
    "markdown rsid": page("|rs{n}|{g}|", "\n"),
    "markdown place": page("|7|{n}|{a}|{b}|", "\n"),
    "markdown bold": page("|**rs{n}**|**{g}**|", "\n"),
    "markdown code": page("|`rs{n}`|`{g}`|", "\n"),
    "markdown bold place": page("|**7**|**{n}**|`{a}`|`{b}`|", "\n"),
    "yaml rsid": page("- rsid: rs{n}\n  genotype: {g}", "\n"),
    "yaml rsid, call": page("- rsid: rs{n}\n  genotype: 0/1", "\n"),
    "yaml place": page("- chrom: 7\n  pos: {n}\n  ref: {a}\n  alt: {b}", "\n"),
    "yaml lists": page("- - 7\n  - {n}\n  - {a}\n  - {b}", "\n"),
    "columns of places": columns('"pos": [{}], ', '"gt": [{}]'),
}
RSID_COLUMN = '{"id": [' + ", ".join(f'"rs{n}"' for n in range(5000, 5030)) + "], "
GENOTYPE_COLUMN = '"gt": [' + ", ".join(['"AG"'] * 30) + "]}"


@pytest.mark.parametrize("name", list(WHOLE_TEXT))
def test_table_in_each_layout(name: str) -> None:
    """The guard refuses a table whatever its separators and its lines. 5 rows pass."""
    large, small = WHOLE_TEXT[name]
    assert any("content" in rule for rule in rules("a.txt", large.encode()))
    assert rules("a.txt", small.encode()) == []


def test_columns_of_rsids() -> None:
    """All rsIDs and then all genotypes is a table. Each column alone is none."""
    text = RSID_COLUMN + GENOTYPE_COLUMN
    assert any("column" in rule for rule in rules("a.json", text.encode()))
    assert rules("a.json", GENOTYPE_COLUMN.encode()) == []
    assert rules("a.json", RSID_COLUMN.encode()) == []


@pytest.mark.parametrize(
    "text",
    [
        HOME,
        f"file://{HOME}",
        "/Us" + "ers/someone/file",
        "C:\\Us" + "ers\\someone",
        "someone@" + "example.org",
        "/sr" + "v/data/file",
        "`/mn" + "t/disk`",
        "file:///me" + "dia/disk",
        "review (#" + "33302)",
        "#" + "1234",
        "board " + "post 33302",
        "Board " + "#7",
        "board entry " + "512",
    ],
)
def test_personal_text(text: str) -> None:
    """A path of a computer, an address and a board number: each with its line."""
    assert rules("a.txt", f"first\nsee {text} here\n".encode())[0].endswith("line 2")


@pytest.mark.parametrize(
    "text",
    [
        "noreply@" + "anthropic.com",
        "1+a@" + "users.noreply.github.com",
        "uses: actions/checkout@3d3c42e5",
        "https://example.org/home/page",
        "/home/<user>",
        "/srv/<folder>",
        "a/srv/data",
        "https://example.org/mnt/page",
        "a pull request #123",
        "color: #123456",
        "&#1234;",
        "page.html#1234",
        "#1234ab",
        "a board with 12 places",
    ],
)
def test_allowed_text(text: str) -> None:
    """Addresses that name no person pass."""
    assert rules("a.txt", text.encode()) == []


def test_private_terms_are_found_and_not_repeated() -> None:
    """A term is found in each spelling, in text and in a path."""
    terms = tuple(guard_rules.read_terms("# comment\n\nJane  Q-Public\n"))
    assert terms == ("jane q public",)
    for text in ("JANE q.public", "x jane_Q\tPublic y"):
        found = rules("a.txt", text.encode(), terms)
        assert found == ["private: term number 1 of the private list"]
    (finding,) = guard_rules.check_file("jane-q-public.txt", b"", terms)
    assert "jane" not in finding.where
