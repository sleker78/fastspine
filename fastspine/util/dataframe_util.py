from io import BytesIO
from typing import Any

import polars as pl
from pydantic import BaseModel
from sqlalchemy.engine.result import Row

# Characters invalid in XML 1.0 (excluding tab \x09, LF \x0A, CR \x0D, which are valid) - Excel's
# .xlsx format is XML under the hood, and both xlsxwriter and Excel itself reject/corrupt files
# containing them.
XML_CONTROL_CHARS_PATTERN = r"[\x00-\x08\x0B\x0C\x0E-\x1F]"


def convert_to_df(results: Any) -> pl.DataFrame:
    """Converts SQLAlchemy results to a polars DataFrame."""
    if hasattr(results, "keys"):
        return pl.DataFrame(results.mappings().fetchall())

    if isinstance(results, list) and results:
        if isinstance(results[0], Row):
            return pl.DataFrame([row._mapping for row in results])

        if isinstance(results[0], dict):
            return pl.DataFrame(results)

    raise ValueError("Unsupported result format for DataFrame conversion.")


def map_data_to_model(df: pl.DataFrame, model: type[BaseModel]) -> list[BaseModel]:
    """Converts a polars DataFrame to a list of Pydantic models.

    Polars represents SQL NULLs as `None` directly (unlike pandas, which conflates them with
    `NaN`), so no null-to-None conversion step is needed before instantiating the models.
    """
    return [model(**record) for record in df.to_dicts()]


def polars_to_excel_bytes(export_df: pl.DataFrame, xml_compatibility: bool = True) -> bytes:
    """Converts a Polars DataFrame to an Excel file in bytes."""
    file_stream = BytesIO()
    if xml_compatibility:
        # Clean control characters from string columns
        string_cols = [
            col for col, dtype in zip(export_df.columns, export_df.dtypes, strict=True) if dtype == pl.String
        ]
        if string_cols:
            export_df = export_df.with_columns(
                [pl.col(col).str.replace_all(XML_CONTROL_CHARS_PATTERN, "") for col in string_cols]
            )

    export_df.write_excel(file_stream)

    return file_stream.getvalue()
