"""Numerical checks derived from working_example.ipynb (45 MHz, C -> G)."""
import importlib
import os
import subprocess
import warnings

import healpy as hp
import numpy as np
import pytest
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from astropy import units as u

wrapper = importlib.import_module("pylfmap.pylfmap")
converter = importlib.import_module("pylfmap.LFmap_healpyFitsConvertorAndGenerator")


def test_galactic_rotation_matches_independent_coordinates(tmp_path, monkeypatch):
    # A smooth analytic dipole in celestial coordinates, not a random map.
    nside = 64
    pixels = np.arange(hp.nside2npix(nside))
    theta, phi = hp.pix2ang(nside, pixels)
    raw = 100.0 + 20.0 * np.sin(theta) * np.cos(phi)
    cache = tmp_path / "healpyFits"
    cache.mkdir()
    hp.write_map(str(cache / "LFmap_45.0_healpy.fits"), raw, dtype=np.float64)
    monkeypatch.setattr(wrapper, "lfmap_abs_path", str(tmp_path))
    monkeypatch.setattr(wrapper, "initialize", lambda: None)
    model = wrapper.LFmap()
    actual = model.generate(45.0)
    # The independent reference transforms Galactic output pixel centers
    # to celestial directions, then evaluates the analytic sky there.
    equatorial = SkyCoord(l=phi*u.rad, b=(np.pi/2-theta)*u.rad,
                          frame="galactic").fk5
    expected = 100 + 20*np.cos(equatorial.dec.rad)*np.cos(equatorial.ra.rad)
    np.testing.assert_allclose(actual, expected, rtol=0, atol=0.15)
    assert abs(actual.mean() - 100) < 0.02
    np.testing.assert_array_equal(actual, model.generate("45.00"))


def _legacy_conversion(raw_path):
    """Reference conversion from the pre-WCS-normalization implementation."""
    with fits.open(raw_path) as hdus:
        hdu = hdus[0]
        header = hdu.header
        x = np.arange(header["CRVAL1"], header["NAXIS1"])
        y = np.arange(header["CRVAL2"], header["NAXIS2"])
        X, Y = np.meshgrid(x, y)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning,
                                    message=r"(?s).*CD00.*")
            w = WCS(header)
        ra, dec = w.wcs_pix2world(X, Y, 0)
        ra *= header["CDELT1"]
        dec *= header["CDELT2"]
        indices = hp.ang2pix(64, np.deg2rad(dec+90)[::-1], np.deg2rad(ra))
        reference = np.zeros(hp.nside2npix(64))
        reference[indices] = hdu.data
    return reference


@pytest.mark.skipif(os.environ.get("RUN_LFMAP_INTEGRATION") != "1",
                    reason="requires Git, a C compiler and CFITSIO")
def test_real_lfmap_generation_conversion_and_rotation(tmp_path, monkeypatch):
    # Pin the upstream C model/data so the test cannot change with upstream HEAD.
    source = tmp_path / "LFmap"
    subprocess.run(["git", "clone", wrapper._UPSTREAM, str(source)], check=True)
    subprocess.run(["git", "checkout", "--detach",
                    "54a5752faa348078792a74281d53738c910c855a"],
                   cwd=source, check=True)
    monkeypatch.setattr(wrapper, "lfmap_abs_path", str(source))
    # Avoid generating the entire 501-map default grid in a test.
    monkeypatch.setattr(wrapper, "initialize", lambda: None)
    model = wrapper.LFmap()
    for frequency in (45.0, 199.2):
        key = f"{frequency:.1f}"
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            actual = model.generate(frequency)
        assert not any("verbose" in str(w.message) or "CD001001" in str(w.message)
                       or "CD002002" in str(w.message) for w in caught)
        raw_path = source / "fits" / f"LFmap_{key}.fits"
        cache_path = source / "healpyFits" / f"LFmap_{key}_healpy.fits"
        reference = _legacy_conversion(raw_path)
        cached = hp.read_map(str(cache_path))
        assert cached.shape == (49152,)
        assert np.isfinite(cached).all()
        assert cached.max() > cached.min()
        assert cached.mean() > 0
        np.testing.assert_array_equal(cached, reference)
        expected = hp.Rotator(coord=["C", "G"]).rotate_map_pixel(reference)
        np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-10)
        before = cache_path.stat().st_mtime_ns
        np.testing.assert_array_equal(model.generate(frequency), actual)
        assert cache_path.stat().st_mtime_ns == before
        # Independently regenerate the frequency and compare the numerical data.
        converter.main(path=str(source), startFrequency=key, endFrequency=key,
                       fdelta=0.1)
        np.testing.assert_array_equal(hp.read_map(str(cache_path)), reference)
        np.testing.assert_array_equal(model.generate(frequency), actual)
