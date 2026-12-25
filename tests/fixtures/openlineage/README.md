# OpenLineage JSON Schemas (vendored)

These files are unmodified copies of the official OpenLineage specification,
used only by the test suite to validate the events produced by
`ivotrace export --format openlineage`, without network access.

| File | Source |
| --- | --- |
| `OpenLineage.json` | https://openlineage.io/spec/2-0-2/OpenLineage.json |
| `SchemaDatasetFacet.json` | https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json |
| `ColumnLineageDatasetFacet.json` | https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json |

Copyright The OpenLineage Authors, licensed under the Apache License 2.0 (copy
in [LICENSE](LICENSE), source:
https://github.com/OpenLineage/OpenLineage/blob/main/LICENSE). They are not
part of the IvoTrace package.

To update them, download the new versions to this folder and run the tests.
