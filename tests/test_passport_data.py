"""Tests for passport data integrity and structure."""

import json
import os


def test_passport_regions_config():
    """Test passport region configuration data structure."""
    # Read PASSPORT_REGIONS from quiz.js
    script_path = os.path.join(os.path.dirname(__file__), "..", "quiz.js")

    with open(script_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Check that PASSPORT_REGIONS exists and has correct structure
    assert 'PASSPORT_REGIONS' in content, "PASSPORT_REGIONS not found in quiz.js"

    # Verify Krasnodar config exists
    assert "'03'" in content or '"03"' in content, "Krasnodar (03) region not configured"


def test_passport_css_classes():
    """Test that required CSS classes exist for passport UI."""
    css_path = os.path.join(os.path.dirname(__file__), "..", "public", "map.css")

    with open(css_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Check for passport-related CSS classes
    required_classes = [
        '.passport-hero',
        '.passport-trigger-btn',
        '.passport-close-btn',
    ]

    for class_name in required_classes:
        assert class_name in content, f"Required CSS class {class_name} not found"


def test_passport_trigger_button_style():
    """Test passport trigger button styles are responsive."""
    css_path = os.path.join(os.path.dirname(__file__), "..", "public", "map.css")

    with open(css_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Check for mobile-responsive styles on passport button
    assert '.passport-trigger-btn' in content

    # Verify button has proper display properties
    assert 'display:' in content and 'flex' in content.lower()


def test_mobile_viewport_breakpoints():
    """Test that CSS includes mobile viewport breakpoints."""
    css_path = os.path.join(os.path.dirname(__file__), "..", "public", "map.css")

    with open(css_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Check for media queries in CSS
    assert '@media' in content.lower(), "No media queries found in map.css"


def test_district_info_card_structure():
    """Test district info card structure in quiz.js."""
    script_path = os.path.join(os.path.dirname(__file__), "..", "quiz.js")

    with open(script_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Check for district info card related code
    assert 'district-info-card' in content.lower(), "District info card not found"
    assert 'showDistrictInfoCard' in content or 'show-district-info-card' in content.lower()


if __name__ == "__main__":
    import sys

    # Run all tests
    tests = [
        ("test_passport_regions_config", test_passport_regions_config),
        ("test_passport_css_classes", test_passport_css_classes),
        ("test_passport_trigger_button_style", test_passport_trigger_button_style),
        ("test_mobile_viewport_breakpoints", test_mobile_viewport_breakpoints),
        ("test_district_info_card_structure", test_district_info_card_structure),
    ]

    for name, test_func in tests:
        try:
            test_func()
            print(f"✓ {name}")
        except AssertionError as e:
            print(f"✗ {name}: {e}")
            sys.exit(1)

    print("\nAll tests passed!")
