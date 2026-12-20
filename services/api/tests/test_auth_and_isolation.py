from __future__ import annotations

import httpx

from .conftest import CSRF, GOA, decide, login, make_client, new_conversation, pending_approval, send


async def test_health(client: httpx.AsyncClient):
    assert (await client.get("/health")).json()["status"] == "ok"
    ready = (await client.get("/health/ready")).json()
    assert ready["status"] == "ready" and ready["indexed_documents"] >= 69
    assert ready["adapter_is_mock"] is True


async def test_protected_endpoints_require_auth(client: httpx.AsyncClient):
    for path in ["/api/v1/me", "/api/v1/conversations", "/api/v1/approvals", "/api/v1/memories", "/api/v1/projects"]:
        r = await client.get(path)
        assert r.status_code == 401, path
        assert r.json()["error"]["code"] == "not_authenticated"


async def test_register_login_logout(client: httpx.AsyncClient):
    r = await client.post("/api/v1/auth/register", json={"email": "New@Example.com", "password": "a-long-password",
                                                         "display_name": "New"})
    assert r.status_code == 201
    assert r.json()["email"] == "new@example.com"
    assert "password" not in r.text and "hash" not in r.text
    assert (await client.get("/api/v1/me")).status_code == 200
    dup = await client.post("/api/v1/auth/register", json={"email": "new@example.com", "password": "a-long-password",
                                                           "display_name": "Dup"})
    assert dup.status_code == 409
    assert (await client.post("/api/v1/auth/logout")).status_code == 204
    assert (await client.get("/api/v1/me")).status_code == 401
    bad = await client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": "wrong-password"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "invalid_credentials"


async def test_weak_password_rejected(client: httpx.AsyncClient):
    r = await client.post("/api/v1/auth/register", json={"email": "x@example.com", "password": "short",
                                                         "display_name": "X"})
    assert r.status_code == 422


async def test_csrf_header_required_for_cookie_writes(client: httpx.AsyncClient):
    await login(client)
    r = await client.post("/api/v1/conversations", json={}, headers={"x-requested-with": ""})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"


async def test_identity_comes_from_session_not_body(client: httpx.AsyncClient):
    await login(client)
    me = (await client.get("/api/v1/me")).json()
    r = await client.post("/api/v1/conversations", json={"title": "x", "user_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 201
    convs = (await client.get("/api/v1/conversations")).json()
    assert len(convs) == 1 and me["id"]  # created for the session user; the injected field is ignored


async def test_user_isolation_across_every_resource():
    async with make_client() as a:
        await login(a, "demo@ssquare.studio")
        cid = await new_conversation(a)
        run = await send(a, cid, GOA)
        assert run["status"] == "awaiting_approval"
        appr = await pending_approval(a)
        await a.put("/api/v1/memories", json={"category": "colours", "key": "palette", "value": "sand and teal"})
        mem_id = (await a.get("/api/v1/memories")).json()[0]["id"]
        assert (await decide(a, appr, "approve")).status_code == 200
        from .conftest import wait_run
        done = await wait_run(a, run["id"])
        project_id = done["result"]["project_id"]

        transport = httpx.ASGITransport(app=a.app)  # type: ignore[attr-defined]
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=CSRF) as b:
            await login(b, "demo2@ssquare.studio")
            assert (await b.get("/api/v1/conversations")).json() == []
            assert (await b.get(f"/api/v1/conversations/{cid}")).status_code == 404
            assert (await b.get(f"/api/v1/conversations/{cid}/messages")).status_code == 404
            assert (await b.post(f"/api/v1/conversations/{cid}/messages", json={"content": "hi"})).status_code == 404
            assert (await b.get(f"/api/v1/runs/{run['id']}")).status_code == 404
            assert (await b.get(f"/api/v1/runs/{run['id']}/events/history")).status_code == 404
            assert (await b.get(f"/api/v1/runs/{run['id']}/trace")).status_code == 404
            assert (await b.get(f"/api/v1/approvals/{appr['approval_id']}")).status_code == 404
            assert (await decide(b, appr, "reject")).status_code == 404
            assert (await b.get("/api/v1/memories")).json() == []
            assert (await b.delete(f"/api/v1/memories/{mem_id}")).status_code == 404
            assert (await b.get("/api/v1/projects")).json()["projects"] == []
            assert (await b.get(f"/api/v1/projects/{project_id}")).status_code == 404
        # user A still sees everything
        assert len((await a.get("/api/v1/memories")).json()) == 1
        assert (await a.get(f"/api/v1/projects/{project_id}")).status_code == 200


async def test_guest_sessions_are_private_and_expire(client: httpx.AsyncClient):
    from datetime import timedelta

    from copilot_api.db.models import User
    from copilot_api.services.guests import purge_expired_guests
    from sqlalchemy import update

    r = await client.post("/api/v1/auth/guest")
    assert r.status_code == 201 and r.json()["is_demo"]
    cid = (await client.post("/api/v1/conversations", json={})).json()["id"]
    transport = httpx.ASGITransport(app=client.app)  # type: ignore[attr-defined]
    async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=CSRF) as other:
        assert (await other.post("/api/v1/auth/guest")).status_code == 201
        assert (await other.get("/api/v1/conversations")).json() == []
        assert (await other.get(f"/api/v1/conversations/{cid}")).status_code == 404
    deps = client.deps  # type: ignore[attr-defined]
    async with deps.db.transaction() as s:
        await s.execute(update(User).where(User.email.like("guest-%"))
                        .values(created_at=User.created_at - timedelta(hours=25)))
    assert await purge_expired_guests(deps) == 2
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_per_ip_limits_ignore_forged_forwarded_for():
    """A caller cannot dodge the per-IP guest limit by writing its own X-Forwarded-For entries."""
    from .conftest import make_settings

    async with make_client(make_settings(guests_per_hour_per_ip=2, trusted_proxy_hops=1)) as c:
        codes = []
        for i in range(3):
            r = await c.post("/api/v1/auth/guest", headers={"x-forwarded-for": f"6.6.6.{i}, 203.0.113.7"})
            codes.append(r.status_code)
            c.cookies.clear()
        assert codes == [201, 201, 429]


async def test_proxy_client_ip_needs_the_shared_secret():
    from .conftest import make_settings

    secret = "s" * 40
    async with make_client(make_settings(guests_per_hour_per_ip=1, proxy_shared_secret=secret)) as c:
        forged = {"x-copilot-client-ip": "198.51.100.1", "x-copilot-proxy-secret": "wrong"}
        assert (await c.post("/api/v1/auth/guest", headers=forged)).status_code == 201
        c.cookies.clear()
        # The forged header was ignored, so this caller is still counted by its own address.
        assert (await c.post("/api/v1/auth/guest", headers={**forged, "x-copilot-client-ip": "198.51.100.2"})
                ).status_code == 429
        c.cookies.clear()
        good = {"x-copilot-client-ip": "198.51.100.3", "x-copilot-proxy-secret": secret}
        assert (await c.post("/api/v1/auth/guest", headers=good)).status_code == 201


async def test_sign_in_endpoints_require_the_csrf_header():
    """Another site's form cannot start a session for a visitor: sign-in needs the header a form cannot set."""
    async with make_client() as c:
        bare = httpx.AsyncClient(transport=c._transport, base_url="http://test")
        async with bare:
            assert (await bare.post("/api/v1/auth/guest")).status_code == 403
            assert (await bare.post("/api/v1/auth/login", json={"email": "demo@ssquare.studio",
                                                                "password": "copilot-demo-2026"})).status_code == 403
            assert (await bare.post("/api/v1/auth/register", json={"email": "x@example.com", "password": "a" * 12,
                                                                   "display_name": "X"})).status_code == 403
        assert (await c.post("/api/v1/auth/guest")).status_code == 201
