# Tests

Run from the repository root:

    pip install -e . pytest
    pytest

| File | Checks | Network |
| ---- | ------ | ------- |
| `test_archive.py` | default `ARCHIVES` (S3 bucket, then WECC); `ARCHIVES` lookup and text/binary modes in `Cache.exists()`, `Cache.open()`, and `Cache.download()` (searched without the cache version; downloads stored under the version folder) against a temporary local `file://` archive; fallback past an archive that answers `403 Forbidden` (a local HTTP server); `ArchiveDeprecationWarning` for files found in a deprecated archive; two tests (`network` marker) download one small file from the S3 bucket and from the WECC archive | two tests |

Skip networked tests with `pytest -m "not network"`. All tests use a
temporary cache folder and never write to the package's `.cache` folder.
