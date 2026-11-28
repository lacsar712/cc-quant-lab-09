# -*- coding: utf-8 -*-
"""骨签 quant-09-规则换版拒旧 · 争用失败测：改规与下单并发互盖。

改规（换版）与下单并打：无规锁时旧规新规互盖、拦截失效。
规锁顶住的串行语义下：
- 下单只可能钉死在某一个版本的指纹上，且该版本口径必须容得下成交手数；
- 换版双写两轨（版本册 + 键值册）同票同指纹，终态恰好一册现行；
- 换版落定时起，旧指纹开平一律拒。
"""
import threading

import pytest


def _备库(tmp_path, monkeypatch):
    db_file = tmp_path / "race.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    from app.db import init_db
    from app.seed import seed_database

    init_db(str(db_file))
    seed_database(str(db_file))
    return str(db_file)


def test_改规与下单并发不互盖(tmp_path, monkeypatch):
    _备库(tmp_path, monkeypatch)
    from app.db import get_db
    from services import 仿真 as sim_svc
    from services import 规则 as rule_svc
    from services import 校验 as val_svc

    with get_db() as conn:
        旧指纹 = rule_svc.current_fingerprint(conn)
        assert 旧指纹, "种子须封出现行键版指纹"

    异常 = []
    下单回执 = []
    换版回执 = []
    齐发 = threading.Barrier(6)

    def 换版(上限):
        try:
            齐发.wait(timeout=10)
            with get_db() as conn:
                r = rule_svc.switch_version(conn, {"max_lots": str(上限)}, f"争用换版{上限}")
            换版回执.append(r)
        except Exception as e:  # noqa: BLE001 - 测试要收齐所有异常形态
            异常.append(f"换版{上限}: {e!r}")

    def 下单(序号):
        try:
            齐发.wait(timeout=10)
            with get_db() as conn:
                r = sim_svc.simulate_order(
                    conn, 1, "多", "开", 30, None, rule_fp=旧指纹
                )
            下单回执.append((序号, r))
        except Exception as e:  # noqa: BLE001
            异常.append(f"下单{序号}: {e!r}")

    线程 = [threading.Thread(target=换版, args=(5,)), threading.Thread(target=换版, args=(8,))]
    线程 += [threading.Thread(target=下单, args=(i,)) for i in range(4)]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join(timeout=30)

    assert not 异常, f"并发互盖/锁未顶住: {异常}"
    assert len(下单回执) == 4, "下单请求不得丢失"
    assert len(换版回执) == 2, "换版请求不得丢失"

    with get_db() as conn:
        # 双写联查：成交钉的指纹，其版本口径必须容得下 30 手
        成交 = conn.execute("SELECT 手数, 规则指纹 FROM 仿真成交").fetchall()
        for t in 成交:
            册 = conn.execute(
                "SELECT id FROM 规则版本册 WHERE 指纹=?", (t["规则指纹"],)
            ).fetchone()
            assert 册, f"成交指纹 {t['规则指纹']} 在版本册查无此册"
            上限行 = conn.execute(
                "SELECT 值 FROM 规则键值 WHERE 版本_id=? AND 键='max_lots'", (册["id"],)
            ).fetchone()
            assert 上限行 and int(上限行["值"]) >= t["手数"], (
                f"互盖事故：{t['手数']}手成交钉在口径上限 {上限行 and 上限行['值']} 的键版上"
            )
        # 同票：每册版本的票据与其键值行票据一致且唯一
        票 = conn.execute(
            """SELECT v.版本号, v.票据, COUNT(DISTINCT k.票据) d, MIN(k.票据) m
               FROM 规则版本册 v JOIN 规则键值 k ON k.版本_id=v.id
               GROUP BY v.id"""
        ).fetchall()
        assert 票 and all(r["d"] == 1 and r["m"] == r["票据"] for r in 票), "换版双写须同票"
        # 终态：恰好一册现行，校验回绿
        现行数 = conn.execute(
            "SELECT COUNT(*) c FROM 规则版本册 WHERE 状态='现行'"
        ).fetchone()["c"]
        assert 现行数 == 1, "现行键版必须唯一"
        核 = val_svc.verify_rule_versions(conn)
        assert 核.get("ok") is True, f"并发落尘后校验不得红: {核}"

        # 旧口径自此一律拒：持旧指纹再下必 stale
        r = sim_svc.simulate_order(conn, 1, "多", "开", 1, None, rule_fp=旧指纹)
        assert not r.get("ok") and r.get("stale"), "换版落定时起旧指纹开平一律拒"

    # 每个下单回执非黑即白：要么钉旧指纹成交（换版前过闸），要么 stale 拒
    for 序号, r in 下单回执:
        if r.get("ok"):
            assert r.get("规则指纹") == 旧指纹, f"回执{序号} 指纹钉错册: {r}"
        else:
            assert r.get("stale"), f"回执{序号} 非 stale 的拒单在争用测里不许出现: {r}"
