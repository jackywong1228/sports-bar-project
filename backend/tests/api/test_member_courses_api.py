"""会员课程预约关键 API 回归测试。"""
from datetime import date, time, timedelta
from unittest.mock import Mock

import pytest

from app.api.deps import get_current_member
from app.api.v1 import member_courses
from app.models import Coach, CoachBooking, CoachCourse, CoachCourseSession, CoinRecord, Member


@pytest.fixture
def course_data(db):
    coach = Coach(coach_no="C_TEST_001", name="测试教练", phone="13800000000")
    member = Member(
        nickname="测试会员",
        phone="13900000000",
        openid="openid-course-test",
        coin_balance=200,
        penalty_status="normal",
        status=True,
    )
    db.add_all([coach, member])
    db.flush()

    course = CoachCourse(
        coach_id=coach.id,
        category="group",
        title="核心训练团课",
        subtitle="小班训练",
        description="课程详情",
        duration_minutes=60,
        price=88,
        status="on",
    )
    db.add(course)
    db.flush()
    session = CoachCourseSession(
        course_id=course.id,
        coach_id=coach.id,
        session_date=date.today() + timedelta(days=1),
        start_time=time(10, 0),
        end_time=time(11, 0),
        capacity=2,
        booked_count=0,
        status="scheduled",
    )
    db.add(session)
    db.commit()
    return {"coach": coach, "member": member, "course": course, "session": session}


@pytest.fixture
def course_client(client_factory, course_data):
    return client_factory(
        member_courses.router,
        "/api/v1/member",
        get_current_member,
        course_data["member"],
    )


def test_coin_booking_list_detail_duplicate_and_cancel(course_client, course_data, db):
    """金币约课全链路：扣款占座、查询、防重复、取消退款释放名额。"""
    session = course_data["session"]
    response = course_client.post(
        "/api/v1/member/course-bookings",
        json={"session_id": session.id, "pay_type": "coin"},
    )
    assert response.status_code == 200
    created = response.json()["data"]
    assert created["status"] == "confirmed"
    assert created["price"] == 88
    booking_id = created["booking_id"]

    db.expire_all()
    assert float(course_data["member"].coin_balance) == 112
    assert course_data["session"].booked_count == 1
    expense = db.query(CoinRecord).filter(CoinRecord.source == "约课消费").one()
    assert float(expense.amount) == 88
    assert float(expense.balance) == 112

    listed = course_client.get("/api/v1/member/course-bookings")
    assert listed.status_code == 200
    list_data = listed.json()["data"]
    assert list_data["total"] == 1
    assert list_data["items"][0]["booking_no"] == created["booking_no"]
    assert list_data["items"][0]["course_title"] == "核心训练团课"

    detail = course_client.get(f"/api/v1/member/course-bookings/{booking_id}")
    assert detail.status_code == 200
    assert detail.json()["data"]["description"] == "课程详情"
    assert detail.json()["data"]["coach"]["name"] == "测试教练"

    duplicate = course_client.post(
        "/api/v1/member/course-bookings",
        json={"session_id": session.id, "pay_type": "coin"},
    )
    assert duplicate.status_code == 400
    assert "已预约" in duplicate.json()["detail"]

    cancelled = course_client.post(
        f"/api/v1/member/course-bookings/{booking_id}/cancel",
        json={"reason": "行程变更"},
    )
    assert cancelled.status_code == 200
    cancel_data = cancelled.json()["data"]
    assert cancel_data["status"] == "cancelled"
    assert cancel_data["refund"] == {
        "type": "coin",
        "amount": 88,
        "desc": "已退还 88 金币",
    }

    db.expire_all()
    booking = db.get(CoachBooking, booking_id)
    assert booking.status == "cancelled"
    assert booking.cancel_reason == "行程变更"
    assert float(course_data["member"].coin_balance) == 200
    assert course_data["session"].booked_count == 0
    refund = db.query(CoinRecord).filter(CoinRecord.source == "约课退款").one()
    assert float(refund.amount) == 88
    assert float(refund.balance) == 200


@pytest.mark.parametrize(
    ("balance", "booked_count", "expected_message"),
    [
        (10, 0, "金币余额不足"),
        (200, 2, "该课次已约满"),
    ],
    ids=["insufficient-coins", "full-session"],
)
def test_coin_booking_rejects_without_side_effects(
    course_client, course_data, db, balance, booked_count, expected_message
):
    """余额不足或课次已满时，不生成订单、不扣款、不占座。"""
    course_data["member"].coin_balance = balance
    course_data["session"].booked_count = booked_count
    db.commit()

    response = course_client.post(
        "/api/v1/member/course-bookings",
        json={"session_id": course_data["session"].id, "pay_type": "coin"},
    )

    assert response.status_code == 400
    assert expected_message in response.json()["detail"]
    db.expire_all()
    assert db.query(CoachBooking).count() == 0
    assert db.query(CoinRecord).count() == 0
    assert float(course_data["member"].coin_balance) == balance
    assert course_data["session"].booked_count == booked_count


def test_wechat_booking_pending_then_pay_status_confirms(
    course_client, course_data, db, monkeypatch
):
    """微信下单只占座不扣金币，查单成功后确认订单并记录交易号。"""
    create_pay = Mock(return_value={"package": "prepay_id=test", "signType": "RSA"})
    monkeypatch.setattr(member_courses.wechat_pay, "create_jsapi_order", create_pay)

    response = course_client.post(
        "/api/v1/member/course-bookings",
        json={"session_id": course_data["session"].id, "pay_type": "wechat"},
    )
    assert response.status_code == 200
    created = response.json()["data"]
    assert created["pay_params"]["package"] == "prepay_id=test"
    assert create_pay.call_args.kwargs["total_amount"] == 8800

    db.expire_all()
    booking = db.get(CoachBooking, created["booking_id"])
    assert booking.status == "pending"
    assert float(course_data["member"].coin_balance) == 200
    assert course_data["session"].booked_count == 1

    query_pay = Mock(return_value={"trade_state": "SUCCESS", "transaction_id": "WX-COURSE-001"})
    monkeypatch.setattr(member_courses.wechat_pay, "query_order", query_pay)
    paid = course_client.get(f"/api/v1/member/course-bookings/{booking.id}/pay-status")

    assert paid.status_code == 200
    assert paid.json()["data"]["status"] == "confirmed"
    query_pay.assert_called_once_with(booking.out_trade_no)
    db.expire_all()
    assert db.get(CoachBooking, booking.id).transaction_id == "WX-COURSE-001"


def test_member_cannot_cancel_another_members_booking(course_client, course_data, db):
    """取消接口必须拒绝越权操作，且不得退款或释放他人名额。"""
    other = Member(nickname="其他会员", coin_balance=100, penalty_status="normal", status=True)
    db.add(other)
    db.flush()
    booking = CoachBooking(
        booking_no="CB_OTHER_MEMBER",
        member_id=other.id,
        course_id=course_data["course"].id,
        session_id=course_data["session"].id,
        coach_id=course_data["coach"].id,
        price=88,
        pay_type="coin",
        status="confirmed",
    )
    course_data["session"].booked_count = 1
    db.add(booking)
    db.commit()

    response = course_client.post(
        f"/api/v1/member/course-bookings/{booking.id}/cancel",
        json={"reason": "越权取消"},
    )

    assert response.status_code == 403
    assert "无权操作" in response.json()["detail"]
    db.expire_all()
    assert db.get(CoachBooking, booking.id).status == "confirmed"
    assert course_data["session"].booked_count == 1
    assert db.query(CoinRecord).count() == 0
