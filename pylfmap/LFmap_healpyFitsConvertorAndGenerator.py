import subprocess
import tempfile
import re
from decimal import Decimal
from pathlib import Path
import healpy as hp
import numpy as np
from astropy.wcs import WCS
from astropy.io import fits


def fits2healpyFits(fitFile):
    nside = 64
    hdulist = fits.open(fitFile)
    hdu = hdulist[0]
    x = np.arange(hdu.header["CRVAL1"], hdu.header["NAXIS1"])
    y = np.arange(hdu.header["CRVAL2"], hdu.header["NAXIS2"])
    X, Y = np.meshgrid(x, y)
    # Normalize legacy zero-padded CD matrix keywords on a header copy.
    # Preserve the numerical values and leave the original FITS file untouched.
    header = hdu.header.copy()
    for keyword in list(header):
        match = re.fullmatch(r"CD(\d{3})(\d{3})", keyword)
        if match:
            modern = f"CD{int(match.group(1))}_{int(match.group(2))}"
            if modern in header and header[modern] != header[keyword]:
                raise ValueError(f"Conflicting WCS keywords: {keyword} and {modern}")
            if modern not in header:
                header.rename_keyword(keyword, modern)
            else:
                del header[keyword]
    w = WCS(header)
    ra, dec = w.wcs_pix2world(X, Y, 0)
    ra = ra * hdu.header["CDELT1"]
    dec = dec * hdu.header["CDELT2"]
    pixel_indices = hp.ang2pix(nside, np.deg2rad(dec + 90)[::-1], np.deg2rad(ra))
    m = np.zeros(hp.nside2npix(nside))
    m[pixel_indices] = hdu.data
    healpyFile = (fitFile).split(".fits")[0] + "_healpy.fits"
    hp.write_map(healpyFile, m, coord="Celestial", overwrite=True, dtype=m.dtype)
    print("File converted to " + healpyFile)
    return None


def _update_config_value(key, transform):
    """Change exactly one configuration value, leaving all other text intact."""
    config_path = Path(LFmapPath) / "LFmap.config"
    config = config_path.read_text()
    pattern = re.compile(rf"^([ \t]*{re.escape(key)}[ \t]+)(\S+)", re.MULTILINE)
    matches = list(pattern.finditer(config))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {key} entry in {config_path}")

    match = matches[0]
    old_value = match.group(2)
    new_value = transform(old_value)
    config_path.write_text(
        config[:match.start(2)] + new_value + config[match.end(2):]
    )
    print(f"LFmap.config {key} changed from {old_value} to {new_value}")


def setStartFrequency(startFrequency):
    _update_config_value(
        "FINALFREQ", lambda _: format(Decimal(str(startFrequency)), "f")
    )


def increaseLFmapConfigOutFrequency(fdelta):
    _update_config_value(
        "FINALFREQ",
        lambda old: format(Decimal(old) + Decimal(str(fdelta)), "f"),
    )


def setOUTFORM():
    _update_config_value("OUTFORM", lambda _: "4")


def main(startFrequency="30.0", endFrequency="80.0", fdelta=0.1, path="pylfmap/LFmap/"):
    global LFmapPath
    LFmapPath = path
    lfmap_dir = Path(path).resolve()
    current_frequency = Decimal(str(startFrequency))
    end_frequency = Decimal(str(endFrequency))
    delta = Decimal(str(fdelta))
    if not all(value.is_finite() for value in (current_frequency, end_frequency, delta)):
        raise ValueError("Frequencies and frequency step must be finite")
    if delta <= 0 or current_frequency > end_frequency:
        raise ValueError("Expected a positive frequency step and start <= end")

    setStartFrequency(startFrequency)
    setOUTFORM()
    raw_dir = lfmap_dir / "fits"
    healpy_dir = lfmap_dir / "healpyFits"

    while current_frequency <= end_frequency:
        # The C program writes LFmap_%.1lf.fits. Do not parse stdout line numbers.
        raw_file = lfmap_dir / f"LFmap_{float(current_frequency):.1f}.fits"
        healpy_file = raw_file.with_name(raw_file.stem + "_healpy.fits")

        # A previous interrupted run may have left files in the executable directory.
        # Preserve them, since CFITSIO refuses to overwrite an existing FITS file.
        leftovers = [file for file in (raw_file, healpy_file) if file.exists()]
        if leftovers:
            backup_dir = Path(tempfile.mkdtemp(prefix="lfmap-recovery-", dir=lfmap_dir))
            for file in leftovers:
                file.rename(backup_dir / file.name)
            print(f"Preserved incomplete-run files in {backup_dir}")

        result = subprocess.run(["./LFmap"], cwd=lfmap_dir, capture_output=True, text=True)
        print(result.stdout)
        print(result.stderr)
        result.check_returncode()
        if not raw_file.is_file() or raw_file.stat().st_size == 0:
            raise RuntimeError(f"LFmap did not produce {raw_file}")

        fits2healpyFits(str(raw_file))
        if not healpy_file.is_file() or healpy_file.stat().st_size == 0:
            raise RuntimeError(f"FITS conversion did not produce {healpy_file}")

        raw_dir.mkdir(exist_ok=True)
        healpy_dir.mkdir(exist_ok=True)
        raw_file.replace(raw_dir / raw_file.name)
        healpy_file.replace(healpy_dir / healpy_file.name)
        increaseLFmapConfigOutFrequency(fdelta)
        current_frequency += delta

    return 0


if __name__ == "__main__":
    import sys
    import os
    import argparse

    ap = argparse.ArgumentParser()
    ap._action_groups.pop()
    required = ap.add_argument_group("required arguments")
    optional = ap.add_argument_group("optional arguments")

    # Construct the argument parser
    # Add the arguments to the parser
    optional.add_argument(
        "-p", "--path", nargs="?", default="./", help="Path to LFmap."
    )
    optional.add_argument(
        "-sf", "--startfreq", nargs="?", default="30.0", help="Start frequency."
    )
    optional.add_argument(
        "-ef", "--endfreq", nargs="?", default="80.0", help="End frequency."
    )
    optional.add_argument(
        "-d", "--deltafreq", nargs="?", default=0.1, help="Frequency step"
    )
    args = vars(ap.parse_args())

    # what is required: file, fixed variable (def:frequency), range of the fixed variable (def:45), power(def:1)
    # only required arg by user is "files"

    lfmap_path = str(args["path"])
    startFrequency = args["startfreq"]
    endFrequency = args["endfreq"]
    fdelta = args["deltafreq"]

    main(
        startFrequency=startFrequency,
        endFrequency=endFrequency,
        fdelta=fdelta,
        path=lfmap_path,
    )

    sys.exit(main())
