"""Scientific calculations use synthetic arrays only inside this test module."""

import numpy as np
import pytest

from sentinel_core import index, indices, paired_difference, reflectance, summarize, valid_mask


def test_radiometric_scale_offset_and_nodata():
    raw = np.array([[0, 1000, 2000]], dtype=np.uint16)
    scaled = reflectance(raw, 0.0001, -0.1)
    assert np.isnan(scaled[0, 0])
    np.testing.assert_allclose(scaled[0, 1:], [0, 0.1], atol=1e-6)
    harmonized = reflectance(raw, 0.0001, 0)
    np.testing.assert_allclose(harmonized[0, 1:], [0.1, 0.2], atol=1e-6)


def test_scl_cloud_nodata_and_formulae():
    shape = (1, 7)
    bands = {name: np.full(shape, value, np.float32) for name, value in {
        "blue": .1, "green": .3, "red": .2, "nir": .6, "swir16": .4, "swir22": .5}.items()}
    scl = np.array([[4, 3, 8, 9, 10, 11, 0]], dtype=np.uint8)
    mask = valid_mask(scl, bands)
    assert mask.tolist() == [[True, False, False, False, False, False, False]]
    result = indices(bands, scl)
    assert result["ndvi"][0, 0] == pytest.approx(.5)
    assert result["ndwi"][0, 0] == pytest.approx(-1 / 3)
    assert result["ndbi"][0, 0] == pytest.approx(-.2)
    assert result["mndwi"][0, 0] == pytest.approx(-1 / 7)
    assert result["ndmi"][0, 0] == pytest.approx(.2)
    assert all(np.isnan(values[0, 1:]).all() for values in result.values())
    only_swir_bad = {name: band[:, :1].copy() for name, band in bands.items()}
    only_swir_bad["swir16"][0, 0] = np.nan
    split = indices(only_swir_bad, np.array([[4]], dtype=np.uint8))
    assert np.isfinite(split["ndvi"][0, 0]) and np.isnan(split["ndbi"][0, 0])
    almost_zero = index(np.array([[1e-8]], np.float32), np.array([[1e-8]], np.float32),
                        np.array([[True]]))
    assert np.isnan(almost_zero[0, 0])


def test_temporal_difference_requires_joint_validity_and_same_grid():
    first = np.array([[.2, np.nan, .4]], np.float32)
    second = np.array([[.5, .7, np.nan]], np.float32)
    diff, common = paired_difference(first, second)
    assert common == 1 and diff[0, 0] == pytest.approx(.3)
    assert np.isnan(diff[0, 1:]).all()
    with pytest.raises(ValueError, match="Different grids"):
        paired_difference(first, second[:, :2])


def test_weighted_coverage_preserves_nodata():
    values = np.array([[.2, .8], [np.nan, .4]], np.float32)
    weights = np.array([[1, .5], [1, 0]], np.float32)
    result = summarize(values, 400, weights)
    assert result["mean"] == pytest.approx(.4)
    assert result["median"] == pytest.approx(.4)
    assert sum(item["area_m2"] for item in result["distribution"]) == pytest.approx(600)
    assert result["valid_area_m2"] == pytest.approx(600)
    assert result["total_area_m2"] == pytest.approx(1000)
    assert result["coverage_pct"] == pytest.approx(60)
    empty = summarize(np.full((2, 2), np.nan), 400)
    assert empty["mean"] is None and empty["coverage_pct"] == 0
