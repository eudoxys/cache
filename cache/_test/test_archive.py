"""Tests for cache archive support (`ARCHIVES`)"""

# pylint: disable=redefined-outer-name,unused-argument # pytest fixtures

import os
import gzip
import pathlib
import threading
import warnings
import http.server

import pytest

import cache.cache as cachemod
from cache import Cache

@pytest.fixture
def archive(tmp_path,monkeypatch):
    """Local file:// archive holding `pkg/ST/County_Name/data.csv`"""
    root = tmp_path / "archive"
    (root / "pkg" / "ST" / "County_Name").mkdir(parents=True)
    (root / "pkg" / "ST" / "County_Name" / "data.csv").write_text("a,b\n1,2\n")
    monkeypatch.setattr(cachemod,"ARCHIVES",[root.as_uri() + "/{package}/{path}"])
    olddir = Cache.cachedir(str(tmp_path / "cache"))
    yield root
    Cache.cachedir(olddir)

@pytest.fixture
def forbidden():
    """Local HTTP server that answers every request with 403 Forbidden, as S3
    does for a bucket that does not allow anonymous reads"""
    class Handler(http.server.BaseHTTPRequestHandler):
        """Answer 403 to everything"""
        def do_HEAD(self): # pylint: disable=invalid-name
            """HEAD request"""
            self.send_response(403)
            self.end_headers()
        do_GET = do_HEAD
        def log_message(self,*args): # pylint: disable=arguments-differ
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()

def test_default_archives():
    """The S3 bucket is the first default archive and the WECC archive the second"""
    assert len(cachemod.ARCHIVES) == 2
    assert cachemod.ARCHIVES[0] == cachemod.ARCHIVE_BUCKET_URL + "/{package}/{path}"
    assert cachemod.ARCHIVE_BUCKET_URL == "https://eudoxys-archive.s3.us-west-2.amazonaws.com"
    assert "eudoxys/wecc" in cachemod.ARCHIVES[1]
    assert cachemod.ARCHIVES[1] == cachemod.WECC_ARCHIVE
    assert cachemod.DEPRECATED_ARCHIVES == [cachemod.WECC_ARCHIVE]

def test_default_archive_urls(tmp_path):
    """Default archive URLs use the cache path with underscores for spaces"""
    olddir = Cache.cachedir(str(tmp_path))
    try:
        cache = Cache(["NY","St. Lawrence","W_2020.csv.gz"],package="weather")
    finally:
        Cache.cachedir(olddir)
    urls = [url for _,url in cache._urls()] # pylint: disable=protected-access
    assert urls[0] == ("https://eudoxys-archive.s3.us-west-2.amazonaws.com"
        "/weather/NY/St._Lawrence/W_2020.csv.gz")
    assert urls[1].endswith("/wecc/weather/NY/St._Lawrence/W_2020.csv.gz")

def test_forbidden_archive_skipped(archive,forbidden,monkeypatch):
    """An archive that refuses anonymous reads (403) falls back to the next"""
    monkeypatch.setattr(cachemod,"ARCHIVES",[
        forbidden + "/{package}/{path}",
        archive.as_uri() + "/{package}/{path}",
        ])
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    assert cache.exists()
    assert cache.archive.startswith(archive.as_uri())
    with cache.open() as fh:
        assert fh.read() == "a,b\n1,2\n"

def test_deprecated_archive_warns(archive,tmp_path,monkeypatch):
    """A file found in a deprecated archive issues ArchiveDeprecationWarning"""
    template = archive.as_uri() + "/{package}/{path}"
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(cachemod,"ARCHIVES",[empty.as_uri() + "/{package}/{path}",template])
    monkeypatch.setattr(cachemod,"DEPRECATED_ARCHIVES",[template])
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    with pytest.warns(cachemod.ArchiveDeprecationWarning,match="deprecated archive"):
        assert cache.exists()
    assert issubclass(cachemod.ArchiveDeprecationWarning,FutureWarning)

def test_current_archive_does_not_warn(archive,monkeypatch):
    """A file found in an archive that is not deprecated issues no warning"""
    monkeypatch.setattr(cachemod,"DEPRECATED_ARCHIVES",[cachemod.WECC_ARCHIVE])
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert cache.exists()
        with cache.open() as fh:
            assert fh.read() == "a,b\n1,2\n"

def test_forbidden_only(archive,forbidden,monkeypatch):
    """A file only in an archive that refuses reads is not found"""
    monkeypatch.setattr(cachemod,"ARCHIVES",[forbidden + "/{package}/{path}"])
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    assert not cache.exists()
    assert not cache.download()

def test_exists_in_archive(archive):
    """exists() is True for an archived file and does not download it"""
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    assert cache.exists()
    assert not os.path.exists(cache.pathname)
    assert cache.archive.endswith("/pkg/ST/County_Name/data.csv")

def test_open_downloads(archive):
    """open() downloads an archived file into the cache folder"""
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    with cache.open() as fh:
        assert fh.read() == "a,b\n1,2\n"
    assert os.path.exists(cache.pathname)
    assert not [x for x in os.listdir(cache.dirname) if x.startswith(".download-")]

def test_open_binary(archive):
    """open() supports binary modes, including for archived files"""
    data = gzip.compress(b"a,b\n1,2\n",mtime=0)
    (archive / "pkg" / "ST" / "County_Name" / "data.csv.gz").write_bytes(data)
    cache = Cache(["ST","County Name","data.csv.gz"],package="pkg")
    with cache.open("rb") as fh:
        assert fh.read() == data
    with cache.open("rb",encoding="utf-8") as fh:
        assert gzip.decompress(fh.read()) == b"a,b\n1,2\n"
    with cache.open("wb") as fh:
        fh.write(b"\x00\x01")
    with cache.open("rb",encoding=None) as fh:
        assert fh.read() == b"\x00\x01"

def test_missing_everywhere(archive):
    """exists() is False and open() raises when no archive has the file"""
    cache = Cache(["ST","County Name","missing.csv"],package="pkg")
    assert not cache.exists()
    assert not cache.download()
    with pytest.raises(FileNotFoundError):
        cache.open()

def test_open_write_does_not_download(archive):
    """open() for writing creates the file locally and ignores archives"""
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    with cache.open("w") as fh:
        fh.write("local\n")
    assert pathlib.Path(cache.pathname).read_text(encoding="utf-8") == "local\n"

def test_local_file_preferred(archive):
    """A local cache file is used without consulting archives"""
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    pathlib.Path(cache.pathname).write_text("local\n",encoding="utf-8")
    assert cache.exists()
    assert cache.archive is None
    with cache.open() as fh:
        assert fh.read() == "local\n"

def test_archive_scan_order(archive,tmp_path,monkeypatch):
    """Archives are scanned in order; an archive without the file is skipped"""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(cachemod,"ARCHIVES",[
        empty.as_uri() + "/{package}/{path}",
        archive.as_uri() + "/{package}/{path}",
        ])
    cache = Cache(["ST","County Name","data.csv"],package="pkg")
    assert cache.exists()
    assert cache.archive.startswith(archive.as_uri())

def test_version_not_searched(archive):
    """Archives are searched without the version; downloads go to the version folder"""
    for version in [0,2,"1.5"]:
        cache = Cache(["ST","County Name","data.csv"],package="pkg",version=version)
        assert cache.exists()
        assert "/pkg/ST/County_Name/data.csv" in cache.archive
        assert str(version) not in cache.archive.split("/pkg/",1)[1]
        assert cache.download()
        assert cache.pathname == os.path.join(Cache.cachedir(),"pkg",str(version),
            "ST","County_Name","data.csv")
        with open(cache.pathname,encoding="utf-8") as fh:
            assert fh.read() == "a,b\n1,2\n"

def test_version_field_rejected(archive,monkeypatch):
    """Archive templates cannot use a {version} field"""
    monkeypatch.setattr(cachemod,"ARCHIVES",[archive.as_uri() + "/{package}/{version}/{path}"])
    with pytest.raises(KeyError):
        Cache(["ST","County Name","data.csv"],package="pkg").exists()

def test_no_archives(archive,monkeypatch):
    """An empty ARCHIVES list disables archive lookup"""
    monkeypatch.setattr(cachemod,"ARCHIVES",[])
    assert not Cache(["ST","County Name","data.csv"],package="pkg").exists()

def test_no_package(archive):
    """Archives are not searched when package is None"""
    assert not Cache(["pkg","ST","County Name","data.csv"],package=None).exists()

@pytest.mark.network
def test_bucket_archive(tmp_path):
    """A file in the S3 bucket is found there first and downloaded"""
    olddir = Cache.cachedir(str(tmp_path))
    try:
        cache = Cache(["AZ","Apache","W_2018.csv.gz"],package="weather",version=7)
        assert cache.exists()
        assert cache.archive == (cachemod.ARCHIVE_BUCKET_URL
            + "/weather/AZ/Apache/W_2018.csv.gz")
        assert cache.download()
        assert os.path.exists(os.path.join(str(tmp_path),
            "weather","7","AZ","Apache","W_2018.csv.gz"))
        with open(cache.pathname,"rb") as fh:
            assert fh.read(2) == b"\x1f\x8b" # gzip magic number
        assert not Cache(["AZ","Apache","nonexistent.csv"],package="weather").exists()
    finally:
        Cache.cachedir(olddir)

@pytest.mark.network
def test_wecc_archive(tmp_path,monkeypatch):
    """A file in the WECC archive (the deprecated fallback) is found, with a
    warning, and downloaded"""
    monkeypatch.setattr(cachemod,"ARCHIVES",cachemod.ARCHIVES[1:])
    olddir = Cache.cachedir(str(tmp_path))
    try:
        cache = Cache(["AZ","Apache","W_2018.csv.gz"],package="weather",version=7)
        with pytest.warns(cachemod.ArchiveDeprecationWarning):
            assert cache.exists()
        assert cache.archive.endswith("/wecc/weather/AZ/Apache/W_2018.csv.gz")
        assert cache.download()
        with open(cache.pathname,"rb") as fh:
            assert fh.read(2) == b"\x1f\x8b" # gzip magic number
    finally:
        Cache.cachedir(olddir)
