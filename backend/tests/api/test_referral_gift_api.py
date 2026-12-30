"""年卡裂变赠券及非会员专用券回归测试。"""
from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.api.v1.coupons import (
    create_template,
    get_template,
    get_templates,
    update_template,
)
from app.api.v1.member_api import (
    _process_member_card_payment,
    claim_coupon_gift,
    create_reservation,
)
from app.api.v1.payment import _handle_member_card_notify
from app.models import (
    CouponGiftCode,
    CouponTemplate,
    Member,
    MemberCard,
    MemberCardOrder,
    MemberCoupon,
    MemberLevel,
    Reservation,
    Venue,
    VenueType,
)
from app.services.booking_service import BookingService
from app.services.referral_gift_service import (
    REFERRAL_TEMPLATE_NAME,
    issue_for_card_order,
)


@pytest.fixture
def referral_data(db):
    s_level = MemberLevel(
        name="S级会员", level=0, level_code="S", can_book_venue=False,
        booking_range_days=0,
    )
    ss_level = MemberLevel(
        name="SS级会员", level=1, level_code="SS", can_book_venue=True,
        booking_range_days=0,
    )
    owner = Member(
        openid="openid-referral-owner", nickname="年卡会员", phone="13800000001",
        level=s_level, subscription_status="inactive",
    )
    friend = Member(
        openid="openid-referral-friend", nickname="非会员好友", phone="13800000002",
        level=s_level, subscription_status="inactive",
    )
    paid_member = Member(
        openid="openid-referral-paid", nickname="付费会员", phone="13800000003",
        level=ss_level, subscription_status="active",
        member_expire_time=datetime.now() + timedelta(days=365), coin_balance=1000,
    )
    venue_type = VenueType(name="运动场馆")
    db.add_all([s_level, ss_level, owner, friend, paid_member, venue_type])
    db.flush()
    venue = Venue(name="网球场", type_id=venue_type.id, price=100, status=1)
    db.add(venue)
    db.flush()
    template = CouponTemplate(
        name=REFERRAL_TEMPLATE_NAME,
        description="年卡会员赠送给非会员好友",
        type="hour_free",
        discount_value=1,
        min_amount=0,
        applicable_type="venue",
        applicable_ids=str(venue.id),
        valid_days=30,
        total_count=0,
        issued_count=0,
        per_limit=1,
        is_active=True,
        claim_enabled=False,
        non_member_only=True,
    )
    db.add(template)
    db.commit()
    return {
        "s_level": s_level,
        "ss_level": ss_level,
        "owner": owner,
        "friend": friend,
        "paid_member": paid_member,
        "venue": venue,
        "template": template,
    }


def add_gift_code(db, template, owner, code):
    gift_code = CouponGiftCode(
        code=code,
        template_id=template.id,
        status="unused",
        assigned_member_id=owner.id,
        assigned_at=datetime.now(),
        created_by="system",
        remark=f"测试:{code}",
    )
    db.add(gift_code)
    db.commit()
    return gift_code


def add_member_coupon(db, template, member):
    now = datetime.now()
    coupon = MemberCoupon(
        template_id=template.id,
        member_id=member.id,
        name=template.name,
        type=template.type,
        discount_value=template.discount_value,
        min_amount=0,
        start_time=now - timedelta(minutes=1),
        end_time=now + timedelta(days=30),
        status="unused",
    )
    db.add(coupon)
    db.commit()
    return coupon


def add_card_order(db, data, duration_days, order_no):
    card = MemberCard(
        name="测试会员卡",
        level_id=data["ss_level"].id,
        original_price=888,
        price=888,
        duration_days=duration_days,
        is_active=True,
    )
    db.add(card)
    db.flush()
    order = MemberCardOrder(
        order_no=order_no,
        member_id=data["owner"].id,
        card_id=card.id,
        original_price=888,
        pay_amount=888,
        level_id=data["ss_level"].id,
        duration_days=duration_days,
        pay_type="wechat",
        status="pending",
    )
    db.add(order)
    db.commit()
    return order


def test_non_member_can_claim_non_member_only_gift(db, referral_data):
    gift_code = add_gift_code(
        db, referral_data["template"], referral_data["owner"], "ABCDEFGHJKM2"
    )

    result = claim_coupon_gift(
        {"code": gift_code.code}, current_member=referral_data["friend"], db=db
    )

    assert result.code == 200
    coupon = db.get(MemberCoupon, result.data["coupon_id"])
    assert coupon.member_id == referral_data["friend"].id
    assert coupon.template_id == referral_data["template"].id
    assert gift_code.status == "used"


def test_paid_member_cannot_claim_non_member_only_gift(db, referral_data):
    gift_code = add_gift_code(
        db, referral_data["template"], referral_data["owner"], "ABCDEFGHJKM3"
    )

    result = claim_coupon_gift(
        {"code": gift_code.code}, current_member=referral_data["paid_member"], db=db
    )

    assert result.code == 400
    assert result.message == "该券仅限非会员好友领取"
    assert db.query(MemberCoupon).count() == 0
    assert gift_code.status == "unused"


def test_non_member_cannot_claim_same_template_twice(db, referral_data):
    first = add_gift_code(
        db, referral_data["template"], referral_data["owner"], "ABCDEFGHJKM4"
    )
    second = add_gift_code(
        db, referral_data["template"], referral_data["owner"], "ABCDEFGHJKM5"
    )
    friend = referral_data["friend"]
    assert claim_coupon_gift(
        {"code": first.code}, current_member=friend, db=db
    ).code == 200

    same_code_repeated = claim_coupon_gift(
        {"code": first.code}, current_member=friend, db=db
    )
    assert same_code_repeated.code == 400
    assert same_code_repeated.message == "你已领取过该券，不可重复领取"

    other_code_repeated = claim_coupon_gift(
        {"code": second.code}, current_member=friend, db=db
    )
    assert other_code_repeated.code == 400
    assert other_code_repeated.message == "你已领取过该券，不可重复领取"
    assert db.query(MemberCoupon).count() == 1
    assert second.status == "unused"


def test_paid_member_cannot_see_or_use_non_member_only_coupon(db, referral_data):
    member = referral_data["paid_member"]
    template = referral_data["template"]
    venue = referral_data["venue"]
    coupon = add_member_coupon(db, template, member)

    permission = BookingService(db).check_booking_permission(member, venue.id, date.today())
    assert permission["can_book"] is True
    assert permission["available_coupons"] == []

    with pytest.raises(HTTPException) as exc_info:
        create_reservation(
            {
                "venue_id": venue.id,
                "reservation_date": date.today().isoformat(),
                "start_time": "10:00",
                "end_time": "11:00",
                "duration": 60,
                "coupon_id": coupon.id,
            },
            current_member=member,
            db=db,
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "该券仅限非会员好友使用"
    assert db.query(Reservation).count() == 0


def test_s_member_with_non_member_only_coupon_can_book(db, referral_data):
    member = referral_data["friend"]
    template = referral_data["template"]
    venue = referral_data["venue"]
    coupon = add_member_coupon(db, template, member)

    permission = BookingService(db).check_booking_permission(member, venue.id, date.today())

    assert permission["can_book"] is True
    assert permission["coupon_required"] is True
    assert permission["coupon_template_ids"] == [template.id]
    assert [item["id"] for item in permission["available_coupons"]] == [coupon.id]


def test_polling_paid_year_card_issues_two_codes_idempotently(db, referral_data):
    order = add_card_order(db, referral_data, 365, "MC-POLL-YEAR-001")

    _process_member_card_payment(order, "transaction-poll", db)

    assert order.status == "paid"
    gift_codes = db.query(CouponGiftCode).filter(
        CouponGiftCode.remark == f"年卡裂变:{order.order_no}"
    ).all()
    assert len(gift_codes) == 2
    assert len({item.code for item in gift_codes}) == 2
    assert all(item.template_id == referral_data["template"].id for item in gift_codes)
    assert all(item.assigned_member_id == order.member_id for item in gift_codes)
    assert all(item.assigned_at is not None for item in gift_codes)
    assert all(item.created_by == "system" for item in gift_codes)
    assert all(item.status == "unused" for item in gift_codes)

    _process_member_card_payment(order, "transaction-poll", db)
    assert issue_for_card_order(db, order) == 0
    assert db.query(CouponGiftCode).count() == 2


def test_wechat_notify_paid_year_card_issues_two_codes(db, referral_data):
    order = add_card_order(db, referral_data, 365, "MC-NOTIFY-YEAR-001")

    result = _handle_member_card_notify(
        order.order_no, "transaction-notify", "SUCCESS", db
    )

    assert result == {"code": "SUCCESS", "message": "成功"}
    assert order.status == "paid"
    assert db.query(CouponGiftCode).filter(
        CouponGiftCode.remark == f"年卡裂变:{order.order_no}"
    ).count() == 2


def test_non_year_card_does_not_issue_gift_codes(db, referral_data):
    order = add_card_order(db, referral_data, 30, "MC-MONTH-001")

    assert issue_for_card_order(db, order) == 0
    assert db.query(CouponGiftCode).count() == 0


def test_admin_template_non_member_only_create_update_and_serialization(db):
    created = create_template(
        {
            "name": "非会员专用券",
            "type": "hour_free",
            "applicable_type": "venue",
            "non_member_only": True,
        },
        db=db,
        current_user=object(),
    )
    template_id = created.data["id"]

    detail = get_template(template_id, db=db, current_user=object()).data
    assert detail["non_member_only"] is True

    update_template(
        template_id, {"non_member_only": False}, db=db, current_user=object()
    )
    detail = get_template(template_id, db=db, current_user=object()).data
    assert detail["non_member_only"] is False
    listed = get_templates(page=1, page_size=10, db=db, current_user=object()).data["list"]
    assert listed[0]["non_member_only"] is False
