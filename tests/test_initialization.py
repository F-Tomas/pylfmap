"""Regression tests for the LFmap wrapper (no downloads or real sky maps)."""
import importlib
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest


def test_import_does_not_run_external_commands():
    with patch("subprocess.run", side_effect=AssertionError("unexpected command")):
        import pylfmap
        importlib.reload(importlib.import_module("pylfmap.pylfmap"))


@pytest.fixture
def wrapper(monkeypatch, tmp_path):
    module = importlib.import_module("pylfmap.pylfmap")
    monkeypatch.setattr(module, "lfmap_abs_path", str(tmp_path))
    return module


def test_missing_default_ranges(wrapper, tmp_path):
    cache = tmp_path / "healpyFits"
    cache.mkdir()
    for tick in range(300, 801):
        if tick not in (300, 301, 450, 800):
            (cache / f"LFmap_{tick / 10:.1f}_healpy.fits").write_bytes(b"map")
    assert list(wrapper._missing_default_ranges(tmp_path)) == [
        ("30.0", "30.1"), ("45.0", "45.0"), ("80.0", "80.0")
    ]


def test_complete_cache_does_not_compile(wrapper, tmp_path, monkeypatch):
    cache = tmp_path / "healpyFits"
    cache.mkdir()
    for tick in range(300, 801):
        (cache / f"LFmap_{tick / 10:.1f}_healpy.fits").write_bytes(b"map")
    monkeypatch.setattr(wrapper, "_ensure_executable",
                        lambda: pytest.fail("unexpected compilation"))
    wrapper.initialize()


def test_compile_failure_stops_initialization(wrapper, tmp_path, monkeypatch):
    (tmp_path / "LFmap.c").write_text("main () {}")
    (tmp_path / "UtilLFmap.c").write_text("")
    monkeypatch.setattr(wrapper, "_cfitsio_flags", lambda: ([], ["-lcfitsio"]))
    monkeypatch.setattr(
        wrapper.subprocess, "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(1, args[0])
        ),
    )
    monkeypatch.setattr(
        wrapper.LFmap_healpyFitsConvertorAndGenerator, "main",
        lambda **kwargs: pytest.fail("conversion after failed compilation"),
    )
    with pytest.raises(RuntimeError, match="compilation failed"):
        wrapper.initialize()
    assert not (tmp_path / "LFmap").exists()
    assert (tmp_path / "LFmap.c").read_text() == "main () {}"


def test_build_patches_temporary_source(wrapper, tmp_path, monkeypatch):
    (tmp_path / "LFmap.c").write_text("main () {}")
    (tmp_path / "UtilLFmap.c").write_text("")
    monkeypatch.setattr(wrapper, "_cfitsio_flags", lambda: ([], ["-lcfitsio"]))
    monkeypatch.setenv("CC", "cc")
    def fake_run(command, **kwargs):
        assert kwargs["check"]
        assert "-std=gnu17" in command
        source = next(Path(arg) for arg in command if arg.endswith("/LFmap.c"))
        assert "int main(void)" in source.read_text()
        executable = Path(command[command.index("-o") + 1])
        executable.write_bytes(b"executable")
        executable.chmod(0o755)
    monkeypatch.setattr(wrapper.subprocess, "run", fake_run)
    wrapper._build_lfmap(tmp_path)
    assert (tmp_path / "LFmap").is_file()
    assert (tmp_path / "LFmap.c").read_text() == "main () {}"


def test_generate_missing_frequency_on_demand(wrapper, tmp_path, monkeypatch):
    monkeypatch.setattr(wrapper, "initialize", lambda: None)
    model = wrapper.LFmap()
    calls = []

    def fake_generate(**kwargs):
        calls.append(kwargs["startFrequency"])
        cache = tmp_path / "healpyFits"
        cache.mkdir(exist_ok=True)
        (cache / f"LFmap_{kwargs['startFrequency']}_healpy.fits").write_bytes(b"map")

    monkeypatch.setattr(wrapper, "_ensure_executable", lambda: tmp_path)
    monkeypatch.setattr(wrapper.LFmap_healpyFitsConvertorAndGenerator, "main", fake_generate)
    monkeypatch.setattr(wrapper.hp, "read_map", lambda *args, **kwargs: "sky")

    class FakeRotator:
        def __init__(self, **kwargs):
            pass

        def rotate_map_pixel(self, sky):
            return sky

    monkeypatch.setattr(wrapper, "Rotator", FakeRotator)
    assert model.generate(199.2) == "sky"
    assert model.generate("199.20") == "sky"
    model.ensure_frequencies([199.2, 80.1, 80.1])
    assert calls == ["199.2", "80.1"]


def test_missing_map_after_generation_raises(wrapper, tmp_path, monkeypatch):
    monkeypatch.setattr(wrapper, "initialize", lambda: None)
    monkeypatch.setattr(wrapper, "_ensure_executable", lambda: tmp_path)
    monkeypatch.setattr(wrapper.LFmap_healpyFitsConvertorAndGenerator, "main",
                        lambda **kwargs: None)
    with pytest.raises(RuntimeError, match="did not generate"):
        wrapper.LFmap().generate(120.0)
