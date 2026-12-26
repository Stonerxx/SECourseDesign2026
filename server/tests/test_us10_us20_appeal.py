"""US-10 异常件在线申诉与进度跟踪 + US-20 异常件登记与处理台账。"""
from datetime import datetime

from tests.conftest import h, intake, shelve


def _shelved(client, staff, stu1, waybill):
    p = intake(client, staff, waybill, "13700003333")
    return shelve(client, staff, p["parcelId"])


def test_appeal_full_flow_with_notifications(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225110")
    r = client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "找不到包裹",
                                             "description": "货架上没有这件"}, headers=h(stu1))
    assert r.status_code == 201
    t = r.json()["data"]
    assert t["status"] == "PENDING" and t["ticketNo"].startswith("AP")
    # 员工受理 → 处理中
    r = client.post(f"/api/v1/appeals/{t['ticketId']}/accept", headers=h(staff))
    assert r.json()["data"]["status"] == "PROCESSING"
    assert r.json()["data"]["assigneeId"]
    # 写结论（含措施 → 生成异常台账记录）
    r = client.post(f"/api/v1/appeals/{t['ticketId']}/conclusion",
                    json={"conclusion": "包裹在 B 区找到，已重新上架", "measures": "调监控定位"}, headers=h(staff))
    assert r.json()["data"]["status"] == "TO_CONFIRM"
    # 关闭办结
    r = client.post(f"/api/v1/appeals/{t['ticketId']}/close", json={"conclusion": None}, headers=h(staff))
    assert r.json()["data"]["status"] == "CLOSED"
    # 学生收到进度通知（US-10 验收标准 2）
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    codes = {n["templateCode"] for n in notes}
    assert {"appeal_accepted", "appeal_concluded", "appeal_closed"} <= codes
    # 员工台账可查
    exc = client.get("/api/v1/exceptions", headers=h(staff)).json()["data"]["items"]
    assert exc and exc[0]["result"] == "包裹在 B 区找到，已重新上架"
    assert exc[0]["exceptionType"] == "LOST"


def test_duplicate_appeal_rejected_while_processing(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225111")
    client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "找不到包裹",
                                         "description": "x"}, headers=h(stu1))
    r = client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "找不到包裹",
                                             "description": "y"}, headers=h(stu1))
    assert r.status_code == 409
    assert r.json()["code"] == "APPEAL_EXISTS"


def test_student_cannot_accept_ticket(client, staff, stu1, stu2):
    d = _shelved(client, staff, stu1, "SF20261225112")
    t = client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "找不到包裹",
                                             "description": "x"}, headers=h(stu1)).json()["data"]
    r = client.post(f"/api/v1/appeals/{t['ticketId']}/accept", headers=h(stu2))
    assert r.status_code == 403


def test_reject_flow(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225113")
    t = client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "其他",
                                             "description": "误提交"}, headers=h(stu1)).json()["data"]
    r = client.post(f"/api/v1/appeals/{t['ticketId']}/reject", json={"reason": "非系统问题"}, headers=h(staff))
    assert r.json()["data"]["status"] == "REJECTED"


def test_damaged_appeal_creates_damaged_exception(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225114")
    t = client.post("/api/v1/appeals", json={"parcelId": d["parcelId"], "type": "包装破损",
                                             "description": "外箱压坏"}, headers=h(stu1)).json()["data"]
    client.post(f"/api/v1/appeals/{t['ticketId']}/accept", headers=h(staff))
    client.post(f"/api/v1/appeals/{t['ticketId']}/conclusion",
                json={"conclusion": "已登记破损", "measures": "拍照留存"}, headers=h(staff))
    exc = client.get("/api/v1/exceptions", headers=h(staff)).json()["data"]["items"]
    assert exc and exc[0]["exceptionType"] == "DAMAGED"


def test_exception_result_update_filter_and_export(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225115")
    r = client.post("/api/v1/exceptions", json={
        "parcelId": d["parcelId"], "exceptionType": "DAMAGED", "relatedCredential": "SF20261225115",
        "measures": "拍照并联系快递方",
    }, headers=h(staff))
    assert r.status_code == 201
    e = r.json()["data"]
    assert e["result"] is None
    r = client.patch(f"/api/v1/exceptions/{e['exceptionId']}",
                     json={"result": "已按破损赔付流程登记"}, headers=h(staff))
    assert r.status_code == 200 and r.json()["data"]["result"] == "已按破损赔付流程登记"
    # 空结果拒绝
    r = client.patch(f"/api/v1/exceptions/{e['exceptionId']}", json={"result": "  "}, headers=h(staff))
    assert r.status_code == 400 and r.json()["code"] == "RESULT_REQUIRED"
    today = datetime.utcnow().strftime("%Y-%m-%d")
    lst = client.get(f"/api/v1/exceptions?exceptionType=DAMAGED&parcelId={d['parcelId']}"
                     f"&from={today}&to={today}", headers=h(staff)).json()["data"]
    assert lst["total"] == 1 and lst["items"][0]["exceptionId"] == e["exceptionId"]
    lst_empty = client.get("/api/v1/exceptions?exceptionType=MISSED_SCAN", headers=h(staff)).json()["data"]
    assert lst_empty["total"] == 0
    exported = client.get(f"/api/v1/exceptions/export?exceptionType=DAMAGED&parcelId={d['parcelId']}",
                          headers=h(staff))
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    assert "已按破损赔付流程登记" in exported.text
    assert client.get("/api/v1/exceptions/export", headers=h(stu1)).status_code == 403
