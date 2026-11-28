"""Unit tests for Elco Remocon-Net API client with configurable features."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

from custom_components.elco_remocon.api import (
    DEFAULT_FEATURES_PAYLOAD,
    RemoconClient,
    RemoconConnectionError,
    RemoconDataError,
    _build_features_payload,
)
from custom_components.elco_remocon.number import (
    ElcoDhwComfortTemperatureNumber,
    ElcoDhwReducedTemperatureNumber,
)
from custom_components.elco_remocon.const import (
    DATA_ITEM_PREV_STRATEGY_READ_BEFORE_WRITE,
    DATA_ITEM_PREV_STRATEGY_STATIC_DEFAULTS,
    DEFAULT_DATA_ITEM_PREV_STRATEGY,
    DEFAULT_DHW_WRITE_STRATEGY,
    DHW_WRITE_STRATEGY_BSB_PLANTDATA,
    DHW_WRITE_STRATEGY_DATA_ITEM,
    READ_STRATEGY_BSB_FIRST,
    READ_STRATEGY_BSB_ONLY,
    READ_STRATEGY_LEGACY_FIRST,
    READ_STRATEGY_LEGACY_ONLY,
)


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def mock_response_base():
    """Base mock response data from the API."""
    return {
        "ok": True,
        "data": {
            "plantData": {
                "outsideTemp": 23.0,
                "dhwStorageTemp": 76.0,
                "dhwEnabled": True,
                "dhwComfortTemp": {"value": 45.0, "min": 35.0, "max": 65.0},
                "dhwReducedTemp": {"value": 40.0, "min": 35.0, "max": 65.0},
                "dhwMode": {"value": 1, "options": [0, 1, 2, 3, 4, 5]},
                "heatPumpOn": False,
                "flameSensor": False,
            },
            "zoneData": {
                "roomTemp": 20.0,
                "desiredRoomTemp": 21.0,
                "chComfortTemp": {"value": 22.0, "min": 5.0, "max": 35.0, "step": 0.5},
                "chReducedTemp": {"value": 18.0, "min": 5.0, "max": 35.0, "step": 0.5},
                "mode": {"value": 1, "allowedOptionTexts": ["Protection", "Automatic", "Reduction", "Comfort"]},
                "isHeatingActive": False,
                "isCoolingActive": False,
                "heatOrCoolRequest": False,
                "hasRoomSensor": False,
            },
        },
    }


@pytest.fixture
def mock_v2_response():
    """Mock v2 API response for system items."""
    return {
        "items": [
            {"id": "HeatingCircuitPressure", "value": 1.5},
            {"id": "ChFlowTemp", "value": 25.0},
        ]
    }


@pytest.fixture
def mock_legacy_items_response():
    """Mock legacy items-format payload returned by some Elco models."""
    return {
        "ok": True,
        "data": {
            "items": [
                {"id": "PlantMode", "zone": 0, "value": 3.0, "options": [0, 1, 2, 3, 5], "optTexts": ["Summer", "Winter", "Heating only", "Cooling", "OFF"]},
                {"id": "OutsideTemp", "zone": 0, "value": 27.0, "decimals": 0, "unit": "\u00b0C"},
                {"id": "ZoneMode", "zone": 1, "value": 2.0, "options": [2, 3], "optTexts": ["Manual", "Time program"]},
                {"id": "ZoneComfortTemp", "zone": 1, "value": 24.0, "min": 10.0, "max": 30.0, "step": 0.5, "decimals": 1, "unit": "\u00b0C"},
                {"id": "ZoneEconomyTemp", "zone": 1, "value": 18.0, "min": 10.0, "max": 30.0, "step": 0.5, "decimals": 1, "unit": "\u00b0C"},
                {"id": "ZoneDesiredTemp", "zone": 1, "value": 24.0, "decimals": 1, "unit": "\u00b0C"},
                {"id": "ZoneMeasuredTemp", "zone": 1, "value": 0.0, "decimals": 1, "unit": "\u00b0C"},
                {"id": "ZoneHeatRequest", "zone": 1, "value": 1.0, "options": [0, 1], "optTexts": ["OFF", "ON"]},
                {"id": "DhwTemp", "zone": 0, "value": 40.0, "min": 35.0, "max": 65.0, "step": 1.0, "decimals": 0, "unit": "\u00b0C"},
                {"id": "DhwStorageTemperature", "zone": 0, "value": 76.0, "decimals": 0, "unit": "\u00b0C"},
                {"id": "DhwTimeProgComfortTemp", "zone": 0, "value": 55.0, "min": 35.0, "max": 65.0, "step": 1.0, "decimals": 0, "unit": "\u00b0C"},
                {"id": "DhwTimeProgEconomyTemp", "zone": 0, "value": 47.0, "min": 35.0, "max": 65.0, "step": 1.0, "decimals": 0, "unit": "\u00b0C"},
                {"id": "IsHeatingPumpOn", "zone": 0, "value": 0.0, "options": [0, 1]},
                {"id": "IsQuite", "zone": 0, "value": 1.0, "options": [0, 1]},
            ]
        },
    }


@pytest.fixture
def client():
    """Create a test client without login."""
    return RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
    )


@pytest.fixture
def client_with_custom_features():
    """Create a test client with custom features payload."""
    custom_features = {
        "zones": [
            {
                "num": 1,
                "name": "Zone 1",
                "roomSens": True,
                "geofenceDeroga": False,
                "virtInfo": {"heatReqMode": 1, "thermoregModeHeat": 3},
                "isHidden": False,
            }
        ],
        "hpSys": True,
        "virtualZones": True,
        "hasMetering": True,
        "autoThermoReg": True,
        "hasBoiler": False,
        "hydraulicScheme": 5,
    }
    return RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
        features_payload=custom_features,
    )


@pytest.fixture
def client_data_item():
    """Create a test client using the data item DHW write path."""
    return RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
        dhw_write_strategy=DHW_WRITE_STRATEGY_DATA_ITEM,
    )


# ============================================================================
# Tests: Features Payload Building
# ============================================================================


def test_build_features_payload_with_none():
    """Test that None features uses default payload."""
    payload = _build_features_payload("1", None)
    assert payload == DEFAULT_FEATURES_PAYLOAD
    assert payload["zones"][0]["num"] == 1


def test_build_features_payload_with_custom():
    """Test that custom features are used."""
    custom = {
        "zones": [{"num": 2, "name": "Custom"}],
        "hpSys": True,
        "autoThermoReg": True,
    }
    payload = _build_features_payload("2", custom)
    assert payload["hpSys"] is True
    assert payload["autoThermoReg"] is True
    assert payload["zones"][0]["num"] == 2


def test_build_features_payload_custom_merges_with_defaults():
    """Minimal custom payload should keep default DHW-related keys."""
    custom = {
        "zones": [{"num": 1, "name": "Zone 1"}],
        "hpSys": True,
    }
    payload = _build_features_payload("1", custom)

    assert payload["hpSys"] is True
    assert payload["dhwProgSupported"] is True
    assert payload["dhwBoilerPresent"] is True
    assert payload["dhwModeChangeable"] is True
    assert payload["zones"][0]["name"] == "Zone 1"


def test_build_features_payload_zone_override():
    """Test that zone number is always set from parameter."""
    custom = {"zones": [{"num": 1, "name": "Default"}], "hpSys": False}
    payload = _build_features_payload("3", custom)
    assert payload["zones"][0]["num"] == 3


def test_build_features_payload_empty_zones():
    """Test handling of empty zones list."""
    custom = {"zones": [], "hpSys": True}
    payload = _build_features_payload("1", custom)
    assert len(payload["zones"]) == 1
    assert payload["zones"][0]["num"] == 1


# ============================================================================
# Tests: API Client Read Operations
# ============================================================================


@patch("custom_components.elco_remocon.api.requests.Session")
def test_get_data_success(mock_session_class, client, mock_response_base, mock_v2_response):
    """Test successful data retrieval with both BSB and v2 endpoints."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    # Mock login response
    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    # Mock raw data response
    raw_response = MagicMock()
    raw_response.status_code = 200
    raw_response.json.return_value = mock_response_base

    # Mock v2 system items response
    v2_response = MagicMock()
    v2_response.status_code = 200
    v2_response.json.return_value = mock_v2_response

    # Setup side effects for sequential calls
    mock_session.request.side_effect = [login_response, raw_response, v2_response]

    client.login()
    data = client.get_data()

    assert data.outside_temp == 23.0
    assert data.dhw_temp == 76.0
    assert data.dhw_enabled is True
    assert data.comfort_temp == 22.0
    assert data.system_pressure == 1.5
    assert data.flow_temperature == 25.0


@patch("custom_components.elco_remocon.api.requests.Session")
def test_get_data_from_legacy_items(mock_session_class, client, mock_legacy_items_response, mock_v2_response):
    """Test mapping of legacy items-format payload to RemoconData."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    raw_response = MagicMock()
    raw_response.status_code = 200
    raw_response.json.return_value = mock_legacy_items_response

    v2_response = MagicMock()
    v2_response.status_code = 200
    v2_response.json.return_value = mock_v2_response

    mock_session.request.side_effect = [login_response, raw_response, v2_response]

    client.login()
    data = client.get_data()

    assert data.outside_temp == 27.0
    assert data.comfort_temp == 24.0
    assert data.reduced_temp == 18.0
    assert data.desired_temp == 24.0
    assert data.dhw_temp == 76.0
    assert data.dhw_set_temp == 40.0
    assert data.dhw_comfort_temp == 55.0
    assert data.dhw_reduced_temp == 47.0
    assert data.heat_or_cool_request is True
    assert data.heat_pump_on is False
    assert data.cooling_active is True
    assert data.zone_mode == 3
    assert data.plant_mode == 3
    assert data.system_pressure == 1.5
    assert data.flow_temperature == 25.0


def test_dhw_comfort_and_reduced_numbers_expose_current_values():
    """DHW comfort/reduced values should be readable as number entities."""
    coordinator = SimpleNamespace(
        data=SimpleNamespace(dhw_comfort_temp=55.0, dhw_reduced_temp=47.0),
        client=MagicMock(),
    )
    entry = SimpleNamespace(data={"gateway_id": "gw-test"})

    comfort = ElcoDhwComfortTemperatureNumber(coordinator, entry)
    reduced = ElcoDhwReducedTemperatureNumber(coordinator, entry)

    assert comfort.native_value == 55.0
    assert reduced.native_value == 47.0


def test_set_dhw_set_temp_uses_data_item(client):
    """DHW set temperature helper should map to DhwTemp data item."""
    with patch.object(client, "set_data_item") as mock_set_data_item:
        client.set_dhw_set_temp(45.0)

    mock_set_data_item.assert_called_once_with("DhwTemp", 45.0, zone=0)


def test_set_plant_mode_uses_data_item(client):
    """Plant mode helper should map to PlantMode data item."""
    with patch.object(client, "set_data_item") as mock_set_data_item:
        client.set_plant_mode(1)

    mock_set_data_item.assert_called_once_with("PlantMode", 1, zone=0)


@patch("custom_components.elco_remocon.api.requests.Session")
def test_get_raw_fallback_on_error(mock_session_class, client, mock_response_base):
    """Test that fallback to legacy endpoint happens on BSB error."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    # First call (BSB) returns data without expected keys, triggers fallback
    # Second call (legacy) succeeds with full data
    incomplete_response = MagicMock()
    incomplete_response.status_code = 200
    incomplete_response.json.return_value = {"ok": True, "data": {}}  # Missing plantData/zoneData

    success_response = MagicMock()
    success_response.status_code = 200
    success_response.json.return_value = mock_response_base

    mock_session.request.side_effect = [login_response, incomplete_response, success_response]

    client.login()

    # Should not raise, fallback should kick in
    raw = client._get_raw()
    assert raw["plantData"]["outsideTemp"] == 23.0


@patch("custom_components.elco_remocon.api.requests.Session")
def test_get_raw_with_custom_features(mock_session_class, client_with_custom_features, mock_response_base):
    """Test that custom features payload is used in legacy read."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    raw_response = MagicMock()
    raw_response.status_code = 200
    raw_response.json.return_value = mock_response_base

    mock_session.request.side_effect = [login_response, raw_response]

    client_with_custom_features.login()

    # Capture the actual request payload
    with patch.object(client_with_custom_features, "_request") as mock_request:
        mock_request.return_value = mock_response_base

        client_with_custom_features._get_raw_legacy()

        # Verify custom features were passed
        call_args = mock_request.call_args
        assert "json" in call_args.kwargs
        payload = call_args.kwargs["json"]
        assert payload["features"]["hpSys"] is True
        assert payload["features"]["autoThermoReg"] is True


# ============================================================================
# Tests: API Client Write Operations
# ============================================================================


def test_default_dhw_write_strategy_uses_data_item():
    """Default DHW writes should prefer the stable data item route."""
    assert DEFAULT_DHW_WRITE_STRATEGY == DHW_WRITE_STRATEGY_DATA_ITEM


def test_default_data_item_prev_strategy_uses_cache_or_static():
    """Default prevValue strategy should avoid read-before-write calls."""
    assert DEFAULT_DATA_ITEM_PREV_STRATEGY == "cache_or_static"


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_dhw_temperature(mock_session_class, client, mock_response_base):
    """Test setting DHW temperatures."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    raw_response = MagicMock()
    raw_response.status_code = 200
    raw_response.json.return_value = mock_response_base

    set_response = MagicMock()
    set_response.status_code = 200
    set_response.json.return_value = {"ok": True}

    # Default strategy should write directly without read-before-write.
    mock_session.request.side_effect = [
        login_response,
        set_response,
        set_response,
    ]

    client.login()
    client.set_dhw_temperature(comfort=50.0, reduced=45.0)

    # Default DHW writes should use the stable data-items write flow.
    calls = [
        c for c in mock_session.request.call_args_list
        if "/api/v2/remote/dataItems/" in str(c) and "set" in str(c)
    ]
    assert len(calls) > 0


def test_set_dhw_temperature_raises_when_configured_data_item_path_fails(client):
    """Configured data item writes should not auto-fallback to another DHW route."""
    with patch.object(client, "_set_dhw_temperature_via_data_items") as mock_items:
        mock_items.side_effect = RemoconConnectionError("temporary failure")

        with pytest.raises(RemoconConnectionError, match="temporary failure"):
            client.set_dhw_temperature(comfort=50.0, reduced=44.0)

    mock_items.assert_called_once_with(50.0, 44.0)


def test_set_dhw_temperature_raises_when_configured_bsb_path_fails(client):
    """Configured bsbPlantData writes should fail immediately without fallback."""
    client._dhw_write_strategy = DHW_WRITE_STRATEGY_BSB_PLANTDATA
    with patch.object(client, "_set_dhw_temperature_via_bsb_plantdata") as mock_bsb:
        mock_bsb.side_effect = RemoconConnectionError("500 Server Error")

        with pytest.raises(RemoconConnectionError, match="500 Server Error"):
            client.set_dhw_temperature(comfort=50.0, reduced=44.0)

    mock_bsb.assert_called_once_with(50.0, 44.0)


def test_set_dhw_temperature_data_item_prefers_data_items(client_data_item):
    """data_item strategy should use the data item path and no fallback."""
    with patch.object(client_data_item, "set_data_item") as mock_set_data_item, patch.object(client_data_item, "_set_dhw_temperature_via_bsb_plantdata") as mock_bsb:
        client_data_item.set_dhw_temperature(comfort=49.0, reduced=41.0)

    mock_bsb.assert_not_called()
    mock_set_data_item.assert_any_call("DhwTimeProgComfortTemp", 49.0, zone=0)
    mock_set_data_item.assert_any_call("DhwTimeProgEconomyTemp", 41.0, zone=0)


def test_set_dhw_mode_respects_data_item_strategy(client):
    """Configured data_item writes should be used for DHW mode too."""
    client._dhw_write_strategy = DHW_WRITE_STRATEGY_DATA_ITEM

    with patch.object(client, "set_data_item") as mock_set_data_item, patch.object(client, "_request") as mock_request:
        client.set_dhw_mode(1)

    mock_request.assert_not_called()
    mock_set_data_item.assert_called_once_with("DhwMode", 1, zone=0)


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_dhw_mode(mock_session_class, client, mock_response_base):
    """Test setting DHW mode via the configured bsbPlantData path."""
    client._dhw_write_strategy = DHW_WRITE_STRATEGY_BSB_PLANTDATA
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    set_response = MagicMock()
    set_response.status_code = 200
    set_response.json.return_value = {"ok": True}

    mock_session.request.side_effect = [login_response, set_response]

    client.login()
    client.set_dhw_mode(2)

    # Verify endpoint was called
    calls = [c for c in mock_session.request.call_args_list if "dhwMode" in str(c)]
    assert len(calls) > 0


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_data_item(mock_session_class, client, mock_response_base, mock_v2_response):
    """Test setting arbitrary data items without read-before-write by default."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    set_response = MagicMock()
    set_response.status_code = 200
    set_response.json.return_value = {"ok": True}

    mock_session.request.side_effect = [login_response, set_response]

    client.login()
    client.set_data_item("ChFlowSetpointTemp", 28.0, zone=0)

    calls = [c for c in mock_session.request.call_args_list if "dataItems" in str(c) and "set" in str(c)]
    assert len(calls) > 0
    payload = calls[-1].kwargs["json"]
    assert payload["items"][0]["prevValue"] == 0


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_data_item_uses_static_defaults(mock_session_class):
    """Known items should use static prev defaults without read-before-write."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    set_response = MagicMock()
    set_response.status_code = 200
    set_response.json.return_value = {"ok": True}

    mock_session.request.side_effect = [login_response, set_response]

    client = RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
        data_item_prev_strategy=DATA_ITEM_PREV_STRATEGY_STATIC_DEFAULTS,
    )
    client.login()
    client.set_data_item("PlantMode", 1, zone=0)

    set_calls = [c for c in mock_session.request.call_args_list if "/set?umsys=si" in str(c)]
    payload = set_calls[-1].kwargs["json"]
    assert payload["items"][0]["prevValue"] == 6


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_data_item_read_before_write_strategy_reads_current_value(mock_session_class):
    """read_before_write should fetch current value before writing."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    get_response = MagicMock()
    get_response.status_code = 200
    get_response.json.return_value = {"items": [{"id": "PlantMode", "value": 3}]}

    set_response = MagicMock()
    set_response.status_code = 200
    set_response.json.return_value = {"ok": True}

    mock_session.request.side_effect = [login_response, get_response, set_response]

    client = RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
        data_item_prev_strategy=DATA_ITEM_PREV_STRATEGY_READ_BEFORE_WRITE,
    )
    client.login()
    client.set_data_item("PlantMode", 1, zone=0)

    requests_str = "\n".join(str(c) for c in mock_session.request.call_args_list)
    assert "/api/v2/remote/dataItems/TEST123/get?umsys=si" in requests_str

    set_calls = [c for c in mock_session.request.call_args_list if "/set?umsys=si" in str(c)]
    payload = set_calls[-1].kwargs["json"]
    assert payload["items"][0]["prevValue"] == 3


@patch("custom_components.elco_remocon.api.requests.Session")
def test_set_data_item_cache_or_static_uses_cached_prev_value(mock_session_class):
    """cache_or_static should reuse last written value as prevValue."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    set_response_1 = MagicMock()
    set_response_1.status_code = 200
    set_response_1.json.return_value = {"ok": True}

    set_response_2 = MagicMock()
    set_response_2.status_code = 200
    set_response_2.json.return_value = {"ok": True}

    mock_session.request.side_effect = [login_response, set_response_1, set_response_2]

    client = RemoconClient(
        email="test@example.com",
        password="password",
        gateway_id="TEST123",
        zone="1",
    )
    client.login()
    client.set_data_item("PlantMode", 1, zone=0)
    client.set_data_item("PlantMode", 0, zone=0)

    set_calls = [c for c in mock_session.request.call_args_list if "/set?umsys=si" in str(c)]
    assert len(set_calls) == 2
    first_payload = set_calls[0].kwargs["json"]
    second_payload = set_calls[1].kwargs["json"]
    assert first_payload["items"][0]["prevValue"] == 6
    assert second_payload["items"][0]["prevValue"] == 1


# ============================================================================
# Tests: Error Handling
# ============================================================================


@patch("custom_components.elco_remocon.api.requests.Session")
def test_login_auth_error(mock_session_class, client):
    """Test authentication error handling."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    error_response = MagicMock()
    error_response.status_code = 401
    mock_session.request.return_value = error_response

    from custom_components.elco_remocon.api import RemoconAuthError

    with pytest.raises(RemoconAuthError):
        client.login()


@patch("custom_components.elco_remocon.api.requests.Session")
def test_empty_data_error(mock_session_class, client):
    """Test error when API returns no data."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    empty_response = MagicMock()
    empty_response.status_code = 200
    empty_response.json.return_value = {"ok": True, "data": None}

    # legacy_first now retries via BSB when legacy returns empty data.
    mock_session.request.side_effect = [login_response, empty_response, empty_response]

    client.login()

    with pytest.raises(RemoconDataError):
        client._get_raw()


@patch("custom_components.elco_remocon.api.requests.Session")
def test_bsb_500_is_suppressed_before_escalation_threshold(mock_session_class, client, caplog):
    """BSB GetData HTTP 500 should be debug-only before escalation threshold is reached."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    error_response = MagicMock()
    error_response.status_code = 500
    error_response.headers = {"Content-Type": "text/html"}
    error_response.text = "<html><body>Internal Server Error</body></html>"
    error_response.raise_for_status.side_effect = requests.HTTPError(
        "500 Server Error: Internal Server Error",
        response=error_response,
    )

    mock_session.request.side_effect = [login_response, error_response]

    client.login()

    with caplog.at_level(logging.INFO, logger="custom_components.elco_remocon.api"):
        with pytest.raises(RemoconConnectionError):
            client._get_raw_bsb()

    assert not any(
        "BSB endpoint returned HTTP 500" in record.message and record.levelno == logging.INFO
        for record in caplog.records
    )
    assert not any(
        "API Request failed" in record.message and record.levelno >= logging.ERROR
        for record in caplog.records
    )


@patch("custom_components.elco_remocon.api.requests.Session")
def test_bsb_500_is_logged_after_escalation_threshold(mock_session_class, client, caplog):
    """BSB GetData HTTP 500 should be logged after repeated consecutive failures."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    error_response = MagicMock()
    error_response.status_code = 500
    error_response.headers = {"Content-Type": "text/html"}
    error_response.text = "<html><body>Internal Server Error</body></html>"
    error_response.raise_for_status.side_effect = requests.HTTPError(
        "500 Server Error: Internal Server Error",
        response=error_response,
    )

    mock_session.request.side_effect = [login_response, error_response, error_response, error_response]

    client.login()

    with caplog.at_level(logging.INFO, logger="custom_components.elco_remocon.api"):
        for _ in range(3):
            with pytest.raises(RemoconConnectionError):
                client._get_raw_bsb()

    assert any(
        "BSB endpoint returned HTTP 500" in record.message and record.levelno == logging.INFO
        for record in caplog.records
    )
    assert not any(
        "API Request failed" in record.message and record.levelno >= logging.ERROR
        for record in caplog.records
    )


@patch("custom_components.elco_remocon.api.requests.Session")
def test_generic_request_error_escalates_to_error_log_after_threshold(mock_session_class, client, caplog):
    """Generic request errors should only become error logs after repeated failures."""
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    login_response = MagicMock()
    login_response.status_code = 200
    login_response.json.return_value = {"ok": True}

    timeout_exc = requests.Timeout("Read timed out")

    mock_session.request.side_effect = [login_response, timeout_exc, timeout_exc, timeout_exc]

    client.login()

    with caplog.at_level(logging.ERROR, logger="custom_components.elco_remocon.api"):
        for _ in range(3):
            with pytest.raises(RemoconConnectionError):
                client._request("POST", "/api/v2/remote/dataItems/TEST123/get?umsys=si", json={})

    assert any(
        "API Request failed" in record.message and record.levelno >= logging.ERROR
        for record in caplog.records
    )


# ============================================================================
# Tests: Feature Flag Combinations
# ============================================================================


def test_features_with_multiple_zones():
    """Test that multiple zones are preserved except first zone number."""
    custom = {
        "zones": [
            {"num": 1, "name": "Zone 1"},
            {"num": 2, "name": "Zone 2"},
            {"num": 3, "name": "Zone 3"},
        ],
        "hpSys": True,
    }
    payload = _build_features_payload("1", custom)
    assert len(payload["zones"]) == 3
    assert payload["zones"][0]["num"] == 1  # First zone overridden
    assert payload["zones"][1]["num"] == 2  # Other zones unchanged
    assert payload["zones"][2]["num"] == 3


def test_features_payload_preserves_custom_fields():
    """Test that all custom fields are preserved in payload."""
    custom = {
        "zones": [{"num": 1, "customField": "customValue"}],
        "hpSys": True,
        "customTopLevel": "value",
        "customNumber": 42,
    }
    payload = _build_features_payload("1", custom)
    assert payload["zones"][0]["customField"] == "customValue"
    assert payload["customTopLevel"] == "value"
    assert payload["customNumber"] == 42
    assert payload["hpSys"] is True


# ============================================================================
# Tests: Read strategy selection
# ============================================================================


def test_get_raw_legacy_first_fallbacks_to_bsb_on_legacy_error(client):
    """Legacy-first strategy should fall back to BSB when legacy fails."""
    client._read_strategy = READ_STRATEGY_LEGACY_FIRST

    with patch.object(client, "_get_raw_legacy", side_effect=RemoconConnectionError("legacy failed")) as mock_legacy:
        with patch.object(client, "_get_raw_bsb", return_value={"plantData": {"outsideTemp": 23.0}}) as mock_bsb:
            raw = client._get_raw()

    assert raw["plantData"]["outsideTemp"] == 23.0
    mock_legacy.assert_called_once()
    mock_bsb.assert_called_once()


def test_get_raw_bsb_first_fallbacks_to_legacy_on_bsb_error(client):
    """BSB-first strategy should fall back to legacy when BSB fails."""
    client._read_strategy = READ_STRATEGY_BSB_FIRST

    with patch.object(client, "_get_raw_bsb", side_effect=RemoconConnectionError("bsb failed")) as mock_bsb:
        with patch.object(client, "_get_raw_legacy", return_value={"plantData": {"outsideTemp": 21.0}}) as mock_legacy:
            raw = client._get_raw()

    assert raw["plantData"]["outsideTemp"] == 21.0
    mock_bsb.assert_called_once()
    mock_legacy.assert_called_once()


def test_get_raw_legacy_only_does_not_call_bsb(client):
    """Legacy-only strategy should not call BSB endpoint."""
    client._read_strategy = READ_STRATEGY_LEGACY_ONLY

    with patch.object(client, "_get_raw_legacy", return_value={"plantData": {"outsideTemp": 19.0}}) as mock_legacy:
        with patch.object(client, "_get_raw_bsb") as mock_bsb:
            raw = client._get_raw()

    assert raw["plantData"]["outsideTemp"] == 19.0
    mock_legacy.assert_called_once()
    mock_bsb.assert_not_called()


def test_get_raw_bsb_only_does_not_call_legacy(client):
    """BSB-only strategy should not call legacy endpoint."""
    client._read_strategy = READ_STRATEGY_BSB_ONLY

    with patch.object(client, "_get_raw_bsb", return_value={"plantData": {"outsideTemp": 17.0}}) as mock_bsb:
        with patch.object(client, "_get_raw_legacy") as mock_legacy:
            raw = client._get_raw()

    assert raw["plantData"]["outsideTemp"] == 17.0
    mock_bsb.assert_called_once()
    mock_legacy.assert_not_called()
