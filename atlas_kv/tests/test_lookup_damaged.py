"""Tests for atlas_kv.api.lookup on missing, damaged and mismatched KG files."""

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from atlas_kv import api, index
from atlas_kv.tests.build_fakes import TRIPLE_SCHEMA, row, seal_kg, write_kg

# --- missing / broken files ------------------------------------------------------------


def test_no_files_raises_not_built(kg):
    """Fails if missing files raise another error, or the message differs from KG_NOT_BUILT."""
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert isinstance(err.value, NotImplementedError)
    assert str(err.value) == api.KG_NOT_BUILT


@pytest.mark.parametrize("keep", [index.TRIPLES_FILE, index.VECTORS_FILE])
def test_only_one_file_raises_not_built(kg, keep):
    """Fails if a lone triples file or a lone vectors file is treated as built or as mismatch."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    other = index.VECTORS_FILE if keep == index.TRIPLES_FILE else index.TRIPLES_FILE
    (kg_dir / other).unlink()
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_NOT_BUILT


def test_row_count_mismatch(kg):
    """Fails if vectors and triples of different length are served."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row(), row(tail="B")], [[1.0, 0.0]])
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_garbage_vectors_file(kg):
    """Fails if an unreadable .npy leaks a numpy/pickle error or counts as not built."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    (kg_dir / index.VECTORS_FILE).write_bytes(b"not a numpy file at all")
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_parquet_without_tail_column(kg):
    """Fails if a missing column surfaces as a KeyError instead of KG_MISMATCH."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    table = pq.read_table(kg_dir / index.TRIPLES_FILE).drop_columns(["tail"])
    pq.write_table(table, kg_dir / index.TRIPLES_FILE)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_one_dimensional_vectors(kg):
    """Fails if a 1-D vectors array is accepted or crashes with an IndexError."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [1.0, 0.0])
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    "vectors",
    [
        [[NAN, NAN], [NAN, NAN]],
        [[1.0, 0.0], [INF, 1.0], [0.0, 1.0]],
        [[1.0, 0.0], [-INF, 1.0], [0.0, 1.0]],
        [[1.0, 0.0], [0.0, 0.0], [0.0, 1.0]],
    ],
    ids=["all-nan", "plus-inf", "minus-inf", "zero-row"],
)
def test_unusable_vector_values_are_a_mismatch(kg, vectors):
    """Fails if only isnan is checked (misses inf), the norm is not checked (misses a zero row).

    Or if a bad value is served or ranked instead of raising KG_MISMATCH.
    """
    kg_dir, _ = kg
    write_kg(kg_dir, [row(tail=f"T{i}") for i in range(len(vectors))], vectors)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_control_byte_in_vectors_header(kg):
    """Fails if only MemoryError is caught, so the TokenError of a damaged header escapes."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    path = kg_dir / index.VECTORS_FILE
    data = bytearray(path.read_bytes())
    data[data.index(b"'shape': ") + len(b"'shape':")] = 0x01  # outside a string literal
    path.write_bytes(bytes(data))
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_huge_shape_in_vectors_header(kg):
    """Fails if a header shape far larger than the file is allocated or escapes as a raw error."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    path = kg_dir / index.VECTORS_FILE
    raw = path.read_bytes()
    header_end = 10 + int.from_bytes(raw[8:10], "little")
    with path.open("wb") as handle:
        np.lib.format.write_array_header_1_0(
            handle, {"descr": "<f4", "fortran_order": False, "shape": (1, 10**12)}
        )
        handle.write(raw[header_end:])
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_invalid_utf8_in_triples_column(kg):
    """Fails if the UnicodeDecodeError of to_pylist escapes instead of KG_MISMATCH."""
    kg_dir, _ = kg
    table = pa.Table.from_pylist([row(), row(tail="B")], schema=TRIPLE_SCHEMA)
    broken = pa.array([b"\xb6" + h.encode() for h in table.column("head").to_pylist()], pa.binary())
    table = table.set_column(0, "head", broken.view(pa.string()))
    pq.write_table(table, kg_dir / index.TRIPLES_FILE)
    np.save(kg_dir / index.VECTORS_FILE, np.eye(2, dtype=np.float32))
    seal_kg(kg_dir)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_empty_matrix_and_triples_load(kg):
    """Fails if a matrix with 0 rows is rejected (for example by an all-rows norm check on none)."""
    kg_dir, _ = kg
    write_kg(kg_dir, [], np.zeros((0, 2), dtype=np.float32))
    assert api.lookup("suppliers") == []


@pytest.mark.parametrize("content", [None, "not json"], ids=["missing", "not-json"])
def test_missing_or_unreadable_fingerprint(kg, content):
    """Fails if a missing or non-JSON fingerprint file is ignored or leaks a JSON error."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    fingerprint = kg_dir / index.FINGERPRINT_FILE
    if content is None:
        fingerprint.unlink()
    else:
        fingerprint.write_text(content, encoding="utf-8", newline="\n")
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_vectors_from_another_build(kg):
    """Fails if the fingerprint covers the triples alone: swapped vectors of equal shape pass."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row(tail="A"), row(tail="B")], [[1.0, 0.0], [0.0, 1.0]])
    swapped = np.asarray([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32)
    np.save(kg_dir / index.VECTORS_FILE, swapped)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_triples_from_another_build(kg):
    """Fails if the fingerprint covers the vectors alone or only the row count."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row(tail="A"), row(tail="B")], [[1.0, 0.0], [0.0, 1.0]])
    other = pa.Table.from_pylist([row(tail="C"), row(tail="D")], schema=TRIPLE_SCHEMA)
    pq.write_table(other, kg_dir / index.TRIPLES_FILE)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_failed_load_releases_the_vectors_file(kg):
    """Fails if a rejected load keeps kg_vectors.npy mapped, so the rewrite fails on Windows."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row(tail="Old")], [[NAN, NAN]])
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH
    write_kg(kg_dir, [row(tail="New")], [[1.0, 0.0]])
    assert [f.tail for f in api.lookup("suppliers")] == ["New"]


def test_npz_archive_under_the_vectors_name(kg):
    """Fails if an .npz archive saved as kg_vectors.npy escapes as an AttributeError (a 500)."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    with (kg_dir / index.VECTORS_FILE).open("wb") as handle:
        np.savez(handle, vectors=np.asarray([[1.0, 0.0]], dtype=np.float32))
    with pytest.raises(api.KGNotBuiltError, match="do not match"):
        api.lookup("q")


ZIP_HEADER = bytes([0x50, 0x4B, 0x03, 0x04])  # "PK" and the local file header mark


def test_zip_header_without_an_archive(kg):
    """Fails if a vectors file that starts like a zip but is none escapes as BadZipFile."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row()], [[1.0, 0.0]])
    (kg_dir / index.VECTORS_FILE).write_bytes(ZIP_HEADER + b" not really an archive")
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("q")
    assert str(err.value) == api.KG_MISMATCH


def test_date_column_outside_the_python_range_is_a_mismatch(kg):
    """Fails if only UnicodeDecodeError is caught around to_pylist: the OverflowError of a date32
    value beyond year 9999 escapes as a raw error instead of KG_MISMATCH."""
    kg_dir, _ = kg
    table = pa.Table.from_pylist([row()], schema=TRIPLE_SCHEMA)
    table = table.set_column(0, "head", pa.array([2**31 - 1], pa.date32()))
    pq.write_table(table, kg_dir / index.TRIPLES_FILE)
    np.save(kg_dir / index.VECTORS_FILE, np.eye(1, 2, dtype=np.float32))
    seal_kg(kg_dir)
    with pytest.raises(api.KGNotBuiltError) as err:
        api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH


def test_failed_copy_of_the_mapped_vectors_is_a_mismatch_and_releases_the_file(kg, monkeypatch):
    """Fails if only the open of the vectors file is guarded: a MemoryError while copying escapes,
    or it leaves the file mapped so the next build cannot replace it."""
    kg_dir, _ = kg
    write_kg(kg_dir, [row(tail="Old")], [[1.0, 0.0]])

    def out_of_memory(mapped, rows):
        raise MemoryError

    with monkeypatch.context() as patch:
        patch.setattr(index, "_copy_if_valid", out_of_memory)
        with pytest.raises(api.KGNotBuiltError) as err:
            api.lookup("suppliers")
    assert str(err.value) == api.KG_MISMATCH
    write_kg(kg_dir, [row(tail="New")], [[1.0, 0.0]])
    assert [f.tail for f in api.lookup("suppliers")] == ["New"]
