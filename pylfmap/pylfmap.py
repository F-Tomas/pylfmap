"""Python interface to LFmap with initialization on demand."""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import healpy as hp
from healpy.rotator import Rotator

from . import LFmap_healpyFitsConvertorAndGenerator

hpfits_folder = "healpyFits"
pylfmap_path = os.path.dirname(__file__)
lfmap_abs_path = os.path.join(pylfmap_path, "LFmap/")
lfdir = lfmap_abs_path

_UPSTREAM = "https://github.com/epolisensky/LFmap.git"


def clone_git_repo(repo_url, destination_folder):
    """Clone LFmap and propagate any download failure."""
    subprocess.run(
        ["git", "clone", repo_url, str(destination_folder)], check=True
    )


def _cfitsio_flags():
    """Find CFITSIO in the active environment or through pkg-config."""
    prefix = Path(os.environ.get("CONDA_PREFIX") or sys.prefix)
    if (prefix / "include" / "fitsio.h").is_file():
        lib = prefix / "lib"
        flags = ["-L" + str(lib)]
        if sys.platform.startswith("linux") or sys.platform == "darwin":
            flags.append("-Wl,-rpath," + str(lib))
        return ["-I" + str(prefix / "include")], flags + ["-lcfitsio"]

    if shutil.which("pkg-config"):
        result = subprocess.run(
            ["pkg-config", "--cflags", "--libs", "cfitsio"],
            capture_output=True, text=True,
        )
        if result.returncode == 0:
            # Keep pkg-config's original linker flag order.
            return [], shlex.split(result.stdout)

    # Standard system compiler search paths and user-supplied flags.
    return [], ["-lcfitsio"]


def _build_lfmap(directory):
    """Build the original model without modifying the upstream source files."""
    compiler = shlex.split(os.environ.get("CC") or "cc")
    cflags = shlex.split(os.environ.get("CPPFLAGS", ""))
    cflags += shlex.split(os.environ.get("CFLAGS", ""))
    ldflags = shlex.split(os.environ.get("LDFLAGS", ""))
    includes, libraries = _cfitsio_flags()

    source = (directory / "LFmap.c").read_text()
    # The 2007 source uses implicit int, rejected by current GCC.
    source = re.sub(
        r"(?m)^([ \t]*)main[ \t]*\([ \t]*(?:void[ \t]*)?\)",
        r"\1int main(void)", source, count=1,
    )

    with tempfile.TemporaryDirectory(prefix=".lfmap-build-", dir=directory) as work:
        work = Path(work)
        patched_source = work / "LFmap.c"
        patched_source.write_text(source)
        executable = work / "LFmap"
        command = (
            compiler + cflags + ["-std=gnu17", "-I" + str(directory)]
            + includes
            + [str(patched_source), str(directory / "UtilLFmap.c")]
            + ldflags + ["-o", str(executable)] + libraries + ["-lm"]
        )
        print("[INFO] Compiling LFmap...")
        try:
            subprocess.run(command, cwd=directory, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise RuntimeError(
                "LFmap compilation failed. Install a C compiler and the "
                "CFITSIO development library, or check the compiler output above."
            ) from error

        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise RuntimeError("The compiler did not produce an executable LFmap.")
        executable.replace(directory / "LFmap")


def _ensure_executable():
    directory = Path(lfmap_abs_path).resolve()
    executable = directory / "LFmap"
    if executable.is_file() and os.access(executable, os.X_OK):
        return directory

    if not (directory / "LFmap.c").is_file():
        print("[INFO] Downloading LFmap...")
        clone_git_repo(_UPSTREAM, directory)

    _build_lfmap(directory)
    return directory


def _map_exists(path):
    return path.is_file() and path.stat().st_size > 0


def _missing_default_ranges(directory):
    """Return contiguous missing intervals on the original 0.1 MHz grid."""
    cache = directory / hpfits_folder
    missing = [
        tick for tick in range(300, 801)
        if not _map_exists(cache / f"LFmap_{tick / 10:.1f}_healpy.fits")
    ]
    if not missing:
        return
    start = end = missing[0]
    for tick in missing[1:]:
        if tick == end + 1:
            end = tick
        else:
            yield f"{start / 10:.1f}", f"{end / 10:.1f}"
            start = end = tick
    yield f"{start / 10:.1f}", f"{end / 10:.1f}"


def initialize():
    """Prepare the default 30–80 MHz maps, resuming incomplete caches."""
    directory = Path(lfmap_abs_path).resolve()
    missing = list(_missing_default_ranges(directory))
    if not missing:
        return

    directory = _ensure_executable()
    for start, end in missing:
        LFmap_healpyFitsConvertorAndGenerator.main(
            path=str(directory), startFrequency=start,
            endFrequency=end, fdelta=0.1,
        )
    if list(_missing_default_ranges(directory)):
        raise RuntimeError("LFmap initialization did not produce every default map.")


def _frequency_key(frequency):
    """Use the same 0.1 MHz naming convention as the C model."""
    value = float(frequency)
    if not np.isfinite(value):
        raise ValueError("LFmap frequency must be finite")
    return f"{value:.1f}"


class LFmap:
    def __init__(self):
        # Preserve the default map grid when LFmap is first instantiated.
        initialize()
        self._path = os.path.join(lfmap_abs_path, hpfits_folder)
        print("[INFO] Available frequencies are:")
        self.list_available_frequencies()

    def _map_path(self, frequency):
        return Path(self._path) / f"LFmap_{frequency}_healpy.fits"

    def list_available_frequencies(self):
        """List already converted maps."""
        frequencies = [
            file.name[len("LFmap_"):-len("_healpy.fits")]
            for file in Path(self._path).glob("LFmap_*_healpy.fits")
            if _map_exists(file)
        ]
        frequencies.sort(key=float)
        print(frequencies)
        return frequencies

    def ensure_frequencies(self, frequencies):
        """Generate only missing maps for a scalar or sequence of MHz values."""
        keys = dict.fromkeys(
            _frequency_key(value) for value in np.atleast_1d(frequencies)
        )
        missing = [key for key in keys if not _map_exists(self._map_path(key))]
        if not missing:
            return

        directory = _ensure_executable()
        for key in missing:
            # Recheck the cache before invoking the generator.
            path = self._map_path(key)
            if _map_exists(path):
                continue
            print(f"[INFO] Generating missing LFmap map at {key} MHz")
            LFmap_healpyFitsConvertorAndGenerator.main(
                path=str(directory), startFrequency=key,
                endFrequency=key, fdelta=0.1,
            )
            if not _map_exists(path):
                raise RuntimeError(f"LFmap did not generate the required map: {path}")

    def generate_new_frequencies(self, new_freq):
        """Ensure requested maps exist, without regenerating cached maps."""
        self.ensure_frequencies(new_freq)

    def generate(self, frequency):
        """Return the chosen sky map, generating it if absent from the cache."""
        key = _frequency_key(frequency)
        self.ensure_frequencies(key)
        path = self._map_path(key)
        print(f"[INFO] Outputing map at {key} MHz")
        return Rotator(coord=["C", "G"]).rotate_map_pixel(
            hp.read_map(str(path), verbose=True)
        )
