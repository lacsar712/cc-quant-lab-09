# -*- coding: utf-8 -*-
"""骨签 quant-09-规则换版拒旧 · 失败测甲：旧规口径仍放行。

事故剧本（fixtures/rule_caliber_switch.json）：夹具键旧规再下单。
规则键值换到新版口径后，持旧版指纹的开平单必须被拒并提示回刷；
新版指纹下的单子按新版口径拦截或放行。
"""
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "rule_caliber_switch.json"


def _剧本():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _品种_id(client):
    resp = await client.get("/api/symbols")
    items = (await resp.get_json()).get("items") or []
    assert items
    return items[0]["id"]


async def test_换版后旧口径开平必拒(client):
    剧 = _剧本()
    await _login(client)
    sid = await _品种_id(client)

    # 夹具键旧规：现行口径须与夹具旧版键一致（种子即旧口径）
    rules = await client.get("/api/rules")
    assert rules.status_code == 200
    rj = await rules.get_json()
    现行 = {r["键"]: r["值"] for r in rj.get("items", [])}
    for k, v in 剧["旧版键"].items():
        assert 现行.get(k) == v, f"夹具旧规键 {k} 未就位"
    旧指纹 = rj.get("指纹")
    assert 旧指纹, "规则台须给出换版指纹"

    # 换版：规则台切到夹具新版键
    sw = await client.post("/api/rules/switch", json={"changes": 剧["新版键"], "note": "测甲换版"})
    assert sw.status_code == 200
    swj = await sw.get_json()
    新指纹 = swj.get("指纹")
    assert 新指纹 and 新指纹 != 旧指纹, "换版后指纹必须翻新"

    # 事故复现：持旧版指纹按旧口径下 30 手（旧口径 50 手内合法）——必须拒
    试 = 剧["试单"]
    stale = await client.post(
        "/api/sim/order",
        json={
            "symbol_id": sid,
            "direction": 试["方向"],
            "offset": 试["开平"],
            "lots": 试["手数"],
            "rule_fingerprint": 旧指纹,
        },
    )
    assert stale.status_code == 400, "旧口径开平未拒，换版拦截失效"
    sj = await stale.get_json()
    assert sj.get("stale") is True, "旧指纹拒单须带 stale 标记以便回刷"
    assert "换版" in (sj.get("error") or "")

    # 新版指纹 + 超新口径手数（30 > 新上限 5）——风控按新口径拦截
    over = await client.post(
        "/api/sim/order",
        json={
            "symbol_id": sid,
            "direction": 试["方向"],
            "offset": 试["开平"],
            "lots": 试["手数"],
            "rule_fingerprint": 新指纹,
        },
    )
    assert over.status_code == 400
    oj = await over.get_json()
    assert not oj.get("stale"), "新指纹单不得误判为旧版"
    assert "上限" in (oj.get("error") or "")

    # 新版指纹 + 新口径内手数 —— 放行，且成交须钉在新版指纹上
    ok = await client.post(
        "/api/sim/order",
        json={
            "symbol_id": sid,
            "direction": 试["方向"],
            "offset": 试["开平"],
            "lots": 3,
            "rule_fingerprint": 新指纹,
        },
    )
    assert ok.status_code == 200
    okj = await ok.get_json()
    assert okj.get("ok") is True
    assert okj.get("规则指纹") == 新指纹, "成交必须钉住下单时的规则指纹"

    # 旧客户端不带指纹 —— 同样拒回刷，不得按默认口径放行
    bare = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1},
    )
    assert bare.status_code == 400
    bj = await bare.get_json()
    assert bj.get("stale") is True
