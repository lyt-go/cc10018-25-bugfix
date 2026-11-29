"""缺测误报修复与补采/复核全流程测试。

覆盖需求：
1. 缺测 pH 不再被当成 0 触发告警，站点健康度不再误扣分；明确填写的 0.0 仍按阈值判定。
2. 水质评估证据区分缺测、有效实测、超出范围三类结果。
3. 评价报告工作台可用有效低氧读数完成审核；缺测 pH 只能标记待补测，不能作为异常证据签发。
4. 补采必须同站同样本，站点归属核对并过滤相邻站点。
5. 已引用读数保留原值与引用时间，补报不回写覆盖原报告材料。
6. 迟到补测值已提交但首个确认未返回时，复核结论为需重核实测；中断后重开草稿仍见已受理凭据。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seed import SEED_ROWS
from app.store import store

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_store():
    """每个用例前把内存仓库恢复成种子数据，保证跨用例互不干扰。"""
    store._tables = {
        name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
    }
    store._resample_table = []
    store._tables["_resample_requests"] = store._resample_table
    store._evidence_tables = {}
    yield


@pytest.fixture()
def huanghai_records():
    """构造黄海两笔记录：一笔空 pH + DO 3.5；另一笔实录 pH 0.0。"""
    created: list[int] = []

    def _create(values: dict) -> int:
        resp = client.post("/api/water_quality", json={"values": values})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True, body["message"]
        rid = body["entry"]["id"]
        created.append(rid)
        return rid

    missing_ph_id = _create({
        "监测站点": "黄海监测站",
        "水温读数": "19.2",
        "盐度读数": "31.8",
        "溶解氧": "3.5",
        "pH值": "",
        "浊度": "",
        "监测时间": "2026-11-20",
        "备注说明": "缺pH与浊度的低氧采样",
    })
    zero_ph_id = _create({
        "监测站点": "黄海监测站",
        "水温读数": "20.1",
        "盐度读数": "32.0",
        "溶解氧": "6.1",
        "pH值": "0.0",
        "浊度": "2.0",
        "监测时间": "2026-11-21",
        "备注说明": "明确实录 pH 0.0",
    })
    yield missing_ph_id, zero_ph_id
    # 内存仓库，测试间无需额外清理


class TestMissingValueNotZero:
    """缺测不得伪造成 0。"""

    def test_missing_ph_does_not_raise_ph_alert(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        resp = client.get("/api/pipeline/analysis-chain?station=黄海监测站")
        data = resp.json()
        node = next(n for n in data["chain"]
                    if n["module"] == "water_quality" and n["record_id"] == missing_ph_id)

        ph = node["measurements"]["pH值"]
        assert ph["result"] == "缺测"
        assert ph["value"] is None
        assert "缺测指标" in " ".join(node["issues"])
        # 缺测 pH 不能产生 pH 异常问题，也不能伪造成 0 进入告警
        assert not any(issue for issue in node["issues"] if issue.startswith("pH值"))
        ph_alerts = [a for a in data["alerts"] if a.startswith("水质异常(pH=")]
        # pH 告警只来自真实超限读数（种子 pH=6.2 与另一笔实录 pH=0.0），缺测记录贡献为零
        assert set(ph_alerts) == {"水质异常(pH=6.2)", "水质异常(pH=0.0)"}

    def test_missing_ph_but_valid_low_do_still_alerts(self, huanghai_records):
        """同一次采样缺 pH 不影响溶解氧 3.5 的合法低氧告警。"""
        missing_ph_id, _ = huanghai_records
        resp = client.get("/api/pipeline/analysis-chain?station=黄海监测站")
        data = resp.json()
        node = next(n for n in data["chain"]
                    if n["module"] == "water_quality" and n["record_id"] == missing_ph_id)

        do = node["measurements"]["溶解氧"]
        assert do["result"] == "超出范围"
        assert do["value"] == 3.5
        assert any(alert == "低氧预警(DO=3.5)" for alert in data["alerts"])

    def test_explicit_zero_ph_is_judged_by_threshold(self, huanghai_records):
        """明确填入的 0.0 是有效实测，必须照现行阈值判为超限。"""
        _, zero_ph_id = huanghai_records
        resp = client.get("/api/pipeline/analysis-chain?station=黄海监测站")
        data = resp.json()
        node = next(n for n in data["chain"]
                    if n["module"] == "water_quality" and n["record_id"] == zero_ph_id)

        ph = node["measurements"]["pH值"]
        assert ph["result"] == "超出范围"
        assert ph["value"] == 0.0
        assert any("pH=0.0" in alert for alert in data["alerts"])

    def test_station_health_not_penalized_for_missing_ph(self):
        """在干净站点上对比：缺测 pH 不扣分，DO 3.5 低氧只扣一次 25 分。"""
        station = "健康度核验专用站"
        # 先放一笔全部有效的基线记录
        client.post("/api/water_quality", json={"values": {
            "监测站点": station, "水温读数": "18.0", "盐度读数": "32.0",
            "溶解氧": "7.0", "pH值": "8.0", "浊度": "3.0",
            "监测时间": "2026-11-10", "备注说明": "基线",
        }})
        baseline = client.get(
            f"/api/pipeline/station-health?station={station}").json()
        assert baseline["scores"]["water_quality"] == 100

        # 再放一笔缺 pH、DO=3.5 的记录
        resp = client.post("/api/water_quality", json={"values": {
            "监测站点": station, "水温读数": "19.2", "盐度读数": "31.8",
            "溶解氧": "3.5", "pH值": "", "浊度": "",
            "监测时间": "2026-11-20", "备注说明": "缺pH低氧",
        }})
        missing_id = resp.json()["entry"]["id"]

        scored = client.get(
            f"/api/pipeline/station-health?station={station}").json()
        # 旧实现会把缺测 pH 当 0 再扣 20，共扣 45；修复后只扣 DO 的 25
        assert baseline["scores"]["water_quality"] - scored["scores"]["water_quality"] == 25
        assert any(f"记录{missing_id}:pH值" in item
                   for item in scored["missing_indicators"])

    def test_three_way_classification_in_evidence(self, huanghai_records):
        missing_ph_id, zero_ph_id = huanghai_records
        ev1 = client.get(f"/api/review/water-evidence/{missing_ph_id}").json()["evidence"]
        assert ev1["measurements"]["pH值"]["result"] == "缺测"
        assert ev1["measurements"]["溶解氧"]["result"] == "超出范围"
        # 逐指标评价只覆盖参与阈值判定的 pH、溶解氧、浊度
        assert set(ev1["measurements"].keys()) == {"pH值", "溶解氧", "浊度"}
        assert ev1["evidence_status"] == "待补测"
        assert ev1["signable_as_abnormal"] is False

        ev2 = client.get(f"/api/review/water-evidence/{zero_ph_id}").json()["evidence"]
        assert ev2["measurements"]["pH值"]["result"] == "超出范围"
        assert ev2["evidence_status"] == "异常证据"
        assert ev2["signable_as_abnormal"] is True


class TestResampleWorkflow:
    """补采请求：同站同样本、站点核对、迟到补测与中断恢复。"""

    def test_open_resample_requires_same_station(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        # 相邻/错误站点必须被过滤
        resp = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海营养盐监测站",
        })
        body = resp.json()
        assert body["ok"] is False
        assert "站点归属核对失败" in body["message"]

        # 未提供站点同样拒绝
        resp = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值",
        })
        assert resp.json()["ok"] is False

        # 原站点发起成功
        resp = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海监测站",
        })
        body = resp.json()
        assert body["ok"] is True
        assert body["request"]["status"] == "待受理"

    def test_cannot_resample_indicator_with_real_reading(self, huanghai_records):
        _, zero_ph_id = huanghai_records
        resp = client.post("/api/review/resample-requests", json={
            "record_id": zero_ph_id, "indicator": "pH值", "station": "黄海监测站",
        })
        assert resp.json()["ok"] is False

    def test_late_resample_value_blocks_report_until_confirmed(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        report_id = self._create_draft_report()

        # 关联证据：缺测 pH 标记待补测，但 DO 3.5 低氧证据被受理
        attach = client.post(f"/api/review/reports/{report_id}/evidence", json={
            "record_id": missing_ph_id, "station": "黄海监测站",
        }).json()
        assert attach["ok"] is True
        assert attach["attachment"]["review_state"] == "待补测"

        detail = client.get(f"/api/review/reports/{report_id}").json()["review"]
        assert detail["can_submit"] is False
        assert detail["review_decision"] == "需重核实测"
        # 缺 pH 不影响同次采样溶解氧 3.5 的合法告警证据，仍可用于审核
        signable = detail["materials_summary"]["signable_abnormal_evidence"]
        do_evidence = next(item for item in signable if item["indicator"] == "溶解氧")
        assert do_evidence["value"] == 3.5
        assert do_evidence["usable_while_pending"] is True
        # 待补测状态整条不计入已受理材料；低氧读数保留在证据明细中
        assert detail["materials_summary"]["pending_count"] == 1

        # 待补测时禁止提交报告
        submit = client.post(f"/api/review/reports/{report_id}/submit").json()
        assert submit["ok"] is False

        # 发起并受理补采
        req = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海监测站",
        }).json()["request"]
        client.post(f"/api/review/resample-requests/{req['id']}/accept")

        # 交错补录迟到 pH 5.9，但首个确认没有返回
        submitted = client.post(f"/api/review/resample-requests/{req['id']}/submit", json={
            "value": "5.9", "station": "黄海监测站",
        }).json()
        assert submitted["ok"] is True
        assert submitted["request"]["status"] == "待确认"

        # 再次复核：仍需重核实测，不能沿旧证据签发
        detail = client.get(f"/api/review/reports/{report_id}").json()["review"]
        assert detail["can_submit"] is False
        assert detail["review_decision"] == "需重核实测"
        attachment = detail["attachments"][0]
        assert attachment["review_state"] == "补测待确认"
        assert attachment["resample_progress"][0]["submitted_value"] == 5.9

        # 引用快照仍是原空值，未被迟到补报回写
        assert attachment["readings_snapshot"]["pH值"] in (None, "")
        assert attachment["referenced_at"]

        # 首个确认返回后补测并入原记录（留痕），但旧报告快照保持不变
        confirmed = client.post(f"/api/review/resample-requests/{req['id']}/confirm").json()
        assert confirmed["ok"] is True
        row = client.get(f"/api/water_quality/{missing_ph_id}").json()
        assert float(row["pH值"]) == 5.9
        assert row["resample_history"][0]["previous_value"] in (None, "")
        assert float(row["resample_history"][0]["resampled_value"]) == 5.9

        detail = client.get(f"/api/review/reports/{report_id}").json()["review"]
        attachment = detail["attachments"][0]
        assert attachment["readings_snapshot"]["pH值"] in (None, "")

        # 新分析应基于新读数产生 pH 5.9 超限告警
        chain = client.get("/api/pipeline/analysis-chain?station=黄海监测站").json()
        node = next(n for n in chain["chain"]
                    if n["module"] == "water_quality" and n["record_id"] == missing_ph_id)
        assert node["measurements"]["pH值"]["result"] == "超出范围"
        assert node["measurements"]["pH值"]["value"] == 5.9

    def test_interrupted_request_keeps_accepted_credential(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        req = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "浊度", "station": "黄海监测站",
        }).json()["request"]
        client.post(f"/api/review/resample-requests/{req['id']}/accept")

        # 返回前中断
        interrupted = client.post(f"/api/review/resample-requests/{req['id']}/interrupt").json()
        assert interrupted["ok"] is True
        assert interrupted["request"]["status"] == "已中断"

        # 重新打开草稿：已受理的那版凭据仍在，且可以补报
        listed = client.get("/api/review/resample-requests").json()
        found = next(item for item in listed["items"] if item["id"] == req["id"])
        assert found["accepted_at"] is not None
        assert found["status"] == "已中断"

        again = client.post(f"/api/review/resample-requests/{req['id']}/submit", json={
            "value": "12.3", "station": "黄海监测站",
        }).json()
        assert again["ok"] is True
        assert again["request"]["submitted_value"] == 12.3

    def test_resample_submit_rejects_wrong_station(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        req = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海监测站",
        }).json()["request"]
        client.post(f"/api/review/resample-requests/{req['id']}/accept")
        resp = client.post(f"/api/review/resample-requests/{req['id']}/submit", json={
            "value": "5.9", "station": "东海监测站",
        }).json()
        assert resp["ok"] is False
        assert "站点归属核对失败" in resp["message"]

    def test_resample_rejects_empty_value(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        req = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海监测站",
        }).json()["request"]
        client.post(f"/api/review/resample-requests/{req['id']}/accept")
        resp = client.post(f"/api/review/resample-requests/{req['id']}/submit", json={
            "value": "", "station": "黄海监测站",
        }).json()
        assert resp["ok"] is False

    @staticmethod
    def _create_draft_report() -> int:
        resp = client.post("/api/assessment_report", json={"values": {
            "报告标题": "黄海缺测复核专项报告",
            "监测周期": "2026-11",
            "评价海域": "黄海",
            "环境等级": "",
            "主要结论": "",
            "编制人": "复核员甲",
            "报告状态": "编写中",
            "备注说明": "复核缺测与低氧证据",
        }})
        return resp.json()["entry"]["id"]


class TestReportReviewWithValidEvidence:
    """有效低氧读数可独立支撑审核；异常证据必须来自真实读数。"""

    def test_low_do_record_with_complete_other_fields_is_signable(self, huanghai_records):
        # 新建一笔 pH 正常、DO 3.0 的低氧记录（无缺测）
        resp = client.post("/api/water_quality", json={"values": {
            "监测站点": "黄海监测站",
            "水温读数": "18.9", "盐度读数": "32.2", "溶解氧": "3.0",
            "pH值": "7.6", "浊度": "4.1", "监测时间": "2026-11-22",
            "备注说明": "低氧但pH有效",
        }})
        low_do_id = resp.json()["entry"]["id"]

        report_id = TestResampleWorkflow._create_draft_report()
        attach = client.post(f"/api/review/reports/{report_id}/evidence", json={
            "record_id": low_do_id, "station": "黄海监测站",
        }).json()
        assert attach["attachment"]["review_state"] == "已受理"
        evidence = attach["attachment"]["abnormal_evidence"]
        assert any(item["field"] == "溶解氧" and item["value"] == 3.0 for item in evidence)

        detail = client.get(f"/api/review/reports/{report_id}").json()["review"]
        assert detail["can_submit"] is True
        assert detail["review_decision"] == "可沿已受理证据继续"

        submitted = client.post(f"/api/review/reports/{report_id}/submit").json()
        assert submitted["ok"] is True
        assert submitted["report"]["status"] == "已提交"

    def test_attach_nonexistent_record_rejected(self):
        report_id = TestResampleWorkflow._create_draft_report()
        resp = client.post(f"/api/review/reports/{report_id}/evidence", json={
            "record_id": 999999,
        }).json()
        assert resp["ok"] is False

    def test_attach_rejects_adjacent_station(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        report_id = TestResampleWorkflow._create_draft_report()
        resp = client.post(f"/api/review/reports/{report_id}/evidence", json={
            "record_id": missing_ph_id, "station": "黄海营养盐监测站",
        }).json()
        assert resp["ok"] is False
        assert "站点归属核对失败" in resp["message"]

    def test_snapshot_immutable_after_later_resample(self, huanghai_records):
        missing_ph_id, _ = huanghai_records
        report_id = TestResampleWorkflow._create_draft_report()
        client.post(f"/api/review/reports/{report_id}/evidence", json={
            "record_id": missing_ph_id, "station": "黄海监测站",
        })
        detail_before = client.get(f"/api/review/reports/{report_id}").json()["review"]
        referenced_at = detail_before["attachments"][0]["referenced_at"]

        req = client.post("/api/review/resample-requests", json={
            "record_id": missing_ph_id, "indicator": "pH值", "station": "黄海监测站",
        }).json()["request"]
        client.post(f"/api/review/resample-requests/{req['id']}/accept")
        client.post(f"/api/review/resample-requests/{req['id']}/submit", json={
            "value": "7.1", "station": "黄海监测站",
        })
        client.post(f"/api/review/resample-requests/{req['id']}/confirm")

        detail_after = client.get(f"/api/review/reports/{report_id}").json()["review"]
        attachment = detail_after["attachments"][0]
        assert attachment["referenced_at"] == referenced_at
        assert attachment["readings_snapshot"]["pH值"] in (None, "")
