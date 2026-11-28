"""入参校验与 API 守卫辅助。"""
from __future__ import annotations

from app.db import rows_to_list

from services import 规则 as rule_svc


def require_fields(body: dict, fields: list[str]) -> tuple[bool, str]:
    for f in fields:
        if f not in body or body[f] in (None, ""):
            return False, f"缺少字段 {f}"
    return True, ""


def positive_int(value, name: str = "值") -> tuple[bool, str, int]:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return False, f"{name}须为整数", 0
    if n <= 0:
        return False, f"{name}须大于零", 0
    return True, "", n


def finite_float(value, name: str = "值") -> tuple[bool, str, float]:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return False, f"{name}须为数字", 0.0
    if x != x:
        return False, f"{name}无效", 0.0
    return True, "", x


def sanitize_direction(raw: str) -> str:
    if raw in ("多", "买", "long", "BUY"):
        return "多"
    if raw in ("空", "卖", "short", "SELL"):
        return "空"
    return "多"


def sanitize_offset(raw: str) -> str:
    if raw in ("开", "open", "OPEN"):
        return "开"
    if raw in ("平", "close", "CLOSE"):
        return "平"
    return "开"


def verify_rule_versions(conn) -> dict:
    """规则版本册核对：现行唯一、指纹回读相符、影沉只读。

    旧规影被误标现行（多册现行）或指纹对不上时必须报红，
    不得把混册状态核成一路绿。
    """
    problems: list[str] = []
    versions = rows_to_list(conn.execute("SELECT * FROM 规则版本册 ORDER BY id"))
    if not versions:
        problems.append("规则版本册为空，键版未封")
    现行 = [v for v in versions if v["状态"] == "现行"]
    if len(现行) != 1:
        problems.append(f"现行键版须唯一，实际 {len(现行)} 册")
    for v in versions:
        if v["状态"] not in ("现行", "影沉"):
            problems.append(f"{v['版本号']} 状态非法: {v['状态']}")
        键集 = {
            r["键"]: r["值"]
            for r in conn.execute(
                "SELECT 键, 值 FROM 规则键值 WHERE 版本_id=?", (v["id"],)
            ).fetchall()
        }
        if not 键集:
            problems.append(f"{v['版本号']} 键册为空")
            continue
        if rule_svc.计算指纹(键集) != v["指纹"]:
            problems.append(f"{v['版本号']} 指纹回读不符")
        票据数 = conn.execute(
            "SELECT COUNT(DISTINCT 票据) d FROM 规则键值 WHERE 版本_id=?", (v["id"],)
        ).fetchone()["d"]
        if 票据数 != 1:
            problems.append(f"{v['版本号']} 键册票据不唯一（{票据数} 张）")
    影沉 = [v for v in versions if v["状态"] == "影沉"]
    return {
        "ok": not problems,
        "problems": problems,
        "现行版本": 现行[0]["版本号"] if len(现行) == 1 else None,
        "现行指纹": 现行[0]["指纹"] if len(现行) == 1 else None,
        "影沉册数": len(影沉),
        "版本册数": len(versions),
    }