"""Collation for ordering text keys: byte order, the same as Python's code-point order.

Keyset pages over text keys (graph ids) sort and compare with `COLLATE "C"`, so the Postgres
repositories page exactly like their memory twins whatever the database's default collation
(which may, for example, sort `a_c` after `ab`). UTF-8 byte order is code-point order.
"""

BYTE_ORDER = "C"
