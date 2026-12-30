"""开业自助领券、S级持券订场及活动统计测试。"""
from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (  # noqa: F401 - 导入全部模型以完成 relationship 配置
    Member, MemberLevel, Venue, VenueType, VenuePriceRule,
    CouponTemplate, MemberCoupon,
)
from app.api.v1.member_api import (
    claim_coupon, create_reservation, get_coupon_campaign,
)
from app.api.v1.coupons import get_template_claims, get_template_stats
from app.services.booking_service import BookingService


@pytest.fixture
def db():
    """使用 SQLite 内存库，不依赖 MySQL 测试库。"""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine, tables=[
        MemberLevel.__table__,
        Member.__table__,
        VenueType.__table__,
        Venue.__table__,
        VenuePriceRule.__table__,
        CouponTemplate.__table__,
        MemberCoupon.__table__,
    ])
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def campaign_data(db):
    level = MemberLevel(
        name="S级会员", level=0, level_code="S", can_book_venue=False,
        booking_range_days=0,
    )
    member = Member(
        openid="openid-campaign", nickname="新客", phone=None,
        level=level, subscription_status="inactive", coin_balance=1000,
    )
    venue_type = VenueType(name="运动场馆")
    db.add_all([level, member, venue_type])
    db.flush()
    venue = Venue(
        name="网球场", type_id=venue_type.id, price=100, status=1,
    )
    golf = Venue(
        name="高尔夫场", type_id=venue_type.id, price=300, status=1,
    )
    db.add_all([venue, golf])
    db.flush()
    template = CouponTemplate(
        name="1小时场地免单券", description="开业新客礼",
        type="hour_free", discount_value=1, min_amount=0,
        applicable_type="venue", applicable_ids=str(venue.id),
        valid_days=30, total_count=10, issued_count=0, per_limit=1,
        is_active=True, claim_enabled=True,
    )
    db.add(template)
    db.commit()
    return {
        "level": level,
        "member": member,
        "venue": venue,
        "golf": golf,
        "template": template,
    }


def test_claim_requires_phone_then_succeeds_and_is_idempotent(db, campaign_data):
    member = campaign_data["member"]
    template = campaign_data["template"]
    venue = campaign_data["venue"]

    rejected = claim_coupon(
        {"template_id": template.id}, current_member=member, db=db,
    )
    assert rejected.code == 400
    assert rejected.message == "请先绑定手机号后再领取"
    assert rejected.data["error_code"] == "PHONE_REQUIRED"
    assert db.query(MemberCoupon).count() == 0

    member.phone = "13800000000"
    db.commit()
    campaign = get_coupon_campaign(
        template.id, current_member=member, db=db,
    )
    assert campaign.data["phone_bound"] is True
    assert campaign.data["claimed"] is False
    assert campaign.data["claim_open"] is True
    assert campaign.data["applicable_venue_names"] == [venue.name]
    assert campaign.data["remaining"] == 10
    assert campaign.data["level_code"] == "S"

    claimed = claim_coupon(
        {"template_id": template.id}, current_member=member, db=db,
    )
    assert claimed.code == 200
    assert claimed.data["already_claimed"] is False
    coupon_id = claimed.data["coupon_id"]
    coupon = db.get(MemberCoupon, coupon_id)
    assert coupon.member_id == member.id
    assert coupon.type == "hour_free"
    assert coupon.end_time - coupon.start_time == timedelta(days=30)
    db.refresh(template)
    assert template.issued_count == 1

    repeated = claim_coupon(
        {"template_id": template.id}, current_member=member, db=db,
    )
    assert repeated.code == 200
    assert repeated.message == "您已领取过该券"
    assert repeated.data == {
        "coupon_id": coupon_id,
        "end_time": claimed.data["end_time"],
        "already_claimed": True,
    }
    assert db.query(MemberCoupon).count() == 1
    db.refresh(template)
    assert template.issued_count == 1

    campaign = get_coupon_campaign(
        template.id, current_member=member, db=db,
    )
    assert campaign.data["claimed"] is True
    assert campaign.data["my_coupon_id"] == coupon_id
    assert campaign.data["remaining"] == 9


def test_s_member_with_hour_free_coupon_can_book_within_5_days(db, campaign_data):
    member = campaign_data["member"]
    template = campaign_data["template"]
    venue = campaign_data["venue"]
    golf = campaign_data["golf"]
    service = BookingService(db)

    denied = service.check_booking_permission(member, venue.id, date.today())
    assert denied["can_book"] is False
    assert denied["need_membership"] is True

    member.phone = "13800000000"
    db.commit()
    claimed = claim_coupon(
        {"template_id": template.id}, current_member=member, db=db,
    )

    allowed = service.check_booking_permission(member, venue.id, date.today())
    assert allowed["can_book"] is True
    assert allowed["level_code"] == "S"
    assert allowed["coupon_required"] is True
    assert allowed["coupon_template_ids"] == [template.id]
    assert [item["id"] for item in allowed["available_coupons"]] == [
        claimed.data["coupon_id"]
    ]
    assert allowed["booking_range"] == {
        "min_date": date.today().isoformat(),
        "max_date": (date.today() + timedelta(days=5)).isoformat(),
    }

    in_5_days = service.check_booking_permission(
        member, venue.id, date.today() + timedelta(days=5),
    )
    assert in_5_days["can_book"] is True

    beyond = service.check_booking_permission(
        member, venue.id, date.today() + timedelta(days=6),
    )
    assert beyond["can_book"] is False
    assert "最多可提前5天" in beyond["reason"]

    other_venue = service.check_booking_permission(member, golf.id, date.today())
    assert other_venue["can_book"] is False
    assert other_venue["need_membership"] is True


def test_s_member_coupon_booking_must_select_campaign_coupon(db, campaign_data):
    member = campaign_data["member"]
    member.phone = "13800000000"
    db.commit()
    claim_coupon(
        {"template_id": campaign_data["template"].id},
        current_member=member, db=db,
    )

    with pytest.raises(HTTPException) as exc_info:
        create_reservation(
            {
                "venue_id": campaign_data["venue"].id,
                "reservation_date": date.today().isoformat(),
                "start_time": "14:00",
                "end_time": "15:00",
                "duration": 60,
            },
            current_member=member, db=db,
        )
    assert exc_info.value.status_code == 400
    assert "必须选择" in exc_info.value.detail


def test_reservation_rejects_coupon_outside_venue_whitelist(db, campaign_data):
    """即使 SS 有常规预约权限，也不能把白名单券用于高尔夫等其他场馆。"""
    template = campaign_data["template"]
    ss_level = MemberLevel(
        name="SS级会员", level=1, level_code="SS", can_book_venue=True,
        booking_range_days=0,
    )
    member = Member(
        openid="openid-ss", nickname="SS会员", phone="13900000000",
        level=ss_level, subscription_status="active",
        member_expire_time=datetime.now() + timedelta(days=30),
        coin_balance=1000,
    )
    db.add_all([ss_level, member])
    db.flush()
    now = datetime.now()
    coupon = MemberCoupon(
        template_id=template.id, member_id=member.id,
        name=template.name, type="hour_free", discount_value=1,
        min_amount=0, start_time=now - timedelta(minutes=1),
        end_time=now + timedelta(days=30), status="unused",
    )
    db.add(coupon)
    db.commit()

    with pytest.raises(HTTPException) as exc_info:
        create_reservation(
            {
                "venue_id": campaign_data["golf"].id,
                "reservation_date": date.today().isoformat(),
                "start_time": "14:00",
                "end_time": "15:00",
                "duration": 60,
                "coupon_id": coupon.id,
            },
            current_member=member, db=db,
        )
    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "该优惠券不适用于此场馆"


def test_campaign_stats_and_claims(db, campaign_data):
    member = campaign_data["member"]
    member.phone = "13800000000"
    db.commit()
    claimed = claim_coupon(
        {"template_id": campaign_data["template"].id},
        current_member=member, db=db,
    )
    template = campaign_data["template"]
    now = datetime.now()

    extra_coupons = [
        MemberCoupon(
            template_id=template.id, member_id=member.id,
            name=template.name, type="hour_free", status="used",
            start_time=now - timedelta(days=2), end_time=now + timedelta(days=1),
            use_time=now, order_type="reservation", order_id=123,
        ),
        MemberCoupon(
            template_id=template.id, member_id=member.id,
            name=template.name, type="hour_free", status="locked",
            start_time=now - timedelta(days=2), end_time=now + timedelta(days=1),
        ),
        MemberCoupon(
            template_id=template.id, member_id=member.id,
            name=template.name, type="hour_free", status="unused",
            start_time=now - timedelta(days=2), end_time=now - timedelta(days=1),
        ),
        MemberCoupon(
            template_id=template.id, member_id=member.id,
            name=template.name, type="hour_free", status="unused",
            start_time=now - timedelta(days=2), end_time=now + timedelta(days=1),
        ),
    ]
    db.add_all(extra_coupons)
    template.issued_count = 5
    db.commit()

    stats = get_template_stats(template.id, db=db, current_user=object()).data
    assert stats == {
        "template_id": template.id,
        "name": template.name,
        "total_count": 10,
        "issued_count": 5,
        "used_count": 1,
        "locked_count": 1,
        "unused_count": 2,
        "expired_count": 1,
        "usage_rate": 0.2,
        "claim_enabled": True,
    }

    claims = get_template_claims(
        template.id, page=1, page_size=10, db=db, current_user=object(),
    ).data
    assert claims["total"] == 5
    assert len(claims["items"]) == 5
    first_claim = claims["items"][0]
    assert set(first_claim) == {
        "coupon_id", "member_id", "member_nickname", "member_phone",
        "status", "expired", "claim_time", "start_time", "end_time",
        "use_time", "order_id",
    }
    assert first_claim["member_nickname"] == member.nickname
    assert first_claim["member_phone"] == member.phone
    expired_item = next(item for item in claims["items"] if item["expired"])
    assert expired_item["status"] == "unused"
    used_item = next(item for item in claims["items"] if item["status"] == "used")
    assert used_item["order_id"] == 123
    assert claimed.data["coupon_id"] in {
        item["coupon_id"] for item in claims["items"]
    }
