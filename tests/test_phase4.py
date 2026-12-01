import os
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import bcrypt
import jwt
import pytest

import main
from test_api import CATALOG, TRANSCRIPT, attempt, client, upload


def register_and_login(client, username=None):
    username = username or f"phase4_{uuid.uuid4().hex}"
    credentials = {"username": username, "password": "MyPass1!"}
    assert client.post("/api/v1/auth/register", json=credentials).status_code == 201
    response = client.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 200
    return username, response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def owner(client):
    username, token = register_and_login(client)
    assert upload(client, "/api/v1/admin/catalog/import", CATALOG).status_code == 200
    path = f"/api/v1/students/{username}"
    assert (
        client.post(
            f"{path}/history/import",
            headers=auth(token),
            files={"file": ("transcript.html", TRANSCRIPT, "text/html")},
        ).status_code
        == 201
    )
    return username, token, path


def test_auth_lifecycle(client):
    username, token = register_and_login(client)
    duplicate = client.post(
        "/api/v1/auth/register", json={"username": username, "password": "OtherPass!"}
    )
    assert 400 <= duplicate.status_code < 500
    for name, password in [
        (username, "wrong"),
        ("nonexistent_" + uuid.uuid4().hex, "anything"),
    ]:
        assert (
            client.post(
                "/api/v1/auth/login", json={"username": name, "password": password}
            ).status_code
            == 401
        )
    claims = jwt.decode(token, options={"verify_signature": False})
    assert len(token) > 30
    assert claims["sub"] == username and claims["role"] == "student"
    assert claims["exp"] > time.time()
    admin = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin"}
    )
    assert admin.status_code == 200
    assert (
        jwt.decode(admin.json()["access_token"], options={"verify_signature": False})[
            "role"
        ]
        == "admin"
    )
    assert (
        client.post(
            "/api/v1/auth/register", json={"username": "admin", "password": "hijack"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/auth/register", json={"username": "", "password": ""}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/auth/register", json={"username": "long", "password": "é" * 40}
        ).status_code
        == 422
    )


def test_bola_import(client, owner):
    username, token, path = owner
    _, wrong = register_and_login(client)
    admin = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin"}
    ).json()["access_token"]
    for headers in [{}, auth(wrong), auth(admin), auth("not-a-jwt")]:
        result = client.post(
            f"{path}/history/import",
            headers=headers,
            files={"file": ("transcript.html", TRANSCRIPT, "text/html")},
        )
        assert result.status_code == 401
    assert (
        client.post(
            f"{path}/history/import",
            headers=auth(token),
            files={"file": ("transcript.html", TRANSCRIPT, "text/html")},
        ).status_code
        == 201
    )
    assert client.get(f"{path}/profile", headers=auth(token)).json()["history"]


@pytest.mark.parametrize("endpoint", ["profile", "plan", "recommendations"])
def test_rbac_owner_and_admin(client, owner, endpoint):
    username, token, path = owner
    _, wrong = register_and_login(client)
    admin = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin"}
    ).json()["access_token"]
    assert client.get(f"{path}/{endpoint}").status_code == 401
    assert client.get(f"{path}/{endpoint}", headers=auth(wrong)).status_code == 401
    assert client.get(f"{path}/{endpoint}", headers=auth(token)).status_code == 200
    assert client.get(f"{path}/{endpoint}", headers=auth(admin)).status_code == 200
    assert client.get(f"/api/v1/students/unknown/{endpoint}").status_code == 401
    assert (
        client.get(
            f"/api/v1/students/unknown/{endpoint}", headers=auth(admin)
        ).status_code
        == 404
    )


def test_rate_limit_first_ten_then_429(client, owner):
    username, token, path = owner
    statuses = [
        client.get(f"{path}/audit-report", headers=auth(token)).status_code
        for _ in range(11)
    ]
    assert statuses == [200] * 10 + [429]
    renewed = client.post(
        "/api/v1/auth/login", json={"username": username, "password": "MyPass1!"}
    ).json()["access_token"]
    result = client.get(f"{path}/audit-report", headers=auth(renewed))
    assert result.status_code == 429 and 1 <= int(result.headers["Retry-After"]) <= 60
    _, other = register_and_login(client)
    assert client.get(f"{path}/audit-report", headers=auth(other)).status_code == 200


def test_recommendations_topological_layers(client, owner):
    username, token, path = owner
    result = client.get(f"{path}/recommendations", headers=auth(token))
    assert result.status_code == 200
    data = result.json()
    assert data["student_id"] == username
    pathway = data["recommended_pathway"]
    assert isinstance(pathway, list)
    indices = {
        main.normalize_course_code(code): i
        for i, term in enumerate(pathway)
        for code in term["courses"]
    }
    assert set(indices) == {"COSC2000", "COSC3000", "COSC4000", "ITEC3000", "COSC4999"}
    assert sum(len(term["courses"]) for term in pathway) == len(indices)
    assert indices["COSC2000"] < indices["COSC3000"] < indices["COSC4000"]
    assert indices["COSC2000"] == indices["ITEC3000"] == indices["COSC4999"] == 0
    assert [main.term_key(t["term"]) for t in pathway] == sorted(
        main.term_key(t["term"]) for t in pathway
    )
    assert client.get(f"{path}/recommendations", headers=auth(token)).json() == data
    assert client.get(f"{path}/profile", headers=auth(token)).json()["history"]


local_only = pytest.mark.skipif(
    bool(os.getenv("API_BASE_URL")), reason="In-process boundary and storage tests"
)


@local_only
def test_salted_password_storage(client):
    first, _ = register_and_login(client)
    second, _ = register_and_login(client)
    left = main.app.state.users[first]["password_hash"]
    right = main.app.state.users[second]["password_hash"]
    assert left != right and left != b"MyPass1!"
    assert bcrypt.checkpw(b"MyPass1!", left)


@local_only
@pytest.mark.parametrize(
    "kind",
    ["expired", "tampered", "unsigned", "wrong-key", "missing-claims", "invalid-role"],
)
def test_invalid_tokens(client, owner, kind):
    username, token, path = owner
    claims = {"sub": username, "role": "student", "exp": int(time.time()) + 3600}
    if kind == "expired":
        claims["exp"] = int(time.time()) - 60
    elif kind == "missing-claims":
        del claims["exp"]
    elif kind == "invalid-role":
        claims["role"] = "admin"
    key = (
        "wrong-secret-key-at-least-thirty-two-bytes"
        if kind == "wrong-key"
        else main.JWT_SECRET
    )
    token = jwt.encode(claims, key, algorithm="HS256")
    if kind == "tampered":
        payload = token.split(".")
        payload[1] = payload[1][:-2] + "AA"
        token = ".".join(payload)
    elif kind == "unsigned":
        token = jwt.encode(claims, "", algorithm="none")
    for endpoint in ["profile", "plan", "recommendations"]:
        assert client.get(f"{path}/{endpoint}", headers=auth(token)).status_code == 401
    assert (
        client.post(
            f"{path}/history/import",
            headers=auth(token),
            files={"file": ("transcript.html", TRANSCRIPT, "text/html")},
        ).status_code
        == 401
    )


@local_only
def test_sliding_window_boundary_and_ip(client, owner, monkeypatch):
    _, _, path = owner

    class Clock:
        @staticmethod
        def monotonic():
            return moment[0]

    moment = [100.0]
    monkeypatch.setattr(main, "time", Clock)
    for _ in range(10):
        assert client.get(f"{path}/audit-report").status_code == 200
    moment[0] = 159.999
    assert client.get(f"{path}/audit-report").status_code == 429
    moment[0] = 160.0
    assert client.get(f"{path}/audit-report").status_code == 200
    assert len(main.app.state.audit_requests[("ip", "testclient")]) == 1


@local_only
def test_rate_limit_concurrent_requests(client, owner):
    _, token, path = owner
    with ThreadPoolExecutor(max_workers=12) as executor:
        statuses = list(
            executor.map(
                lambda _: client.get(
                    f"{path}/audit-report", headers=auth(token)
                ).status_code,
                range(12),
            )
        )
    assert statuses.count(200) == 10 and statuses.count(429) == 2


@local_only
def test_cycle_missing_prerequisite_and_empty_pathway(client, owner):
    _, token, path = owner
    main.courses.clear()
    main.courses.update(
        {
            "ABCD1000": {"prerequisites": ["ABCD2000"]},
            "ABCD2000": {"prerequisites": ["ABCD1000"]},
        }
    )
    assert client.get(f"{path}/recommendations", headers=auth(token)).status_code == 409
    main.courses["ABCD2000"]["prerequisites"] = ["ABCD9999"]
    assert client.get(f"{path}/recommendations", headers=auth(token)).status_code == 409
    main.courses.clear()
    assert (
        client.get(f"{path}/recommendations", headers=auth(token)).json()[
            "recommended_pathway"
        ]
        == []
    )
    main.courses["COSC1000"] = {"prerequisites": []}
    assert (
        client.get(f"{path}/recommendations", headers=auth(token)).json()[
            "recommended_pathway"
        ]
        == []
    )


@local_only
def test_term_progression_and_future_completion():
    assert main.next_term((26, 3)) == (27, 0)
    assert main.next_term((27, 0)) == (27, 2)
    assert main.next_term((27, 2)) == (27, 3)
    assert main.first_recommendation_term([attempt("COSC1000", "98F", 3)]) == (99, 0)
    assert (
        main.first_recommendation_term([attempt("COSC1000", "invalid", 3)])
        != main.UNKNOWN_TERM
    )
