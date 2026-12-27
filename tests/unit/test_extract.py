"""Unit tests for live mocked HTTP extractors and offline git-history fallback."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from pasajes_y_vuelos.extract import (
    BOLIVIA_TZ,
    FIDS_RAW_COLUMNS,
    NAABOL_BASE_URL,
    NAABOL_SESSION_URL,
    PASAJES_RAW_COLUMNS,
    TODOPASAJE_AUTH_URL,
    TODOPASAJE_BUS_URL,
    TODOPASAJE_BUS_WINDOWS_URL,
    TODOPASAJE_FLIGHTS_URL,
    _build_naabol_session,
    _build_todopasaje_session,
    extract_fids,
    extract_fids_from_git_history,
    extract_pasajes,
    extract_pasajes_from_git_history,
    fetch_buses_for_date,
    fetch_fids_live,
    fetch_flights_for_date,
    fetch_pasajes_live,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class _FakeFidsSession:
    def __init__(self, responses: dict[tuple[str, str], list[_FakeResponse | Exception]]) -> None:
        self.verify = True
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, url: str, params: dict[str, Any] | None = None, timeout: int = 30) -> _FakeResponse:
        self.calls.append((url, params))
        if url == NAABOL_SESSION_URL:
            return _FakeResponse(200, {})
        assert url == NAABOL_BASE_URL
        key = (params["aero"], params["tipo"])
        queue = self.responses[key]
        nxt = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


class _FakeTodoPasajeSession:
    def __init__(self) -> None:
        self.verify = True
        self.post_calls: list[tuple[str, Any]] = []
        self.get_calls: list[tuple[str, dict[str, Any] | None]] = []
        self.flight_429_remaining = 1

    def post(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        data: Any = None,
        json: Any = None,
        timeout: int = 30,
    ) -> _FakeResponse:
        self.post_calls.append((url, json or data))
        if url == TODOPASAJE_AUTH_URL:
            return _FakeResponse(200, {"access_token": "tok-12345"})
        if url == TODOPASAJE_FLIGHTS_URL:
            if self.flight_429_remaining > 0:
                self.flight_429_remaining -= 1
                return _FakeResponse(429, {})
            return _FakeResponse(
                200,
                {
                    "groups": [
                        {
                            "priceTotal": 553.0,
                            "departureFlights": [
                                {
                                    "airline": {"name": "BOLIVIANA DE AVIACION", "iata": "OB"},
                                    "airportOrigin": {"iataCode": "LPB", "city": "La Paz"},
                                    "airportDestiny": {"iataCode": "CBB", "city": "Cochabamba"},
                                    "departureDatetime": "2026-12-27 08:00",
                                    "arrivalDatetime": "2026-12-27 08:45",
                                    "duration": "00:45",
                                    "connections": [{"flightNumber": "603"}],
                                }
                            ],
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected POST URL: {url}")

    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> _FakeResponse:
        self.get_calls.append((url, params))
        if url == TODOPASAJE_BUS_URL:
            return _FakeResponse(
                200,
                [
                    {
                        "origin": "LA PAZ",
                        "destination": "COCHABAMBA",
                        "nameCompany": "BOLIVAR",
                        "company": 110,
                        "codBus": "B01",
                        "departureDate": "2026-12-27 21:00",
                        "arrivalDate": "2026-12-28 04:00",
                        "category": "SEMI CAMA",
                        "typeBus": "BUS",
                        "hours": 7,
                        "minutes": 0,
                        "price": 100.0,
                        "priceMax": 120.0,
                        "minimum": 90.0,
                    }
                ],
            )
        if url == TODOPASAJE_BUS_WINDOWS_URL:
            return _FakeResponse(
                200,
                [
                    {
                        "origin": "LA PAZ",
                        "destination": "COCHABAMBA",
                        "nameCompany": "EL DORADO",
                        "company": 115,
                        "codBus": "000",
                        "departureCode": 261227010,
                        "departureDate": "2026-12-27 22:00",
                        "arrivalDate": "2026-12-28 05:00",
                        "category": "CAMA",
                        "typeBus": "BUS",
                        "hours": 7,
                        "minutes": 0,
                        "price": 0.0,
                        "priceMax": 0.0,
                        "minimum": 0.0,
                    }
                ],
            )
        raise AssertionError(f"Unexpected GET URL: {url}")


def test_default_sessions_enforce_strict_tls() -> None:
    assert _build_naabol_session().verify is True
    assert _build_todopasaje_session().verify is True


def test_fetch_fids_live_preserves_empty_ruta0_uses_polite_delay_and_retries() -> None:
    sleeps: list[float] = []
    fake_session = _FakeFidsSession(
        {
            ("El ALTo", "S"): [
                RuntimeError("transient timeout"),
                _FakeResponse(
                    200,
                    [
                        {
                            "AEROPUERTO": "El Alto",
                            "TIPO_OPERACION": "S",
                            "FECHA_HORA_FORMAT": "2026-12-27 08:00:00",
                            "FECHA": "27/12/2026",
                            "FECHA_HORA": "08:00",
                            "NRO_VUELO": "601",
                            "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION",
                            "ID_EMPRESA": "B50015",
                            "RUTA0": "",  # Empty RUTA0 MUST NOT be dropped!
                            "HORA_ESTIMADA": "08:00",
                            "HORA_REAL": "",
                            "NRO_PUERTA": "2",
                            "OBSERVACION": "    ",
                            "OBSERVACION_INGLES": "ON TIME" + " " * 43,
                            "COD_COMENTARIO": "8",
                            "IDDW_ITINERARIO": "1",
                            "ID_ITINERARIO": "2",
                            "CORRELATIVO": "3",
                        }
                    ],
                ),
            ],
            ("El ALTo", "L"): [
                _FakeResponse(
                    200,
                    [
                        {
                            "AEROPUERTO": "El Alto",
                            "TIPO_OPERACION": "L",
                            "FECHA_HORA_FORMAT": "2026-12-27 09:00:00",
                            "FECHA": "27/12/2026",
                            "FECHA_HORA": "09:00",
                            "NRO_VUELO": "602",
                            "NOMBRE_AEROLINEA": "TAMep",
                            "ID_EMPRESA": "T1",
                            "RUTA0": "COCHABAMBA",
                            "HORA_ESTIMADA": "09:00",
                            "HORA_REAL": "09:02",
                            "NRO_PUERTA": "1",
                            "OBSERVACION": "EN HORARIO",
                            "OBSERVACION_INGLES": "ON TIME",
                            "COD_COMENTARIO": "8",
                            "IDDW_ITINERARIO": "4",
                            "ID_ITINERARIO": "5",
                            "CORRELATIVO": "6",
                        }
                    ],
                )
            ],
        }
    )

    df = fetch_fids_live(
        airports=["El ALTo"],
        session=fake_session,
        request_delay=0.3,
        max_attempts=3,
        now=datetime(2026, 12, 27, 10, 0, 0, tzinfo=BOLIVIA_TZ),
        sleep_fn=sleeps.append,
    )

    assert list(df.columns) == FIDS_RAW_COLUMNS
    assert len(df) == 2
    assert "" in df["RUTA0"].tolist(), "Empty RUTA0 row must be preserved for explicit quarantine"
    # Backoff sleep from retry (2.0s) AND polite delay (0.3s) between S and L
    assert 2.0 in sleeps
    assert 0.3 in sleeps


def test_fetch_pasajes_live_handles_oauth_429_backoff_and_zero_price_windows() -> None:
    sleeps: list[float] = []
    fake_session = _FakeTodoPasajeSession()

    df = fetch_pasajes_live(
        days=1,
        rutas_vuelos=[("LPB", "CBB")],
        rutas_flota=[("LA PAZ", "COCHABAMBA")],
        session=fake_session,
        request_delay=0.3,
        max_attempts=3,
        now=datetime(2026, 12, 27, 10, 0, 0, tzinfo=BOLIVIA_TZ),
        sleep_fn=sleeps.append,
    )

    assert list(df.columns) == PASAJES_RAW_COLUMNS
    assert len(df) == 3  # 1 flight + 1 paid bus + 1 counter-window zero-price bus
    assert set(df["tipo_transporte"]) == {"VUELO", "BUS"}
    assert 0.0 in df["precio_bob"].tolist()
    assert 553.0 in df["precio_bob"].tolist()
    assert 5.0 in sleeps, "HTTP 429 must trigger 5.0s rate-limit backoff"
    assert 0.3 in sleeps, "Polite 0.3s inter-request delay must be invoked"


def test_offline_git_history_fallback_fids_and_pasajes(tmp_path: Path) -> None:
    # Directly verify fallback loaders succeed offline against the real repo history
    fids_df, fids_mode, fids_ref, fids_meta = extract_fids_from_git_history(REPO_ROOT)
    assert fids_mode == "git_fallback"
    assert not fids_df.empty
    assert list(fids_df.columns) == FIDS_RAW_COLUMNS
    assert fids_meta["rows"] == len(fids_df)
    assert fids_ref

    pasajes_df, pasajes_mode, pasajes_ref, pasajes_meta = extract_pasajes_from_git_history(REPO_ROOT)
    assert pasajes_mode == "git_fallback"
    assert not pasajes_df.empty
    assert list(pasajes_df.columns) == PASAJES_RAW_COLUMNS
    assert pasajes_meta["rows"] == len(pasajes_df)
    assert pasajes_ref

    # End-to-end extract_fids / extract_pasajes in pure offline --fallback mode
    fids_res = extract_fids(
        data_dir=tmp_path,
        output_dir=tmp_path / "raw",
        mode="fallback",
        repo_root=REPO_ROOT,
    )
    pasajes_res = extract_pasajes(
        data_dir=tmp_path,
        output_dir=tmp_path / "raw",
        mode="fallback",
        repo_root=REPO_ROOT,
    )
    assert fids_res.output_path.exists()
    assert fids_res.provenance_path.exists()
    assert pasajes_res.output_path.exists()
    assert pasajes_res.provenance_path.exists()

    prov = json.loads(fids_res.provenance_path.read_text(encoding="utf-8"))
    assert prov["source_mode"] == "git_fallback"
    assert prov["row_count"] == fids_res.row_count > 0


def test_extract_live_mode_raises_on_failure(tmp_path: Path) -> None:
    class _BrokenSession:
        verify = True

        def get(self, *args: Any, **kwargs: Any) -> Any:
            raise ConnectionError("network disabled")

        def post(self, *args: Any, **kwargs: Any) -> Any:
            raise ConnectionError("network disabled")

    with pytest.raises(RuntimeError):
        extract_fids(
            data_dir=tmp_path,
            output_dir=tmp_path / "raw",
            mode="live",
            repo_root=REPO_ROOT,
            session=_BrokenSession(),
            request_delay=0.0,
            max_attempts=1,
            sleep_fn=lambda _: None,
        )

    with pytest.raises(RuntimeError):
        extract_pasajes(
            data_dir=tmp_path,
            output_dir=tmp_path / "raw",
            days=1,
            mode="live",
            repo_root=REPO_ROOT,
            session=_BrokenSession(),
            request_delay=0.0,
            max_attempts=1,
            sleep_fn=lambda _: None,
        )


def test_todopasaje_non200_non429_logs_warning_and_sleeps_backoff(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Transient502Session:
        def __init__(self) -> None:
            self.flight_attempts = 0
            self.bus_attempts = 0

        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            self.flight_attempts += 1
            if self.flight_attempts == 1:
                return _FakeResponse(502, {})
            return _FakeResponse(200, {"groups": []})

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            self.bus_attempts += 1
            if self.bus_attempts == 1:
                return _FakeResponse(503, {})
            return _FakeResponse(200, [])

    session = _Transient502Session()
    flight_sleeps: list[float] = []
    bus_sleeps: list[float] = []

    with caplog.at_level("WARNING", logger="pasajes_y_vuelos.extract"):
        fetch_flights_for_date(
            "tok",
            "2026-12-27",
            "2026-12-27 10:00:00",
            [("LPB", "CBB")],
            session=session,
            request_delay=0.0,
            max_attempts=2,
            sleep_fn=flight_sleeps.append,
        )
        fetch_buses_for_date(
            "tok",
            "2026-12-27",
            "2026-12-27 10:00:00",
            [("LA PAZ", "COCHABAMBA")],
            session=session,
            request_delay=0.0,
            max_attempts=2,
            sleep_fn=bus_sleeps.append,
        )

    assert flight_sleeps == [1.0]
    assert bus_sleeps == [1.0]
    assert "HTTP 502" in caplog.text
    assert "HTTP 503" in caplog.text


def test_fetch_flights_for_date_parses_amadeus_data_segments_and_live_empty_still_raises(
    tmp_path: Path,
) -> None:
    class _AmadeusOffersSession:
        verify = True

        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            if url == TODOPASAJE_AUTH_URL:
                return _FakeResponse(200, {"access_token": "tok-amadeus"})
            assert url == TODOPASAJE_FLIGHTS_URL
            return _FakeResponse(
                200,
                {
                    "data": [
                        {
                            "segments": [
                                {
                                    "origin": "LPB",
                                    "destination": "VVI",
                                    "airline": "OB",
                                    "airlineName": "BOLIVIANA DE AVIACION",
                                    "flightNumber": "OB701",
                                    "departureDateTime": "2026-04-11T08:00:00",
                                    "arrivalDateTime": "2026-04-11T09:10:00",
                                    "cabin": "ECONOMICA",
                                    "duration": "01:10",
                                }
                            ],
                            "price": {"total": 950.0, "amount": 950.0},
                        },
                        {
                            "segments": [
                                {
                                    "origin": "LPB",
                                    "destination": "CBB",
                                    "airline": "OB",
                                    "airlineName": "BOLIVIANA DE AVIACION",
                                    "flightNumber": "OB601",
                                    "departureDateTime": "2026-04-11T10:00:00",
                                    "arrivalDateTime": "2026-04-11T10:45:00",
                                    "cabin": "EJECUTIVA",
                                    "duration": "00:45",
                                },
                                {
                                    "origin": "CBB",
                                    "destination": "VVI",
                                    "airline": "OB",
                                    "airlineName": "BOLIVIANA DE AVIACION",
                                    "flightNumber": "OB602",
                                    "departureDateTime": "2026-04-11T11:30:00",
                                    "arrivalDateTime": "2026-04-11T12:20:00",
                                },
                            ],
                            "duration": "02:20",
                            "price": {"amount": 1120.0},
                        },
                    ]
                },
            )

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            return _FakeResponse(200, [])

    rows = fetch_flights_for_date(
        "tok-amadeus",
        "2026-04-11",
        "2026-04-11 07:00:00",
        [("LPB", "VVI")],
        session=_AmadeusOffersSession(),
        request_delay=0.0,
        max_attempts=1,
        sleep_fn=lambda _: None,
    )
    assert len(rows) == 2
    for row in rows:
        assert list(row.keys()) == PASAJES_RAW_COLUMNS

    direct, multileg = rows
    assert direct["origen_codigo"] == "LPB"
    assert direct["destino_codigo"] == "VVI"
    assert direct["empresa_aerolinea"] == "BOLIVIANA DE AVIACION"
    assert direct["codigo_empresa"] == "OB"
    assert direct["numero_vuelo_bus"] == "OB701"
    assert direct["fecha_hora_salida"] == "2026-04-11T08:00:00"
    assert direct["fecha_hora_llegada"] == "2026-04-11T09:10:00"
    assert direct["categoria_cabina"] == "ECONOMICA"
    assert direct["es_escala"] is False
    assert direct["numero_escalas"] == 0
    assert direct["escalas_duracion"] == "Directo (01:10)"
    assert direct["precio_bob"] == 950.0

    assert multileg["numero_vuelo_bus"] == "OB601 / OB602"
    assert multileg["es_escala"] is True
    assert multileg["numero_escalas"] == 1
    assert multileg["escalas_duracion"] == "1 escala (CBB) - 02:20"
    assert multileg["categoria_cabina"] == "EJECUTIVA"
    assert multileg["precio_bob"] == 1120.0

    # Empty live response MUST still raise RuntimeError in --live mode
    class _EmptyLiveSession:
        verify = True

        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            if url == TODOPASAJE_AUTH_URL:
                return _FakeResponse(200, {"access_token": "tok-empty"})
            return _FakeResponse(200, {"groups": [], "data": []})

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            return _FakeResponse(200, [])

    with pytest.raises(RuntimeError, match="0 filas"):
        extract_pasajes(
            data_dir=tmp_path,
            output_dir=tmp_path / "raw",
            days=1,
            mode="live",
            repo_root=REPO_ROOT,
            session=_EmptyLiveSession(),
            request_delay=0.0,
            max_attempts=1,
            sleep_fn=lambda _: None,
        )


