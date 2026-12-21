# Dimension compatibility verification

The fictional freight dataset contained 270 eight-dimensional records across routes, depots and retired. The launcher created the separate Pinecone document index `pc-audit-d8`. It excluded one zero vector locally, uploaded and fetched the other 269 records across three fresh namespaces and reported 27 fetch read units in three responses. This figure covers fetches only. The original four-dimensional index was outside the upload targets.

The review date was 2026-06-30. The 3,099 application events stayed local and had no returned-record counts. With persistent mode the nine finding identities, severities, behavioral baselines and actor scores matched the offline freight rehearsal. The report contained a zero vector, an exact duplicate, a public email pattern, an expired record, an unused collection and four flagged actor-days. The two initial days of the sustained increase remained missed in both runs.

The automated suite uses simulated endpoints for mixed dimensions, index reuse, preservation of coordinates, incompatible schemas, namespace collisions, capacity and budget checks. Run `python -m unittest tests.test_dimensions -v` without credentials. Only the 8D route was exercised against the live service in this test.
