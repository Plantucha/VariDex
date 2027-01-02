# SPDX-License-Identifier: Apache-2.0
"""Tests of the count of the unread gene regions and of the view Not checked."""

import json
import threading
from dataclasses import replace
from pathlib import Path

import duckdb
import pytest
from made_genome import Genome
from page_reader import Shown, only

from varidex import config
from varidex.page import book as page_book
from varidex.page import doctor, gaps, html, risks, start, texts, unread, views
from varidex.page.book import Book
from varidex.page.server import UnknownViewError
from varidex.page.unread import Count, Gap, Part, Unread
from varidex.rules import rulebook
from varidex.rules.disease import Link
from varidex.run_folder import RunFolder, StepError

TEXTS = texts.load()
HIDDEN = "MADEUP3"
LINK = Link("MONDO:1", "AD", "Definitive", "Made-up condition", "clingen")
COVERAGE = 'chrom VARCHAR, start BIGINT, "end" BIGINT, state VARCHAR'
CHANGES = (
    "src_pos BIGINT, src_ref VARCHAR, state VARCHAR, filter_pass BOOLEAN, depth INTEGER"
)
TRANSCRIPTS = (
    "transcript VARCHAR, gene_id VARCHAR, biotype VARCHAR, chrom VARCHAR,"
    " canonical BOOLEAN, mane_select BOOLEAN, mane_plus_clinical BOOLEAN, gene VARCHAR"
)
EXONS = (
    "transcript VARCHAR, firsts INTEGER[], lasts INTEGER[], coding_first INTEGER,"
    " coding_last INTEGER"
)
GENE = (
    "disease VARCHAR, disease_id VARCHAR, inheritance VARCHAR, classification VARCHAR"
)
REGIONS = "kind VARCHAR, chrom VARCHAR, first INTEGER, last INTEGER"
# Coding bases: A 110 to 199 and 300 to 349, B 340 to 359, Y 5,000,000 to 5,000,099.
MODEL = [
    ("TA", "GA", "protein_coding", "chr1", True, True, False, "A"),
    ("TA2", "GA", "protein_coding", "chr1", True, False, False, "A"),
    ("TB", "GB", "protein_coding", "chr1", True, False, False, "B"),
    ("TN", "GN", "lncRNA", "chr1", True, False, False, "N"),
    ("TY", "GY", "protein_coding", "chrY", True, True, False, "Y"),
    ("TP", "GP", "protein_coding", "chrY", True, True, False, "P"),
    ("TQ", "GQ", "protein_coding", "chrY", True, True, False, "Q"),
]
PIECES = [
    ("TA", [100, 300], [199, 400], 110, 349),
    ("TA2", [1], [1000], 1, 1000),
    ("TB", [340], [500], 340, 359),
    ("TN", [600], [700], 600, 700),
    ("TY", [5_000_000], [5_000_099], 5_000_000, 5_000_099),
    ("TP", [20_000], [20_099], 20_000, 20_099),
    ("TQ", [57_000_000], [57_000_099], 57_000_000, 57_000_099),
]


def write(path: Path, columns: str, rows: list[tuple[object, ...]]) -> None:
    """Write one small table."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as link:
        link.execute(f"CREATE TABLE made ({columns})")
        if rows:
            marks = ", ".join("?" * len(rows[0]))
            link.executemany(f"INSERT INTO made VALUES ({marks})", rows)  # noqa: S608
        link.table("made").write_parquet(str(path))


class Made:
    """A small run with its databases."""

    def __init__(self, folder: Path) -> None:
        """Write the databases."""
        self.run = folder / "run"
        self.databases = {name: folder / name for name in unread.DATABASES}
        genes = self.databases["genes-ensembl"]
        write(genes / "transcripts.parquet", TRANSCRIPTS, list(MODEL))
        write(genes / "exons.parquet", EXONS, list(PIECES))
        write(
            self.databases["genes-mane"] / "mane.parquet",
            "gene_id VARCHAR, hgnc_id VARCHAR",
            [("GA.3", "HGNC:1"), ("GB.1", "HGNC:2")],
        )
        write(
            self.databases["clingen-validity"] / "validity.parquet",
            f"hgnc_id VARCHAR, {GENE}",
            [("HGNC:1", "Made-up", "MONDO:1", "AD", "Definitive")],
        )
        write(
            self.databases["gencc"] / "gencc.parquet",
            f"hgnc_id VARCHAR, submitter VARCHAR, submission VARCHAR, {GENE}",
            [("HGNC:2", "S", "1", "Weak", "MONDO:2", "AD", "Limited")],
        )
        self.regions([])

    def regions(self, rows: list[tuple[object, ...]]) -> None:
        """Write the hard regions."""
        path = self.databases["giab-stratifications"] / "regions.parquet"
        write(path, REGIONS, rows)

    def read(
        self,
        chrom: str,
        blocks: list[tuple[int, int, str]],
        changes: list[tuple[object, ...]] | None = None,
    ) -> None:
        """Write what the file says about one chromosome."""
        named: list[tuple[object, ...]] = [(chrom, *block) for block in blocks]
        for table, columns, rows in (
            ("coverage", COVERAGE, named),
            ("changes", CHANGES, changes or []),
        ):
            path = self.run / "read" / table / f"chrom={chrom}" / "part.parquet"
            write(path, columns, rows)

    def count(self) -> Count:
        """Count this run."""
        return Unread(self.run, self.databases, rulebook.load()).count()


@pytest.fixture
def small(tmp_path: Path) -> Made:
    """Return a writer for a small run."""
    return Made(tmp_path)


def by_name(count: Count) -> dict[str, tuple[int, int]]:
    """Return the length and the gap of each gene."""
    return {one.name: (one.length, one.unread) for one in count.genes}


def test_count_by_hand(small: Made) -> None:
    """The ends of a block count, and a base in two blocks counts one time."""
    small.read(
        "chr1",
        [
            (1, 110, "not_read"),
            (111, 340, "read_pass"),
            (341, 345, "read_fail"),
            (343, 350, "not_read"),
            (351, 2000, "read_pass"),
        ],
    )
    count = small.count()
    # A: 110 and 341 to 349. B: 341 to 350. The two genes share 340 to 349.
    assert by_name(count) == {"B": (20, 10), "A": (140, 10)}
    assert [one.name for one in count.genes] == ["B", "A"]
    assert count.chromosomes == (Part("chr1", 150, 11),)
    assert count.absent == ("chrY",)
    assert [one.links[0].name for one in count.genes if one.links] == ["Made-up"]


def test_genes_that_overlap(small: Made) -> None:
    """A gene inside another one, or between its two transcripts, changes no length."""
    main = ("protein_coding", "chr1", True, True, False)
    genes = small.databases["genes-ensembl"]
    names = ("X", "Z", "V", "W")
    write(
        genes / "transcripts.parquet",
        TRANSCRIPTS,
        [
            *((f"T{name}", f"G{name}", *main, name) for name in names),
            ("TW2", "GW", "protein_coding", "chr1", False, False, True, "W"),
        ],
    )
    write(
        genes / "exons.parquet",
        EXONS,
        [
            ("TX", [200, 400], [299, 499], 200, 499),
            ("TZ", [1], [1000], 1, 1000),
            ("TV", [1050], [1059], 1050, 1059),
            ("TW", [1001], [1100], 1001, 1100),
            ("TW2", [1090], [1150], 1090, 1150),
        ],
    )
    small.read("chr1", [(1, 2000, "not_read"), (2001, 2100, "read_pass")])
    lengths = {"X": 200, "Z": 1000, "V": 10, "W": 150}
    count = small.count()
    assert by_name(count) == {name: (size, size) for name, size in lengths.items()}
    assert count.chromosomes == (Part("chr1", 1150, 1150),)


@pytest.mark.parametrize(
    ("state", "passed", "bases"),
    [
        ("carried", True, 0),
        ("carried", False, 3),
        ("carried", None, 3),
        ("not_read", True, 3),
        ("not_carried", True, 0),
    ],
)
def test_row_with_a_change(
    small: Made, state: str, passed: bool | None, bases: int
) -> None:
    """A place under a row with a change has its state in the other table."""
    small.read("chr1", [(1, 2000, "read_pass")], [(120, "ACG", state, passed, 9)])
    assert by_name(small.count())["A"] == (140, bases)


@pytest.mark.parametrize(("depth", "bases"), [(0, 1), (None, 1), (1, 0)])
def test_row_without_reads(small: Made, depth: int | None, bases: int) -> None:
    """A row that names a change, with no reads or no depth, is an unread place."""
    row = (120, "A", "not_carried", True, depth)
    small.read("chr1", [(1, 2000, "read_pass")], [row])
    assert by_name(small.count())["A"] == (140, bases)


def test_y_stands_apart(small: Made) -> None:
    """The total leaves Y out, and the ends of Y that equal X count nowhere."""
    small.read("chr1", [(1, 2000, "read_pass")])
    small.read("chrY", [(1, 57_227_415, "not_read")])
    count = small.count()
    assert count.chromosomes[1] == Part("chrY", 100, 100)
    assert not {"P", "Q"} & by_name(count).keys()
    assert count.whole == Part("", 150, 0)
    assert Count(True, (Part("chrY", 100, 100),)).whole is None


def test_file_with_changes_only(small: Made) -> None:
    """A file that names no read place gives no number."""
    assert small.count() == Count(known=False)
    small.read("chr1", [(1, 2000, "not_read")])
    assert small.count() == Count(known=False)


@pytest.mark.parametrize(
    ("regions", "reason"),
    [
        ([], None),
        ([("extreme_gc", "chr1", 110, 114)], "extreme_gc"),
        ([("extreme_gc", "chr1", 110, 113)], None),
        ([("extreme_gc", "chr2", 110, 119)], None),
        (
            [("tandem_repeat", "chr1", 1, 117), ("extreme_gc", "chr1", 1, 118)],
            "extreme_gc",
        ),
        (
            [
                ("extreme_gc", "chr1", 1, 500),
                ("low_mappability", "chr1", 1, 500),
                ("segmental_duplication", "chr1", 1, 500),
            ],
            "segmental_duplication",
        ),
    ],
)
def test_reason(
    small: Made, regions: list[tuple[object, ...]], reason: str | None
) -> None:
    """A kind of region is the reason when it holds for half of the gap."""
    small.read("chr1", [(1, 119, "read_fail"), (120, 2000, "read_pass")])
    small.regions(regions)
    found = {one.name: one.reason for one in small.count().genes}
    assert found == {"A": reason, "B": None}


def counted(book: Book) -> Count:
    """Return the count of the run of the book."""
    for _ in range(40):
        count = book.unread.wait(5)
        if count or book.unread.failed:
            break
    assert count
    return count


def shown(book: Book, name: str) -> list[str]:
    """Return the texts of one part."""
    counted(book)
    return Shown(gaps.part(book, {"part": name})).parts


def put(book: Book, count: Count) -> Book:
    """Return the book with another count."""
    made = Unread(book.run.folder, {}, rulebook.load())
    made.answer, made._thread = count, threading.current_thread()
    return replace(book, unread=made)


def test_page_equals_the_count(book: Book) -> None:
    """Each share on the page is the share of the count."""
    count = counted(book)
    page = gaps.part(book, {"part": "unread"})
    parts = Shown(page).parts
    for one in (*count.chromosomes, *(x for x in count.genes if x.unread)):
        place = parts.index(one.name.removeprefix("chr"))
        assert gaps.share(one, TEXTS) in parts[place : place + 4]
        if one in count.chromosomes:
            assert f'width="{one.share * 100:.2f}"' in page
    assert book.unread.done == book.unread.total == 3
    assert count.whole
    assert only(parts, f"without Y it is {gaps.share(count.whole, TEXTS)}.")


@pytest.mark.parametrize(
    ("missed", "text"),
    [
        (0, "0 %"),
        (1, "less than 0.1 %"),
        (10, "0.1 %"),
        (3200, "32 %"),
        (9999, "more than 99.9 %"),
        (10000, "100 %"),
    ],
)
def test_share(missed: int, text: str) -> None:
    """A small share is never 0, and a large one is never 100."""
    assert gaps.share(Part("", 10000, missed), TEXTS) == text


def test_hidden_gene_stands_in_no_list(
    book: Book, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A gene with a hidden result has no line, and the page tells only the rule."""
    ids = {one.name: one.gene_id for one in counted(book).genes}
    listed = {"genes": [HIDDEN, "MADEUP1"]}
    monkeypatch.setattr(gaps, "first_list", lambda: listed)
    for missed in (0, 200):
        genes = (
            Gap(HIDDEN, 300, missed, ids[HIDDEN], None, (LINK,)),
            Gap("MADEUP1", 300, 30, ids["MADEUP1"], None, (LINK,)),
        )
        other = put(book, Count(True, (Part("chr21", 600, 30 + missed),), (), genes))
        for name in ("unread", "first"):
            closed = gaps.part(other, {"part": name})
            assert HIDDEN not in closed
            assert "MADEUP1" in closed
            assert only(Shown(closed).parts, TEXTS("unread.genes.hidden"))
        # The number is the same, so it does not tell of the gap of the hidden gene.
        assert only(Shown(closed).parts, "1 of the 2 genes that the program")
        other.results.open(on=True)
        for name in ("unread", "first"):
            opened = gaps.part(other, {"part": name})
            assert (HIDDEN in opened) == bool(missed)
            assert TEXTS("unread.genes.hidden") not in opened
        number = 2 if missed else 1
        assert only(Shown(opened).parts, f"{number} of the 2 genes that the program")
        other.results.open(on=False)


def test_no_gene_with_a_gap(book: Book) -> None:
    """An empty table says what it is about, and that the pages hide something."""
    other = put(book, Count(True, (Part("chr21", 600, 0),)))
    assert only(
        Shown(gaps.part(other, {"part": "unread"})).parts,
        TEXTS("unread.genes.none_hidden"),
    )
    other.results.open(on=True)
    assert only(
        Shown(gaps.part(other, {"part": "unread"})).parts, TEXTS("unread.genes.none")
    )


def test_table_keeps_to_genes_with_a_disease(book: Book) -> None:
    """A gene with no proven disease has no line, and the table has an end."""
    genes = [Gap(f"G{x:02}", 100, 99 - x, f"E{x}", None, (LINK,)) for x in range(30)]
    bare = Gap("BARE", 100, 100, "E99", None, ())
    count = Count(True, (Part("chr21", 600, 9),), ("chr1", "chrX"), (bare, *genes))
    parts = Shown(gaps.part(put(book, count), {"part": "unread"})).parts
    assert [x for x in parts if x.startswith("G") and x[1:].isdigit()] == [
        f"G{x:02}" for x in range(gaps.MOST)
    ]
    assert "BARE" not in parts
    assert only(parts, "30 of these genes have a gap")
    assert only(parts, "no table for these chromosomes: 1, X.")


def test_first_genes(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The line counts only the genes of the list, and tells how many it could not."""
    genes = (Gap("A", 100, 50, "E1", None, ()), Gap("B", 100, 0, "E2", None, ()))
    other = put(book, Count(True, (Part("chr21", 200, 50),), (), genes))
    monkeypatch.setattr(gaps, "first_list", lambda: {"genes": ["A", "B", "C"]})
    line = Shown(gaps.part(other, {"part": "first"})).parts
    assert only(line, "1 of the 2 genes that the program could count")
    assert only(line, "could not count 1 of the 3 genes. The largest gaps: A 50 %.")
    monkeypatch.setattr(gaps, "first_list", lambda: {"genes": ["C"]})
    line = Shown(gaps.part(other, {"part": "first"})).parts
    assert only(line, "The program could not count 1 of the 1 genes.")
    assert "0 of" not in " ".join(line)


@pytest.mark.parametrize("name", gaps.PARTS)
def test_unknown_coverage(book: Book, name: str) -> None:
    """A file that names no read place gets a sentence on each view and no number."""
    other = put(book, Count(known=False))
    parts = Shown(gaps.part(other, {"part": name})).parts
    assert only(parts, TEXTS("unread.unknown"))
    assert "%" not in " ".join(parts)


@pytest.mark.parametrize(
    ("name", "only_y"),
    [("unread", False), ("start", True), ("first", False), ("doctor", True)],
)
def test_count_of_chromosome_y_only(book: Book, name: str, only_y: bool) -> None:
    """The file says which places it read, so no view denies it."""
    other = put(book, Count(True, (Part("chrY", 100, 100),)))
    text = " ".join(Shown(gaps.part(other, {"part": name})).parts)
    assert TEXTS("unread.unknown") not in text
    assert (TEXTS("unread.only_y") in text) is only_y


@pytest.mark.parametrize(("info", "known"), [("", False), (";MIN_DP=5", True)])
def test_file_without_a_depth(
    genome: Genome, small: Made, book: Book, info: str, known: bool
) -> None:
    """A file whose blocks give no depth does not say which places it read."""
    size = genome.contigs["chr21"]
    block = genome.row("chr21", 1, ".", "0/0", info=f"END={size}{info}", cells=".:9:.")
    small.run = genome.read(block).folder
    count = small.count()
    assert count.known is known
    parts = Shown(gaps.part(put(book, count), {"part": "first"})).parts
    assert (TEXTS("unread.unknown") in " ".join(parts)) is not known


@pytest.mark.parametrize("name", ["start", "doctor"])
def test_share_on_the_other_views(book: Book, name: str) -> None:
    """Start and the sheet give the share of all chromosomes without Y."""
    whole = counted(book).whole
    assert whole
    assert only(shown(book, name), f"did not read {gaps.share(whole, TEXTS)} of the")


def test_each_view_holds_a_place(book: Book) -> None:
    """Each view has the ring of its part, and no view waits for the count."""
    found = book.results.findings()[0].row["id"]
    pages = {
        "unread": gaps.view(book, {}),
        "start": start.view(book, {}),
        "first": risks.serious(book, {}),
        "doctor": doctor.view(book, {f"pick-{found}": "on"}),
    }
    assert set(pages) == set(gaps.PARTS)
    for name, page in pages.items():
        assert page.count("data-later=") == 1
        assert f'data-later="{name}"' in page
    assert book.unread._thread is None


def test_ring_until_the_end(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The part is a ring while the count runs. Then it is the answer."""
    goes = threading.Event()
    monkeypatch.setattr(gaps, "SECONDS", 0.01)
    count = Count(known=False)
    monkeypatch.setattr(book.unread, "count", lambda: goes.wait(30) and count)
    ring = views.Views(book)({"view": "part", "part": "start"})
    assert set(ring) == {"main"}
    assert 'aria-valuenow="0"' in ring["main"]
    book.unread.done, book.unread.total = 6, 24
    again = gaps.part(book, {"part": "start"})
    assert 'aria-valuenow="25"' in again
    assert 'stroke-dasharray="25 100"' in again
    goes.set()
    assert counted(book) is count
    assert "data-later" not in gaps.part(book, {"part": "start"})


@pytest.mark.parametrize("name", gaps.PARTS)
def test_count_that_fails(
    name: str,
    book: Book,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failed count ends the ring with a reason, and the log names no content."""

    def fail() -> Count:
        raise ValueError("MADEUP1")

    monkeypatch.setattr(book.unread, "count", fail)
    for _ in range(5):
        book.unread.wait(1)
    page = gaps.part(book, {"part": name})
    assert only(Shown(page).parts, TEXTS("unread.failed"))
    assert "data-later" not in page
    assert capsys.readouterr().err == "page: ValueError\n"


@pytest.mark.parametrize("name", [None, 3, "other"])
def test_unknown_part(book: Book, name: object) -> None:
    """The page refuses a part that it does not have."""
    with pytest.raises(UnknownViewError):
        gaps.part(book, {"part": name})


def test_each_kind_has_a_text() -> None:
    """Each reason has its words."""
    assert set(TEXTS.names("unread.reason")) == {*unread.KINDS, "none"}


def test_kinds_that_nobody_looked_at(book: Book) -> None:
    """The fixed list stands on the view before the count ends."""
    parts = Shown(gaps.view(book, {})).parts
    for what, why in TEXTS.rows("unread.kinds.rows"):
        assert parts[parts.index(what) + 1] == why


def test_run_with_another_database(whole_rig: config.Config, done: RunFolder) -> None:
    """The page does not count with another version than the run used."""
    step = done.folder / "annotate" / "step.json"
    before = step.read_text(encoding="utf-8")
    facts = json.loads(before)
    facts["depends_on"]["databases"]["gencc"] = "another"
    step.write_text(json.dumps(facts), encoding="utf-8")
    try:
        with pytest.raises(StepError, match="version of the database gencc"):
            page_book.load(whole_rig, done.folder.name, TEXTS)
    finally:
        step.write_text(before, encoding="utf-8")


def test_chromosomes_without_one_to_count() -> None:
    """With chrY alone no share of the whole genome stands there."""
    only_y = Count(True, (Part("chrY", 100, 100),))
    both = Count(True, (Part("chr1", 100, 25), Part("chrY", 100, 100)))
    sentence = TEXTS(
        "unread.chromosomes.whole", share=gaps.share(both.chromosomes[0], TEXTS)
    )
    assert only_y.whole is None
    for count, there in ((only_y, False), (both, True)):
        parts = Shown(html.join(gaps._chromosomes(count, TEXTS))).parts
        assert any(sentence in part for part in parts) is there
        assert any(TEXTS("unread.chromosomes.about") in part for part in parts)
