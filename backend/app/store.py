"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 补采（补测）请求独立存放，不属于 18 个业务模块，不参与模块计数
        self._resample_table: list[dict[str, Any]] = []
        self._tables["_resample_requests"] = self._resample_table
        # 报告证据附件按报告id懒建，同样不进入业务模块计数
        self._evidence_tables: dict[int, list[dict[str, Any]]] = {}

    def module_names(self) -> list[str]:
        # 下划线开头的内部表不作为业务模块对外暴露
        return sorted(name for name in self._tables if not name.startswith("_"))

    def rows(self, module: str) -> list[dict[str, Any]]:
        # 内部表统一走专用访问器，保证任何调用方拿到的都是同一份列表
        if module == "_resample_requests":
            return self.resample_requests()
        if module.startswith("_report_evidence_"):
            report_id = int(module.rsplit("_", 1)[1])
            return self.report_evidence(report_id)
        return self._tables.setdefault(module, [])

    def resample_requests(self) -> list[dict[str, Any]]:
        """补采请求专用表：始终指向同一份内部表，避免 setdefault 生成脱节空表。"""
        return self._resample_table

    def report_evidence(self, report_id: int) -> list[dict[str, Any]]:
        """报告证据附件专用表：每份报告一张内部表，不进入业务模块计数。"""
        return self._evidence_tables.setdefault(report_id, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
