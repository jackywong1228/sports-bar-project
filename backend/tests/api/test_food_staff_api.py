"""员工餐饮收银关键 API 回归测试。"""
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from app.api.deps import get_current_user
from app.api.v1 import food_staff
from app.models import (
    FinanceStat,
    FoodItem,
    FoodOrder,
    FoodOrderItem,
    FoodSpecGroup,
    FoodSpecOption,
    SysUser,
)


@pytest.fixture
def food_data(db):
    staff = SysUser(username="cashier_test", password="not-used", name="测试收银员")
    item = FoodItem(
        category_id=1,
        name="拿铁",
        price=20,
        stock=10,
        sales=0,
        is_active=True,
        coupon_enabled=True,
        has_specs=True,
    )
    db.add_all([staff, item])
    db.flush()
    group = FoodSpecGroup(
        item_id=item.id,
        name="杯型",
        select_type="single",
        required=True,
    )
    db.add(group)
    db.flush()
    option = FoodSpecOption(
        group_id=group.id,
        name="大杯",
        price_delta=5,
        is_active=True,
    )
    db.add(option)
    db.commit()
    return {"staff": staff, "item": item, "group": group, "option": option}


@pytest.fixture
def food_client(client_factory, food_data):
    return client_factory(
        food_staff.router,
        "/api/v1/staff/food",
        get_current_user,
        food_data["staff"],
    )


@pytest.fixture(autouse=True)
def print_mock(monkeypatch):
    """所有收银用例都隔离云打印，验证触发次数但不访问外部设备。"""
    mock = Mock()
    monkeypatch.setattr(food_staff.printer_service, "trigger_print", mock)
    return mock


def order_payload(food_data, pay_type="cash", quantity=1):
    return {
        "items": [{
            "item_id": food_data["item"].id,
            "specs": {str(food_data["group"].id): [food_data["option"].id]},
            "quantity": quantity,
        }],
        "pay_type": pay_type,
        "order_type": "dine_in",
        "table_no": "A01",
        "customer_name": "测试顾客",
    }


def test_cash_order_detail_lifecycle_and_shift_report(food_client, food_data, db, print_mock):
    """现金收银：服务端计价、扣库存增销量、订单流转及交班对账。"""
    response = food_client.post(
        "/api/v1/staff/food/walk-in-orders",
        json=order_payload(food_data, quantity=2),
    )
    assert response.status_code == 200
    created = response.json()["data"]
    assert created["status"] == "paid"
    assert created["pay_amount"] == 50
    assert created["pay_type"] == "cash"
    order_id = created["order_id"]
    print_mock.assert_called_once_with(order_id)

    db.expire_all()
    assert food_data["item"].stock == 8
    assert food_data["item"].sales == 2
    order = db.get(FoodOrder, order_id)
    assert order.pay_time is not None
    assert order.staff_id == food_data["staff"].id
    assert db.query(FoodOrderItem).filter(FoodOrderItem.order_id == order_id).count() == 1
    stat = db.query(FinanceStat).one()
    assert float(stat.food_consume) == 50

    detail = food_client.get(f"/api/v1/staff/food/orders/{order_id}")
    assert detail.status_code == 200
    detail_data = detail.json()["data"]
    assert detail_data["table_no"] == "A01"
    assert detail_data["items"][0]["specs_text"] == "大杯"
    assert detail_data["items"][0]["price"] == 25
    assert detail_data["items"][0]["subtotal"] == 50

    for action, expected_status in [
        ("accept", "preparing"),
        ("ready", "ready"),
        ("complete", "completed"),
    ]:
        transitioned = food_client.post(f"/api/v1/staff/food/orders/{order_id}/{action}")
        assert transitioned.status_code == 200
        assert transitioned.json()["data"]["status"] == expected_status

    db.expire_all()
    assert db.get(FoodOrder, order_id).complete_time is not None

    start = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    end = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    report = food_client.get(
        "/api/v1/staff/food/shift-report",
        params={"start_time": start, "end_time": end},
    )
    assert report.status_code == 200
    report_data = report.json()["data"]
    assert report_data["total_orders"] == 1
    assert report_data["total_amount"] == 50
    assert report_data["by_pay_type"] == [{
        "pay_type": "cash",
        "pay_type_text": "现金",
        "count": 1,
        "amount": 50,
    }]


def test_cashier_rejects_missing_specs_and_insufficient_stock_without_side_effects(
    food_client, food_data, db, print_mock
):
    """规格缺失和库存不足都不能生成订单或改变库存。"""
    missing_specs = order_payload(food_data)
    missing_specs["items"][0]["specs"] = {}
    response = food_client.post("/api/v1/staff/food/walk-in-orders", json=missing_specs)
    assert response.status_code == 400
    assert "请选择杯型" in response.json()["detail"]

    too_many = food_client.post(
        "/api/v1/staff/food/walk-in-orders",
        json=order_payload(food_data, quantity=11),
    )
    assert too_many.status_code == 400
    assert "库存不足" in too_many.json()["detail"]

    db.expire_all()
    assert db.query(FoodOrder).count() == 0
    assert db.query(FoodOrderItem).count() == 0
    assert food_data["item"].stock == 10
    assert food_data["item"].sales == 0
    print_mock.assert_not_called()


def test_wechat_code_paying_then_query_confirms_once(
    food_client, food_data, db, monkeypatch, print_mock
):
    """付款码等待输入密码后，查单补偿落账；重复轮询不重复记账或打印。"""
    micropay = Mock(return_value={
        "return_code": "SUCCESS",
        "result_code": "FAIL",
        "err_code": "USERPAYING",
    })
    monkeypatch.setattr(food_staff.wechat_pay_v2, "micropay", micropay)
    payload = order_payload(food_data, pay_type="wechat_code")
    payload["auth_code"] = "123456789012345678"

    response = food_client.post("/api/v1/staff/food/walk-in-orders", json=payload)
    assert response.status_code == 200
    created = response.json()["data"]
    assert created["status"] == "paying"
    assert micropay.call_args.kwargs["total_fee"] == 2500
    order_id = created["order_id"]

    db.expire_all()
    assert db.get(FoodOrder, order_id).status == "unpaid"
    assert food_data["item"].stock == 9
    assert food_data["item"].sales == 0
    print_mock.assert_not_called()

    query_pay = Mock(return_value={
        "return_code": "SUCCESS",
        "result_code": "SUCCESS",
        "trade_state": "SUCCESS",
        "transaction_id": "WX-FOOD-001",
    })
    monkeypatch.setattr(food_staff.wechat_pay_v2, "query_order_v2", query_pay)
    paid = food_client.get(f"/api/v1/staff/food/orders/{order_id}/pay-status")
    assert paid.status_code == 200
    assert paid.json()["data"]["status"] == "paid"

    db.expire_all()
    order = db.get(FoodOrder, order_id)
    assert order.transaction_id == "WX-FOOD-001"
    assert food_data["item"].stock == 9
    assert food_data["item"].sales == 1
    print_mock.assert_called_once_with(order_id)

    repeated = food_client.get(f"/api/v1/staff/food/orders/{order_id}/pay-status")
    assert repeated.json()["data"]["status"] == "paid"
    query_pay.assert_called_once_with(order.out_trade_no)
    print_mock.assert_called_once()
    assert db.query(FinanceStat).count() == 1


def test_wechat_code_definite_failure_cancels_and_restores_stock(
    food_client, food_data, db, monkeypatch, print_mock
):
    """明确的付款码失败必须关单并回补库存，不得触发打印或销量。"""
    micropay = Mock(return_value={
        "return_code": "SUCCESS",
        "result_code": "FAIL",
        "err_code": "NOTENOUGH",
    })
    monkeypatch.setattr(food_staff.wechat_pay_v2, "micropay", micropay)
    payload = order_payload(food_data, pay_type="wechat_code")
    payload["auth_code"] = "123456789012345678"

    response = food_client.post("/api/v1/staff/food/walk-in-orders", json=payload)

    assert response.status_code == 400
    assert "余额不足" in response.json()["detail"]
    db.expire_all()
    order = db.query(FoodOrder).one()
    assert order.status == "cancelled"
    assert order.handled_by == "system_pay_fail"
    assert food_data["item"].stock == 10
    assert food_data["item"].sales == 0
    assert db.query(FinanceStat).count() == 0
    print_mock.assert_not_called()


def test_cash_refund_restores_stock_and_prevents_duplicate_refund(
    food_client, food_data, db, print_mock
):
    """现金退款回补库存和销量，记录退款信息，并禁止重复退款。"""
    created = food_client.post(
        "/api/v1/staff/food/walk-in-orders",
        json=order_payload(food_data, quantity=2),
    ).json()["data"]
    order_id = created["order_id"]

    refunded = food_client.post(
        f"/api/v1/staff/food/orders/{order_id}/refund",
        json={"reason": "顾客取消"},
    )
    assert refunded.status_code == 200
    assert refunded.json()["data"]["refund_amount"] == 50
    assert refunded.json()["data"]["pay_type"] == "cash"

    db.expire_all()
    order = db.get(FoodOrder, order_id)
    assert order.status == "cancelled"
    assert float(order.refund_amount) == 50
    assert order.refund_reason == "顾客取消"
    assert order.refund_by == f"staff_{food_data['staff'].id}"
    assert food_data["item"].stock == 10
    assert food_data["item"].sales == 0
    stat = db.query(FinanceStat).one()
    assert float(stat.refund_amount) == 50
    assert stat.refund_count == 1

    repeated = food_client.post(
        f"/api/v1/staff/food/orders/{order_id}/refund",
        json={"reason": "重复退款"},
    )
    assert repeated.status_code == 400
    assert "请勿重复操作" in repeated.json()["detail"]
    db.expire_all()
    assert food_data["item"].stock == 10
    assert food_data["item"].sales == 0
    print_mock.assert_called_once_with(order_id)
