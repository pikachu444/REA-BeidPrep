These fixtures use independent synthetic inputs. No vendor geometry, material database, binary, source code or UI asset is included.

- `independent-input-original-writer.beid`: the actual original Beid format writer saved five manually constructed nodes, two tetrahedra, independent part/display settings and nested test settings.
- `independent-raw-original-writer.beid`: the actual original format writer saved an independently constructed Starter, one CRLF node include and an Engine. Its raw native reader used an independent empty template registry.
- `independent-dyna-original-results.json`: three independently constructed fixed-column LS-DYNA inputs and their actual original converter outputs. Comparison checks node IDs, coordinates, native element families, connectivity and part IDs.

Executable oracle harnesses and binary provenance remain in the private analysis workspace. Product tests consume data observations only. These small cases establish the tested boundary, not whole-program equivalence.
