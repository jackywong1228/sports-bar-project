"""一次性礼品券兑换码关键 API 回归测试。"""
import base64
import re
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.orm import Query

from app.api.deps import get_current_member, get_current_user
from app.api.v1 import coupons, member_api
from app.models import (
    CouponGiftCode,
    CouponTemplate,
    Member,
    MemberCoupon,
    SysUser,
    Venue,
    VenueType,
)


@pytest.fixture
def gift_data(db):
    admin = SysUser(username="admin", password="not-used", name="礼品券管理员")
    other_admin = SysUser(username="operator", password="not-used", name="普通管理员")
    member = Member(
        openid="openid-gift-member", nickname="礼券会员", phone="13800000000"
    )
    other_member = Member(
        openid="openid-gift-other", nickname="另一位会员", phone="13900000000"
    )
    phone_less_member = Member(
        openid="openid-gift-phone-less", nickname="未绑手机会员", phone=None
    )
    venue_type = VenueType(name="运动场馆")
    db.add_all([admin, other_admin, member, other_member, phone_less_member, venue_type])
    db.flush()
    venue = Venue(name="网球场", type_id=venue_type.id, price=100, status=1)
    db.add(venue)
    db.flush()
    template = CouponTemplate(
        name="1小时场地礼品券",
        description="好友赠礼",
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
    )
    db.add(template)
    db.commit()
    return {
        "admin": admin,
        "other_admin": other_admin,
        "member": member,
        "other_member": other_member,
        "phone_less_member": phone_less_member,
        "venue": venue,
        "template": template,
    }


@pytest.fixture
def admin_client(client_factory, gift_data):
    return client_factory(
        coupons.router, "/api/v1/coupons", get_current_user, gift_data["admin"]
    )


def make_member_client(client_factory, member):
    return client_factory(
        member_api.router, "/api/v1/member", get_current_member, member
    )


def generate_one(admin_client, template_id):
    response = admin_client.post(
        "/api/v1/coupons/gift-codes/generate",
        json={"template_id": template_id, "count": 1},
    )
    assert response.status_code == 200
    assert response.json()["code"] == 200
    return response.json()["data"]["generated"][0]


def test_generate_rejects_admin_outside_whitelist(client_factory, gift_data, db):
    client = client_factory(
        coupons.router,
        "/api/v1/coupons",
        get_current_user,
        gift_data["other_admin"],
    )
    response = client.post(
        "/api/v1/coupons/gift-codes/generate",
        json={"template_id": gift_data["template"].id, "count": 1},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "无礼品券管理权限"
    assert db.query(CouponGiftCode).count() == 0


def test_generate_and_list_gift_codes(admin_client, gift_data, db):
    response = admin_client.post(
        "/api/v1/coupons/gift-codes/generate",
        json={
            "template_id": gift_data["template"].id,
            "count": 5,
            "remark": "开业赠礼批次",
        },
    )
    assert response.status_code == 200
    generated = response.json()["data"]["generated"]
    assert len(generated) == 5
    codes = [item["code"] for item in generated]
    assert len(set(codes)) == 5
    assert all(re.fullmatch(r"[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{12}", code) for code in codes)

    listed = admin_client.get(
        "/api/v1/coupons/gift-codes/list",
        params={"template_id": gift_data["template"].id, "status": "unused", "page_size": 2},
    )
    assert listed.status_code == 200
    list_data = listed.json()["data"]
    assert list_data["total"] == 5
    assert len(list_data["items"]) == 2
    first = list_data["items"][0]
    assert first["template_name"] == gift_data["template"].name
    assert first["status"] == "unused"
    assert first["created_by"] == "admin"
    assert first["remark"] == "开业赠礼批次"
    assert first["member_nickname"] is None
    assert first["coupon_id"] is None
    assert db.query(CouponGiftCode).count() == 5


def test_generate_validates_count_and_active_template(admin_client, gift_data, db):
    too_many = admin_client.post(
        "/api/v1/coupons/gift-codes/generate",
        json={"template_id": gift_data["template"].id, "count": 101},
    )
    assert too_many.status_code == 422

    gift_data["template"].is_active = False
    db.commit()
    inactive = admin_client.post(
        "/api/v1/coupons/gift-codes/generate",
        json={"template_id": gift_data["template"].id, "count": 1},
    )
    assert inactive.json()["code"] == 400
    assert inactive.json()["message"] == "该优惠券模板已停用"


def test_gift_qrcode_uses_code_scene_and_returns_base64(
    admin_client, gift_data, monkeypatch
):
    generated = generate_one(admin_client, gift_data["template"].id)
    wxacode_mock = AsyncMock(return_value=b"fake-png")
    monkeypatch.setattr(
        coupons.user_wechat_service, "get_unlimited_wxacode", wxacode_mock
    )

    response = admin_client.get(
        f"/api/v1/coupons/gift-codes/{generated['id']}/qrcode",
        params={"env_version": "trial"},
    )
    assert response.status_code == 200
    data_uri = response.json()["data"]["base64"]
    prefix = "data:image/png;base64,"
    assert data_uri.startswith(prefix)
    assert base64.b64decode(data_uri[len(prefix):]) == b"fake-png"
    wxacode_mock.assert_awaited_once_with(
        scene=f"g={generated['code']}",
        page="pages/index/index",
        width=430,
        env_version="trial",
    )


def test_gift_detail_and_claim_require_bound_phone(
    admin_client, client_factory, gift_data, db
):
    generated = generate_one(admin_client, gift_data["template"].id)
    client = make_member_client(client_factory, gift_data["phone_less_member"])

    detail = client.get(f"/api/v1/member/coupons/gift/{generated['code']}")
    assert detail.status_code == 200
    detail_data = detail.json()["data"]
    assert detail_data["status"] == "available"
    assert detail_data["used_by_me"] is False
    assert detail_data["phone_bound"] is False
    assert detail_data["applicable_venue_names"] == [gift_data["venue"].name]
    assert detail_data["valid_days"] == 30

    claimed = client.post(
        "/api/v1/member/coupons/gift/claim", json={"code": generated["code"]}
    )
    assert claimed.json()["code"] == 400
    assert claimed.json()["message"] == "请先绑定手机号后再领取"
    assert claimed.json()["data"] == {"error_code": "PHONE_REQUIRED"}
    assert db.query(MemberCoupon).count() == 0
    assert db.get(CouponGiftCode, generated["id"]).status == "unused"

    missing = client.get("/api/v1/member/coupons/gift/NOT-A-REAL-CODE")
    assert missing.json()["code"] == 404


def test_claim_success_is_idempotent_and_rejects_other_member(
    admin_client, client_factory, gift_data, db, monkeypatch
):
    generated = generate_one(admin_client, gift_data["template"].id)
    client = make_member_client(client_factory, gift_data["member"])

    # SQLite 不提供 InnoDB 行锁；此处验证兑换路径实际请求了礼品码行锁。
    lock_entities = []
    original_with_for_update = Query.with_for_update

    def record_with_for_update(query, *args, **kwargs):
        lock_entities.extend(
            description["entity"] for description in query.column_descriptions
        )
        return original_with_for_update(query, *args, **kwargs)

    monkeypatch.setattr(Query, "with_for_update", record_with_for_update)
    claimed = client.post(
        "/api/v1/member/coupons/gift/claim", json={"code": generated["code"]}
    )
    assert claimed.status_code == 200
    assert claimed.json()["code"] == 200
    claim_data = claimed.json()["data"]
    assert claim_data["already_claimed"] is False
    assert CouponGiftCode in lock_entities

    coupon = db.get(MemberCoupon, claim_data["coupon_id"])
    assert coupon.member_id == gift_data["member"].id
    assert coupon.template_id == gift_data["template"].id
    assert coupon.end_time - coupon.start_time == timedelta(days=30)
    db.expire_all()
    gift_code = db.get(CouponGiftCode, generated["id"])
    assert gift_code.status == "used"
    assert gift_code.member_id == gift_data["member"].id
    assert gift_code.coupon_id == coupon.id
    assert gift_code.used_at is not None
    assert gift_data["template"].issued_count == 1

    repeated = client.post(
        "/api/v1/member/coupons/gift/claim", json={"code": generated["code"]}
    )
    assert repeated.json()["code"] == 200
    assert repeated.json()["data"] == {
        "coupon_id": claim_data["coupon_id"],
        "end_time": claim_data["end_time"],
        "already_claimed": True,
    }
    assert db.query(MemberCoupon).count() == 1

    detail = client.get(f"/api/v1/member/coupons/gift/{generated['code']}")
    assert detail.json()["data"]["status"] == "used"
    assert detail.json()["data"]["used_by_me"] is True

    other_client = make_member_client(client_factory, gift_data["other_member"])
    other_detail = other_client.get(f"/api/v1/member/coupons/gift/{generated['code']}")
    assert other_detail.json()["data"]["used_by_me"] is False
    rejected = other_client.post(
        "/api/v1/member/coupons/gift/claim", json={"code": generated["code"]}
    )
    assert rejected.json()["code"] == 400
    assert rejected.json()["message"] == "该礼品券已被领取"
    assert db.query(MemberCoupon).count() == 1

    listed = admin_client.get(
        "/api/v1/coupons/gift-codes/list", params={"status": "used"}
    ).json()["data"]
    assert listed["total"] == 1
    assert listed["items"][0]["member_nickname"] == gift_data["member"].nickname
    assert listed["items"][0]["member_phone"] == gift_data["member"].phone
    assert listed["items"][0]["coupon_id"] == coupon.id
    assert listed["items"][0]["used_at"] is not None


def test_disabled_gift_code_cannot_be_claimed(
    admin_client, client_factory, gift_data, db
):
    generated = generate_one(admin_client, gift_data["template"].id)
    disabled = admin_client.post(
        f"/api/v1/coupons/gift-codes/{generated['id']}/disable"
    )
    assert disabled.json()["code"] == 200
    assert disabled.json()["data"]["status"] == "disabled"

    repeated_disable = admin_client.post(
        f"/api/v1/coupons/gift-codes/{generated['id']}/disable"
    )
    assert repeated_disable.json()["code"] == 400

    client = make_member_client(client_factory, gift_data["member"])
    detail = client.get(f"/api/v1/member/coupons/gift/{generated['code']}")
    assert detail.json()["data"]["status"] == "disabled"
    claimed = client.post(
        "/api/v1/member/coupons/gift/claim", json={"code": generated["code"]}
    )
    assert claimed.json()["code"] == 400
    assert claimed.json()["message"] == "该礼品券已作废"
    assert db.query(MemberCoupon).count() == 0
