import zipfile
from io import BytesIO

import polars as pl
import pytest
from pydantic import BaseModel
from sqlalchemy import create_engine, text

from fastspine.util.dataframe_util import convert_to_df, map_data_to_model, polars_to_excel_bytes
from fastspine.util.files import is_excel_file


@pytest.fixture
def sync_connection():
    """A connection to a fresh in-memory SQLite database with one seeded table."""
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE widgets (name TEXT, count INTEGER)"))
        conn.execute(text("INSERT INTO widgets VALUES ('a', 1), ('b', 2)"))
        conn.commit()
        yield conn
    engine.dispose()


def test_convert_to_df_from_a_result_object(sync_connection):
    """A `Result` object (has `.keys()`/`.fetchall()`) is converted via its own columns."""
    result = sync_connection.execute(text("SELECT name, count FROM widgets ORDER BY name"))

    df = convert_to_df(result)

    assert df.columns == ["name", "count"]
    assert df["name"].to_list() == ["a", "b"]


def test_convert_to_df_from_a_list_of_rows(sync_connection):
    """Regression test: a `list[Row]` (e.g. from `.fetchall()`) must not crash on `Row.keys()`.

    In SQLAlchemy 2, `Row` no longer has a `.keys()` method - only `Row._mapping` does.
    """
    rows = sync_connection.execute(text("SELECT name, count FROM widgets ORDER BY name")).fetchall()

    df = convert_to_df(rows)

    assert df.columns == ["name", "count"]
    assert df["count"].to_list() == [1, 2]


def test_convert_to_df_from_a_list_of_dicts():
    """A plain list of dicts is converted using the first dict's keys as columns."""
    rows = [{"name": "a", "count": 1}, {"name": "b", "count": 2}]

    df = convert_to_df(rows)

    assert df.columns == ["name", "count"]
    assert df["name"].to_list() == ["a", "b"]


def test_convert_to_df_rejects_an_empty_list():
    """An empty list has no shape to infer columns from."""
    with pytest.raises(ValueError, match="Unsupported result format"):
        convert_to_df([])


def test_convert_to_df_rejects_an_unsupported_type():
    """Anything that isn't a `Result`-like object or a list raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported result format"):
        convert_to_df("not a result")


class _Widget(BaseModel):
    name: str
    count: int | None


def test_map_data_to_model_builds_one_model_per_row():
    """Each DataFrame row becomes one model instance with matching fields."""
    df = pl.DataFrame([{"name": "a", "count": 1}, {"name": "b", "count": 2}])

    models = map_data_to_model(df, _Widget)

    assert models == [_Widget(name="a", count=1), _Widget(name="b", count=2)]


def test_map_data_to_model_passes_null_through_as_none():
    """A missing/NULL value (e.g. from a DB NULL) becomes `None`, not a float NaN."""
    df = pl.DataFrame({"name": ["a"], "count": [None]})

    models = map_data_to_model(df, _Widget)

    assert models == [_Widget(name="a", count=None)]


def _shared_strings_xml(xlsx_bytes: bytes) -> str:
    """Extract the raw sharedStrings.xml content from a .xlsx file, where cell text lives."""
    with zipfile.ZipFile(BytesIO(xlsx_bytes)) as archive:
        return archive.read("xl/sharedStrings.xml").decode()


def test_polars_to_excel_bytes_produces_a_valid_xlsx_file():
    """The returned bytes must be recognizable as a real Excel file."""
    df = pl.DataFrame({"name": ["a", "b"]})

    xlsx_bytes = polars_to_excel_bytes(df)

    assert is_excel_file(BytesIO(xlsx_bytes)) is True


def test_polars_to_excel_bytes_strips_xml_control_chars_by_default():
    r"""Regression test: control chars must be removed, not left for xlsxwriter to `_xHHHH_`-escape.

    Without cleaning, xlsxwriter doesn't crash - it silently escapes e.g. `\x00` into the literal
    text `_x0000_`, which then shows up as garbage in the cell when opened in Excel.
    """
    df = pl.DataFrame({"name": ["a\x00b\x0bc"]})

    xlsx_bytes = polars_to_excel_bytes(df, xml_compatibility=True)

    xml = _shared_strings_xml(xlsx_bytes)
    assert "abc" in xml
    assert "_x0000_" not in xml
    assert "_x000B_" not in xml


def test_polars_to_excel_bytes_leaves_control_chars_when_compatibility_is_disabled():
    """With `xml_compatibility=False`, the raw control char is left for xlsxwriter to escape."""
    df = pl.DataFrame({"name": ["a\x00b"]})

    xlsx_bytes = polars_to_excel_bytes(df, xml_compatibility=False)

    xml = _shared_strings_xml(xlsx_bytes)
    assert "_x0000_" in xml


def test_polars_to_excel_bytes_handles_a_dataframe_with_no_string_columns():
    """A purely numeric DataFrame must not crash when looking for string columns to clean."""
    df = pl.DataFrame({"count": [1, 2, 3]})

    xlsx_bytes = polars_to_excel_bytes(df)

    assert is_excel_file(BytesIO(xlsx_bytes)) is True
