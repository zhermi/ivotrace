"""Schema catalog: known datasets and their columns.

A catalog comes from three sources, in decreasing order of precedence:

1. the file passed with ``--schema`` (YAML or JSON),
2. ``CREATE TABLE`` statements and other definitions found in the analyzed code,
3. nothing: the columns of a dataset are then unknown.

The catalog is keyed by dataset id, so names are normalized before lookup.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class CatalogError(ValueError):
    """Raised when a catalog file is invalid."""


@dataclass(frozen=True)
class ColumnSchema:
    """A column known from a catalog or a definition."""

    name: str
    data_type: str | None = None


@dataclass(frozen=True)
class TableSchema:
    """The ordered columns of a dataset."""

    dataset_id: str
    columns: tuple[ColumnSchema, ...]
    source: str = "catalog"
    """'catalog' when supplied by the user, 'code' when derived from the analyzed code."""

    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def find(self, name: str) -> ColumnSchema | None:
        for col in self.columns:
            if col.name == name:
                return col
        return None


@dataclass
class Catalog:
    """Known table schemas, keyed by dataset id."""

    tables: dict[str, TableSchema] = field(default_factory=dict)
    default_schema: str | None = None
    """Schema used to qualify unqualified table names, e.g. ``sales``."""

    def get(self, dataset_id: str) -> TableSchema | None:
        return self.tables.get(dataset_id)

    def with_definitions(self, definitions: Iterable[TableSchema]) -> Catalog:
        """Return a copy where ``definitions`` fill in datasets the catalog does not describe."""
        tables = dict(self.tables)
        for table in definitions:
            existing = tables.get(table.dataset_id)
            if existing is None or existing.source == "code":
                tables[table.dataset_id] = table
        return Catalog(tables=tables, default_schema=self.default_schema)

    def user_tables(self) -> dict[str, TableSchema]:
        return {k: v for k, v in self.tables.items() if v.source == "catalog"}


RawCatalog = Mapping[str, Any]
"""The parsed content of a catalog file, before name normalization."""


def load_catalog_file(path: Path) -> RawCatalog:
    """Read a YAML or JSON catalog file and check its structure.

    The expected structure is::

        default_schema: sales          # optional
        tables:
          sales.orders:                # qualified name, as written in SQL
            columns:                   # or directly the list / mapping below
              - id: integer            # name: type
              - amount                 # name only
          sales.customers: [id, name]  # list of names
          sales.products: {id: int, label: text}
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CatalogError(f"cannot read schema catalog {path}: {exc.strerror or exc}") from exc
    try:
        data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise CatalogError(f"schema catalog {path} is not valid YAML/JSON: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise CatalogError(f"schema catalog {path}: top level must be a mapping with 'tables'")
    unknown = set(data) - {"tables", "default_schema", "dialect"}
    if unknown:
        raise CatalogError(
            f"schema catalog {path}: unknown key(s) {', '.join(sorted(unknown))}; "
            "expected 'tables', 'default_schema' or 'dialect'"
        )
    tables = data.get("tables", {})
    if not isinstance(tables, dict):
        raise CatalogError(f"schema catalog {path}: 'tables' must map table names to columns")
    for name, spec in tables.items():
        _columns_from_spec(str(name), spec, path)
    return data


def _columns_from_spec(name: str, spec: Any, path: Path) -> list[ColumnSchema]:
    if isinstance(spec, dict) and "columns" in spec:
        spec = spec["columns"]
    columns: list[ColumnSchema] = []
    if isinstance(spec, dict):
        for col, data_type in spec.items():
            columns.append(ColumnSchema(str(col), None if data_type is None else str(data_type)))
    elif isinstance(spec, list):
        for item in spec:
            if isinstance(item, str):
                columns.append(ColumnSchema(item))
            elif isinstance(item, dict) and len(item) == 1:
                ((col, data_type),) = item.items()
                columns.append(
                    ColumnSchema(str(col), None if data_type is None else str(data_type))
                )
            else:
                raise CatalogError(
                    f"schema catalog {path}: table '{name}': each column must be a name "
                    f"or a single 'name: type' pair, got {item!r}"
                )
    else:
        raise CatalogError(
            f"schema catalog {path}: table '{name}' must have a list or mapping of columns"
        )
    return columns


def build_catalog(
    raw: RawCatalog | None,
    to_dataset_id: Callable[[str], str],
    normalize_column: Callable[[str], str],
    default_schema: str | None = None,
) -> Catalog:
    """Build a :class:`Catalog` from raw content, normalizing names with the given functions.

    ``to_dataset_id`` turns a qualified name as written in SQL into a dataset id;
    parsers provide it because naming rules depend on the language and dialect.
    """
    if raw is None:
        return Catalog(default_schema=default_schema)
    tables: dict[str, TableSchema] = {}
    for name, spec in (raw.get("tables") or {}).items():
        columns = _columns_from_spec(str(name), spec, Path("<catalog>"))
        dataset_id = to_dataset_id(str(name))
        tables[dataset_id] = TableSchema(
            dataset_id=dataset_id,
            columns=tuple(ColumnSchema(normalize_column(c.name), c.data_type) for c in columns),
            source="catalog",
        )
    schema = raw.get("default_schema", default_schema)
    return Catalog(tables=tables, default_schema=None if schema is None else str(schema))
