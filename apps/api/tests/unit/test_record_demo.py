"""record_demo.py's client (T-131): a recording outlives one access token.

On a CPU, three plans take longer than the access token's 15 minutes. The recorder
signs in again when the API answers 401, then asks once more.
"""

import sys
from pathlib import Path

import httpx
import pytest
import respx

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import record_demo  # noqa: E402

API = "http://api.test"


@respx.mock
def test_an_expired_token_signs_in_again_and_asks_once_more() -> None:
    respx.post(f"{API}/api/v1/auth/register").respond(201, json={"id": "u1"})
    login = respx.post(f"{API}/api/v1/auth/login")
    login.side_effect = [
        httpx.Response(200, json={"access_token": "first"}),
        httpx.Response(200, json={"access_token": "second"}),
    ]
    job = respx.get(f"{API}/api/v1/jobs/j1")
    job.side_effect = [
        httpx.Response(401, json={"error": {"code": "auth_required"}}),
        httpx.Response(200, json={"id": "j1", "status": "running"}),
    ]
    recorder = record_demo.Recorder(API)
    recorder.sign_up()

    assert recorder.call("GET", "/jobs/j1") == {"id": "j1", "status": "running"}
    assert login.call_count == 2
    assert [c.request.headers["authorization"] for c in job.calls] == [
        "Bearer first",
        "Bearer second",
    ]


@respx.mock
def test_a_second_401_stops_the_recording() -> None:
    respx.post(f"{API}/api/v1/auth/register").respond(201, json={"id": "u1"})
    respx.post(f"{API}/api/v1/auth/login").respond(200, json={"access_token": "t"})
    respx.get(f"{API}/api/v1/jobs/j1").respond(401, json={"error": {"code": "auth_required"}})
    recorder = record_demo.Recorder(API)
    recorder.sign_up()

    with pytest.raises(SystemExit, match="401"):
        recorder.call("GET", "/jobs/j1")
