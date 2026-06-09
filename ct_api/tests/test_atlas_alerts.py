async def test_list_alerts_seeds_and_reports_unread(client):
    r = await client.get("/api/v1/alerts")
    assert r.status_code == 200
    alerts = r.json()
    assert len(alerts) == 5
    by_id = {a["id"]: a for a in alerts}
    # al-1..al-3 seeded unread, al-4/al-5 seeded read
    assert by_id["al-1"]["unread"] is True
    assert by_id["al-4"]["unread"] is False
    assert by_id["al-1"]["detail"]["actions"][0] == "Expedite PO #44120"


async def test_mark_one_read(client):
    await client.get("/api/v1/alerts")  # seed
    r = await client.patch("/api/v1/alerts/al-1/read")
    assert r.status_code == 200
    by_id = {a["id"]: a for a in (await client.get("/api/v1/alerts")).json()}
    assert by_id["al-1"]["unread"] is False


async def test_mark_all_read(client):
    await client.get("/api/v1/alerts")
    r = await client.patch("/api/v1/alerts/read-all")
    assert r.status_code == 200
    assert all(a["unread"] is False for a in (await client.get("/api/v1/alerts")).json())


async def test_mark_read_missing_alert_404(client):
    await client.get("/api/v1/alerts")
    assert (await client.patch("/api/v1/alerts/nope/read")).status_code == 404
