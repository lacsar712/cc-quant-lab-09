"""规则键值维护：换版册、规锁与指纹。

口径冻结模型：
- 规则版本册：一版一行，恰好一册「现行」，其余「影沉」只读；
- 规则键值：按版本分册（版本_id + 键 唯一），新旧键分册不可并读；
- 换版：规锁内旧册影沉、新册整册冻结写入，版本行与键值行同票；
- 拦截只读现行册生效键；换版指纹可回读核对。
"""
from __future__ import annotations

import hashlib
import threading
from datetime import datetime

from app.db import rows_to_list

# 规锁：改规（换版）与下单过闸共用一把，进程内串行，防新旧口径互盖。
规则锁 = threading.RLock()


def 计算指纹(键集: dict) -> str:
    """键集合的换版指纹：排序键值对哈希，可回读重算核对。"""
    canon = "\n".join(f"{k}={键集[k]}" for k in sorted(键集))
    return "FP" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12]


def _现行版本行(conn):
    return conn.execute(
        "SELECT * FROM 规则版本册 WHERE 状态='现行' ORDER BY id DESC LIMIT 1"
    ).fetchone()


def current_version(conn) -> dict | None:
    row = _现行版本行(conn)
    return {k: row[k] for k in row.keys()} if row else None


def current_fingerprint(conn) -> str:
    row = _现行版本行(conn)
    return str(row["指纹"]) if row else ""


def _册键(conn, version_id: int) -> dict:
    rows = conn.execute(
        "SELECT 键, 值 FROM 规则键值 WHERE 版本_id=?", (version_id,)
    ).fetchall()
    return {r["键"]: r["值"] for r in rows}


def list_rules(conn) -> list[dict]:
    """规则台列表：只列现行册生效键，不与影沉册并读。"""
    row = _现行版本行(conn)
    if row:
        cur = conn.execute(
            """SELECT 键, 值, 说明, 票据, 更新时间 FROM 规则键值
               WHERE 版本_id=? ORDER BY 键""",
            (row["id"],),
        )
        return rows_to_list(cur)
    cur = conn.execute(
        "SELECT 键, 值, 说明, 票据, 更新时间 FROM 规则键值 WHERE 版本_id=0 ORDER BY 键"
    )
    return rows_to_list(cur)


def list_versions(conn) -> list[dict]:
    """版本册：现行与影沉全量，影沉只读。"""
    return rows_to_list(conn.execute("SELECT * FROM 规则版本册 ORDER BY id DESC"))


def shadow_keys(conn, version_id: int) -> dict:
    """影沉层只读取册：仅供回读核对，拦截链路不得调用。"""
    row = conn.execute(
        "SELECT id FROM 规则版本册 WHERE id=? AND 状态='影沉'", (version_id,)
    ).fetchone()
    if not row:
        return {}
    return _册键(conn, version_id)


def get_rule(conn, key: str, default: str = "") -> str:
    """现行拦截只读生效键：只读现行册，未封版老库回退按键直读。"""
    row = _现行版本行(conn)
    if row:
        r = conn.execute(
            "SELECT 值 FROM 规则键值 WHERE 版本_id=? AND 键=?", (row["id"], key)
        ).fetchone()
    else:
        r = conn.execute("SELECT 值 FROM 规则键值 WHERE 键=? ORDER BY id DESC", (key,)).fetchone()
    if not r:
        return default
    return str(r["值"])


def switch_version(conn, changes: dict, note: str = "", ticket: str | None = None) -> dict:
    """换版：旧册影沉只读，新册整册冻结写入；版本行与键值行同票双写。

    规锁内串行，与下单过闸互斥；键集未变则幂等返回现行册，不造空版。
    """
    净 = {str(k).strip(): str(v) for k, v in (changes or {}).items() if str(k).strip()}
    with 规则锁:
        conn.commit()  # 清掉本连接未决事务，保证锁内读到最新快照
        cur = _现行版本行(conn)
        键集 = dict(_册键(conn, cur["id"])) if cur else {}
        键集.update(净)
        指纹 = 计算指纹(键集)
        if cur and 指纹 == cur["指纹"]:
            out = {k: cur[k] for k in cur.keys()}
            out["幂等"] = True
            return out
        说明簿 = (
            {
                r["键"]: r["说明"]
                for r in conn.execute(
                    "SELECT 键, 说明 FROM 规则键值 WHERE 版本_id=?", (cur["id"],)
                ).fetchall()
            }
            if cur
            else {}
        )
        票据 = ticket or "SW" + datetime.now().strftime("%Y%m%d%H%M%S%f")
        if cur:
            conn.execute("UPDATE 规则版本册 SET 状态='影沉' WHERE id=?", (cur["id"],))
        序号 = conn.execute("SELECT COUNT(*) c FROM 规则版本册").fetchone()["c"] + 1
        版本号 = f"v{序号}"
        conn.execute(
            """INSERT INTO 规则版本册 (版本号, 指纹, 状态, 票据, 说明)
               VALUES (?,?, '现行', ?, ?)""",
            (版本号, 指纹, 票据, note or "换版"),
        )
        vid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        for k in sorted(键集):
            conn.execute(
                """INSERT INTO 规则键值 (版本_id, 键, 值, 说明, 票据)
                   VALUES (?,?,?,?,?)""",
                (vid, k, 键集[k], 说明簿.get(k) or "", 票据),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM 规则版本册 WHERE id=?", (vid,)).fetchone()
        return {k: row[k] for k in row.keys()}


def upsert_rule(conn, key: str, value: str, note: str = "") -> dict:
    """规则台单键改：键值已冻结成册，改键即换版。"""
    v = switch_version(conn, {key: value}, note or f"改键 {key}")
    return {
        "键": key.strip(),
        "值": str(value),
        "说明": note,
        "版本号": v["版本号"],
        "指纹": v["指纹"],
        "票据": v["票据"],
    }


def ensure_sealed(conn) -> dict | None:
    """版本册为空时，以当前键值集合封 v1 现行（首启种子与老库升级同路）。"""
    if conn.execute("SELECT COUNT(*) c FROM 规则版本册").fetchone()["c"] > 0:
        return None
    rows = conn.execute(
        "SELECT 键, 值, 说明 FROM 规则键值 WHERE 版本_id=0 ORDER BY 键"
    ).fetchall()
    if not rows:
        return None
    键集 = {r["键"]: r["值"] for r in rows}
    说明簿 = {r["键"]: (r["说明"] or "") for r in rows}
    指纹 = 计算指纹(键集)
    票据 = "SEED-V1"
    conn.execute(
        """INSERT INTO 规则版本册 (版本号, 指纹, 状态, 票据, 说明)
           VALUES ('v1', ?, '现行', ?, '种子封版')""",
        (指纹, 票据),
    )
    vid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    for k in sorted(键集):
        conn.execute(
            """INSERT INTO 规则键值 (版本_id, 键, 值, 说明, 票据)
               VALUES (?,?,?,?,?)""",
            (vid, k, 键集[k], 说明簿[k], 票据),
        )
    conn.execute("DELETE FROM 规则键值 WHERE 版本_id=0")
    row = conn.execute("SELECT * FROM 规则版本册 WHERE id=?", (vid,)).fetchone()
    return {k: row[k] for k in row.keys()}


def 口径说明(conn) -> str:
    """拦截口径中文行：键版 + 指纹 + 生效阈值，规则页直接展示。"""
    v = current_version(conn)
    if not v:
        return "规则未封版"
    键集 = _册键(conn, v["id"])
    return (
        f"键版 {v['版本号']} · 指纹 {v['指纹']} · "
        f"单品种上限 {键集.get('max_lots', '-')} 手 · "
        f"单日亏损线 {键集.get('max_daily_loss', '-')} 元 · "
        f"滑点 {键集.get('slippage_ticks', '-')} 跳 · "
        f"手续费率 {键集.get('commission_rate', '-')}"
    )
