# 0008 — Python folders follow the GRC tree

**Status:** Accepted

`python/soarr/` has one folder per top-level folder of the GRC tree
([ADR-0007](0007-grc-block-tree-and-labels.md)): `common`, `tc`, `tm` and
`utilities`, so a block is found in the same place in both. The tree's
second level (BCH, CLTU, SDLS, …) is not repeated: most of those folders
would hold one or two modules. `tc` and `tm` import from `common`, never
from each other. `__init__.py` still exports every block from
`gnuradio.soarr` itself, so flowgraphs and block YAMLs don't depend on
the folders. PRDs stay together in `docs/prd/`, matched to their block by
name (rejected: next to the code, which would split them from the
architecture and ADRs they are read with).

**Consequence:** `gr_modtool` expects the flat layout, so new blocks are
placed in their folder and registered by hand.
