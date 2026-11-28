# -*- coding: utf-8 -*-
"""骨签 quant-09-规则换版拒旧 · 失败测乙：校验把旧规影误标现行绿。

换版后旧规键册必须影沉为只读层，校验服务须能识别
"旧规影被误标现行"（多册现行 / 指纹对不上）并报红，
不得把混册状态核成一路绿。
"""
import json
import os
import sqlite3
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "rule_caliber_switch.json"


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


def _直改版本状态(版本号, 状态):
    """模拟事故：绕过服务层直接把旧规影册标回现行。"""
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    try:
        conn.execute("UPDATE 规则版本册 SET 状态=? WHERE 版本号=?", (状态, 版本号))
        conn.commit()
    finally:
        conn.close()


async def test_校验识别旧规影误标(client):
    剧 = json.loads(FIXTURE.read_text(encoding="utf-8"))
    await _login(client)

    # 换一版：旧册影沉，新册现行
    sw = await client.post(
        "/api/rules/switch", json={"changes": 剧["新版键"], "note": "测乙换版"}
    )
    assert sw.status_code == 200
    新指纹 = (await sw.get_json()).get("指纹")

    # 正常态：校验须绿，且影沉一册、指纹可回读
    v1 = await client.get("/api/rules/verify")
    assert v1.status_code == 200
    v1j = await v1.get_json()
    assert v1j.get("ok") is True, f"正常换版后校验不得报红: {v1j}"
    assert v1j.get("影沉册数") == 1, "旧规键册须影沉一册只读"
    assert v1j.get("现行指纹") == 新指纹, "校验回读指纹须与换版指纹一致"

    # 造事故：把旧规影册误标回现行（双现行并立）
    _直改版本状态("v1", "现行")
    v2 = await client.get("/api/rules/verify")
    assert v2.status_code == 200
    v2j = await v2.get_json()
    assert v2j.get("ok") is False, "旧规影误标现行，校验不得给绿"
    assert any("现行" in p for p in v2j.get("problems", [])), "问题清单须点明现行册异常"

    # 误标期间规则台读集合不得并读两册：仍只读换版后的现行册
    rules = await client.get("/api/rules")
    rj = await rules.get_json()
    assert rj.get("指纹") == 新指纹, "误标期间规则台不得漂回旧册"
    现行键 = {r["键"]: r["值"] for r in rj.get("items", [])}
    assert 现行键.get("max_lots") == 剧["新版键"]["max_lots"], "新旧键分册不得并读"

    # 恢复影沉：校验回绿
    _直改版本状态("v1", "影沉")
    v3 = await client.get("/api/rules/verify")
    assert (await v3.get_json()).get("ok") is True
