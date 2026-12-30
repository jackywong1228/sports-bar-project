from fastapi import APIRouter, Depends, Query, BackgroundTasks, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import Literal, Optional, List
from datetime import datetime, timedelta
from pydantic import BaseModel, Field
import asyncio
import base64
import secrets

from app.core.config import settings
from app.core.database import get_db
from app.api.deps import get_current_user
from app.models.coupon import CouponGiftCode, CouponTemplate, MemberCoupon
from app.models.member import Member, MemberLevel
from app.schemas.response import ResponseModel, PageResponseModel
from app.core.wechat import user_wechat_service, subscribe_message_helper, WeChatAPIError

router = APIRouter()


# ================== 优惠券通知辅助函数 ==================

async def send_coupon_notification(
    openid: str,
    coupon_name: str,
    coupon_value: str,
    expire_date: str
):
    """后台任务：发送优惠券到账通知"""
    try:
        await subscribe_message_helper.send_coupon_received(
            service=user_wechat_service,
            openid=openid,
            coupon_name=coupon_name,
            coupon_value=coupon_value,
            expire_date=expire_date,
            remark="请在有效期内使用",
            page="pages/coupons/coupons"
        )
    except WeChatAPIError as e:
        # 发送失败不影响主流程，只记录日志
        print(f"发送优惠券通知失败: {e.errmsg}")
    except Exception as e:
        print(f"发送优惠券通知异常: {str(e)}")


def run_send_notifications(notifications: List[dict]):
    """在后台线程中运行异步通知任务"""
    async def _send_all():
        tasks = [
            send_coupon_notification(
                n["openid"],
                n["coupon_name"],
                n["coupon_value"],
                n["expire_date"]
            )
            for n in notifications
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    # 创建新的事件循环运行异步任务
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_send_all())
    finally:
        loop.close()


# ================== 优惠券模板 ==================

@router.get("/templates", response_model=PageResponseModel)
def get_templates(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: Optional[str] = None,
    type: Optional[str] = None,
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """获取优惠券模板列表"""
    query = db.query(CouponTemplate).filter(CouponTemplate.is_deleted == False)

    if keyword:
        query = query.filter(CouponTemplate.name.like(f"%{keyword}%"))
    if type:
        query = query.filter(CouponTemplate.type == type)
    if is_active is not None:
        query = query.filter(CouponTemplate.is_active == is_active)

    total = query.count()
    items = query.order_by(CouponTemplate.created_at.desc())\
        .offset((page - 1) * page_size).limit(page_size).all()

    result_list = []
    for item in items:
        # 获取体验券关联的会员等级名称
        experience_level_name = None
        if item.type == "experience" and item.experience_level_id:
            level = db.query(MemberLevel).filter(MemberLevel.id == item.experience_level_id).first()
            if level:
                experience_level_name = level.name

        result_list.append({
            "id": item.id,
            "name": item.name,
            "type": item.type,
            "discount_value": float(item.discount_value) if item.discount_value else None,
            "min_amount": float(item.min_amount) if item.min_amount else 0,
            "max_discount": float(item.max_discount) if item.max_discount else None,
            "applicable_type": item.applicable_type,
            "valid_days": item.valid_days,
            "start_time": item.start_time.strftime("%Y-%m-%d %H:%M") if item.start_time else None,
            "end_time": item.end_time.strftime("%Y-%m-%d %H:%M") if item.end_time else None,
            "total_count": item.total_count,
            "issued_count": item.issued_count,
            "per_limit": item.per_limit,
            "is_active": item.is_active,
            "claim_enabled": item.claim_enabled,
            "non_member_only": item.non_member_only,
            "experience_days": item.experience_days,
            "experience_level_id": item.experience_level_id,
            "experience_level_name": experience_level_name,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None
        })

    return PageResponseModel(
        data={
            "list": result_list,
            "total": total,
            "page": page,
            "page_size": page_size
        }
    )


@router.get("/templates/{template_id}", response_model=ResponseModel)
def get_template(
    template_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """获取优惠券模板详情"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()

    if not template:
        return ResponseModel(code=404, message="模板不存在")

    # 获取体验券关联的会员等级名称
    experience_level_name = None
    if template.type == "experience" and template.experience_level_id:
        level = db.query(MemberLevel).filter(MemberLevel.id == template.experience_level_id).first()
        if level:
            experience_level_name = level.name

    return ResponseModel(data={
        "id": template.id,
        "name": template.name,
        "type": template.type,
        "discount_value": float(template.discount_value) if template.discount_value else None,
        "min_amount": float(template.min_amount) if template.min_amount else 0,
        "max_discount": float(template.max_discount) if template.max_discount else None,
        "applicable_type": template.applicable_type,
        "applicable_ids": template.applicable_ids,
        "valid_days": template.valid_days,
        "start_time": template.start_time.strftime("%Y-%m-%d %H:%M") if template.start_time else None,
        "end_time": template.end_time.strftime("%Y-%m-%d %H:%M") if template.end_time else None,
        "total_count": template.total_count,
        "issued_count": template.issued_count,
        "per_limit": template.per_limit,
        "is_active": template.is_active,
        "claim_enabled": template.claim_enabled,
        "non_member_only": template.non_member_only,
        "description": template.description,
        "experience_days": template.experience_days,
        "experience_level_id": template.experience_level_id,
        "experience_level_name": experience_level_name
    })


@router.get("/templates/{template_id}/stats", response_model=ResponseModel)
def get_template_stats(
    template_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """活动领取及核销统计"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()
    if not template:
        return ResponseModel(code=404, message="模板不存在")

    now = datetime.now()
    coupon_query = db.query(MemberCoupon).filter(
        MemberCoupon.template_id == template_id
    )
    used_count = coupon_query.filter(MemberCoupon.status == 'used').count()
    locked_count = coupon_query.filter(MemberCoupon.status == 'locked').count()
    unused_count = coupon_query.filter(
        MemberCoupon.status == 'unused',
        or_(MemberCoupon.end_time.is_(None), MemberCoupon.end_time >= now)
    ).count()
    expired_count = coupon_query.filter(
        MemberCoupon.status == 'unused',
        MemberCoupon.end_time < now
    ).count()
    issued_count = template.issued_count or 0

    return ResponseModel(data={
        "template_id": template.id,
        "name": template.name,
        "total_count": template.total_count,
        "issued_count": issued_count,
        "used_count": used_count,
        "locked_count": locked_count,
        "unused_count": unused_count,
        "expired_count": expired_count,
        "usage_rate": round(used_count / issued_count, 2) if issued_count else 0.0,
        "claim_enabled": template.claim_enabled
    })


@router.get("/templates/{template_id}/claims", response_model=ResponseModel)
def get_template_claims(
    template_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """活动领取明细，按领取时间倒序"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()
    if not template:
        return ResponseModel(code=404, message="模板不存在")

    query = db.query(MemberCoupon).filter(
        MemberCoupon.template_id == template_id
    )
    total = query.count()
    coupons = query.order_by(MemberCoupon.created_at.desc())\
        .offset((page - 1) * page_size).limit(page_size).all()
    member_ids = list({coupon.member_id for coupon in coupons})
    members = db.query(Member).filter(
        Member.id.in_(member_ids),
        Member.is_deleted == False
    ).all() if member_ids else []
    member_map = {member.id: member for member in members}
    now = datetime.now()

    items = []
    for coupon in coupons:
        member = member_map.get(coupon.member_id)
        items.append({
            "coupon_id": coupon.id,
            "member_id": coupon.member_id,
            "member_nickname": member.nickname if member else None,
            "member_phone": member.phone if member else None,
            "status": coupon.status,
            "expired": bool(coupon.end_time and coupon.end_time < now),
            "claim_time": coupon.created_at.strftime("%Y-%m-%d %H:%M:%S") if coupon.created_at else None,
            "start_time": coupon.start_time.strftime("%Y-%m-%d %H:%M:%S") if coupon.start_time else None,
            "end_time": coupon.end_time.strftime("%Y-%m-%d %H:%M:%S") if coupon.end_time else None,
            "use_time": coupon.use_time.strftime("%Y-%m-%d %H:%M:%S") if coupon.use_time else None,
            "order_id": coupon.order_id
        })

    return ResponseModel(data={"items": items, "total": total})


@router.post("/templates", response_model=ResponseModel)
def create_template(
    data: dict,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """创建优惠券模板"""
    coupon_type = data.get("type")

    # 体验券类型验证
    if coupon_type == "experience":
        if not data.get("experience_days"):
            return ResponseModel(code=400, message="体验券必须设置体验天数")
        if not data.get("experience_level_id"):
            return ResponseModel(code=400, message="体验券必须选择会员等级")

    template = CouponTemplate(
        name=data.get("name"),
        type=coupon_type,
        discount_value=data.get("discount_value"),
        min_amount=data.get("min_amount", 0),
        max_discount=data.get("max_discount"),
        applicable_type=data.get("applicable_type", "all"),
        applicable_ids=data.get("applicable_ids"),
        valid_days=data.get("valid_days"),
        start_time=datetime.strptime(data.get("start_time"), "%Y-%m-%d %H:%M") if data.get("start_time") else None,
        end_time=datetime.strptime(data.get("end_time"), "%Y-%m-%d %H:%M") if data.get("end_time") else None,
        total_count=data.get("total_count", 0),
        per_limit=data.get("per_limit", 1),
        is_active=data.get("is_active", True),
        claim_enabled=data.get("claim_enabled", False),
        non_member_only=data.get("non_member_only", False),
        description=data.get("description"),
        experience_days=data.get("experience_days"),
        experience_level_id=data.get("experience_level_id")
    )
    db.add(template)
    db.commit()
    db.refresh(template)

    return ResponseModel(message="创建成功", data={"id": template.id})


@router.put("/templates/{template_id}", response_model=ResponseModel)
def update_template(
    template_id: int,
    data: dict,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """更新优惠券模板"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()

    if not template:
        return ResponseModel(code=404, message="模板不存在")

    for key, value in data.items():
        if key in ["start_time", "end_time"] and value:
            value = datetime.strptime(value, "%Y-%m-%d %H:%M")
        if hasattr(template, key):
            setattr(template, key, value)

    db.commit()
    return ResponseModel(message="更新成功")


@router.delete("/templates/{template_id}", response_model=ResponseModel)
def delete_template(
    template_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """删除优惠券模板"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()

    if not template:
        return ResponseModel(code=404, message="模板不存在")

    template.is_deleted = True
    db.commit()
    return ResponseModel(message="删除成功")


# ================== 发放优惠券 ==================

@router.post("/templates/{template_id}/issue", response_model=ResponseModel)
def issue_coupon(
    template_id: int,
    data: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """发放优惠券（同时发送微信通知）"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == template_id,
        CouponTemplate.is_deleted == False
    ).first()

    if not template:
        return ResponseModel(code=404, message="模板不存在")

    if not template.is_active:
        return ResponseModel(code=400, message="该优惠券已停用")

    member_ids = data.get("member_ids", [])
    if not member_ids:
        return ResponseModel(code=400, message="请选择要发放的会员")

    # 是否发送通知（默认发送）
    send_notification = data.get("send_notification", True)

    success_count = 0
    notifications_to_send = []  # 收集需要发送通知的会员信息

    for member_id in member_ids:
        # 检查是否超过总量限制
        if template.total_count > 0 and template.issued_count >= template.total_count:
            break

        # 检查会员是否存在
        member = db.query(Member).filter(Member.id == member_id).first()
        if not member:
            continue

        # 检查是否超过个人限领数量
        existing_count = db.query(MemberCoupon).filter(
            MemberCoupon.template_id == template_id,
            MemberCoupon.member_id == member_id
        ).count()
        if existing_count >= template.per_limit:
            continue

        # 计算有效期
        if template.valid_days:
            start_time = datetime.now()
            end_time = start_time + timedelta(days=template.valid_days)
        else:
            start_time = template.start_time
            end_time = template.end_time

        # 创建会员优惠券
        coupon = MemberCoupon(
            template_id=template_id,
            member_id=member_id,
            name=template.name,
            type=template.type,
            discount_value=template.discount_value,
            min_amount=template.min_amount,
            start_time=start_time,
            end_time=end_time,
            status="unused",
            experience_days=template.experience_days,
            experience_level_id=template.experience_level_id
        )
        db.add(coupon)
        template.issued_count += 1
        success_count += 1

        # 收集需要发送通知的会员信息（只有有openid的会员才能收到通知）
        if send_notification and member.openid:
            # 格式化优惠券面值显示
            if template.type == "discount":
                coupon_value = f"{float(template.discount_value)}折"
            elif template.type == "cash":
                coupon_value = f"满{float(template.min_amount)}减{float(template.discount_value)}元"
            elif template.type == "hour_free":
                coupon_value = f"免费{float(template.discount_value)}小时场馆"
            elif template.type == "experience":
                # 体验券显示体验天数和会员等级
                level_name = "会员"
                if template.experience_level_id:
                    level = db.query(MemberLevel).filter(MemberLevel.id == template.experience_level_id).first()
                    if level:
                        level_name = level.name
                coupon_value = f"{level_name}体验{template.experience_days}天"
            else:
                coupon_value = f"{float(template.discount_value)}元"

            notifications_to_send.append({
                "openid": member.openid,
                "coupon_name": template.name,
                "coupon_value": coupon_value,
                "expire_date": end_time.strftime("%Y-%m-%d") if end_time else "长期有效"
            })

    db.commit()

    # 在后台发送通知（不阻塞主请求）
    if notifications_to_send:
        background_tasks.add_task(run_send_notifications, notifications_to_send)

    return ResponseModel(
        message=f"成功发放 {success_count} 张优惠券" + (f"，正在发送 {len(notifications_to_send)} 条通知" if notifications_to_send else "")
    )


# ================== 会员优惠券 ==================

@router.get("/member-coupons", response_model=PageResponseModel)
def get_member_coupons(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    member_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """获取会员优惠券列表"""
    query = db.query(MemberCoupon)

    if member_id:
        query = query.filter(MemberCoupon.member_id == member_id)
    if status:
        query = query.filter(MemberCoupon.status == status)

    total = query.count()
    items = query.order_by(MemberCoupon.created_at.desc())\
        .offset((page - 1) * page_size).limit(page_size).all()

    result_list = []
    for item in items:
        member = db.query(Member).filter(Member.id == item.member_id).first()
        result_list.append({
            "id": item.id,
            "template_id": item.template_id,
            "member_id": item.member_id,
            "member_nickname": member.nickname if member else None,
            "name": item.name,
            "type": item.type,
            "discount_value": float(item.discount_value) if item.discount_value else None,
            "min_amount": float(item.min_amount) if item.min_amount else 0,
            "start_time": item.start_time.strftime("%Y-%m-%d %H:%M") if item.start_time else None,
            "end_time": item.end_time.strftime("%Y-%m-%d %H:%M") if item.end_time else None,
            "status": item.status,
            "use_time": item.use_time.strftime("%Y-%m-%d %H:%M:%S") if item.use_time else None,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None
        })

    return PageResponseModel(
        data={
            "list": result_list,
            "total": total,
            "page": page,
            "page_size": page_size
        }
    )


# ================== 批量发放月度券 ==================

@router.post("/batch-issue-monthly", response_model=ResponseModel)
def batch_issue_monthly_coupons(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """管理员手动触发：为所有符合条件的 SS 会员补发本月月度券"""
    from app.services.monthly_coupon_service import MonthlyCouponService
    svc = MonthlyCouponService(db)

    ss_members = db.query(Member).join(MemberLevel).filter(
        MemberLevel.level_code == 'SS',
        Member.subscription_status == 'active',
        Member.member_expire_time > datetime.now(),
        Member.is_deleted == False
    ).all()

    issued_count = 0
    for m in ss_members:
        result = svc.check_and_issue_monthly(m)
        if result:
            issued_count += 1

    return ResponseModel(
        message=f"成功为 {issued_count} 位会员发放月度券",
        data={"issued_count": issued_count, "total_checked": len(ss_members)}
    )


# ================== 扫码核销 ==================

@router.post("/verify-coupon", response_model=ResponseModel)
def verify_coupon(
    data: dict,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """员工扫码核销优惠券（仅管理后台可用）"""
    coupon_id = data.get("coupon_id")
    if not coupon_id:
        raise HTTPException(status_code=400, detail="缺少 coupon_id")

    coupon = db.query(MemberCoupon).filter(MemberCoupon.id == coupon_id).first()
    if not coupon:
        raise HTTPException(status_code=404, detail="优惠券不存在")

    if coupon.status == "used":
        raise HTTPException(status_code=400, detail="该优惠券已核销")
    if coupon.status == "expired":
        raise HTTPException(status_code=400, detail="该优惠券已过期")
    if coupon.status != "unused":
        raise HTTPException(status_code=400, detail=f"券状态异常: {coupon.status}")

    now = datetime.now()
    if coupon.end_time and now > coupon.end_time:
        coupon.status = "expired"
        db.commit()
        raise HTTPException(status_code=400, detail="该优惠券已过期")

    coupon.status = "used"
    coupon.use_time = now
    coupon.order_type = "verify"
    coupon.order_id = current_user.id
    db.commit()

    member = db.query(Member).filter(Member.id == coupon.member_id).first()

    return ResponseModel(data={
        "coupon_id": coupon.id,
        "coupon_name": coupon.name,
        "coupon_type": coupon.type,
        "member_nickname": member.nickname if member else None,
        "member_phone": member.phone if member else None,
        "verified_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "verified_by": current_user.username
    })


# ================== 一次性礼品券兑换码 ==================

GIFT_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
GIFT_CODE_LENGTH = 12


class GiftCodeGenerateRequest(BaseModel):
    template_id: int
    count: int = Field(..., ge=1, le=100)
    remark: Optional[str] = Field(None, max_length=200)
    assigned_member_id: Optional[int] = None


class GiftCodeAssignRequest(BaseModel):
    member_id: int


def get_gift_admin(current_user=Depends(get_current_user)):
    """仅允许白名单管理员管理礼品券兑换码。"""
    allowed_usernames = {
        username.strip()
        for username in settings.GIFT_ADMIN_USERNAMES.split(',')
        if username.strip()
    }
    if current_user.username not in allowed_usernames:
        raise HTTPException(status_code=403, detail="无礼品券管理权限")
    return current_user


def _random_gift_code() -> str:
    return ''.join(secrets.choice(GIFT_CODE_ALPHABET) for _ in range(GIFT_CODE_LENGTH))


def _generate_unique_gift_codes(db: Session, count: int) -> List[str]:
    """生成批次内不重复且数据库中不存在的随机码。"""
    codes = set()
    while len(codes) < count:
        candidates = {
            _random_gift_code()
            for _ in range((count - len(codes)) * 2)
        }
        candidates.difference_update(codes)
        if not candidates:
            continue
        existing_codes = {
            row[0] for row in db.query(CouponGiftCode.code).filter(
                CouponGiftCode.code.in_(candidates)
            ).all()
        }
        codes.update(candidates - existing_codes)
    return list(codes)[:count]


@router.post("/gift-codes/generate", response_model=ResponseModel)
def generate_gift_codes(
    data: GiftCodeGenerateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_gift_admin)
):
    """为启用的券模板批量生成一次性礼品码，可同时指定归属会员。"""
    template = db.query(CouponTemplate).filter(
        CouponTemplate.id == data.template_id,
        CouponTemplate.is_deleted == False
    ).first()
    if not template:
        return ResponseModel(code=404, message="券模板不存在")
    if not template.is_active:
        return ResponseModel(code=400, message="该优惠券模板已停用")

    assigned_member = None
    if data.assigned_member_id is not None:
        assigned_member = db.query(Member).filter(
            Member.id == data.assigned_member_id,
            Member.is_deleted == False
        ).first()
        if not assigned_member:
            return ResponseModel(code=404, message="归属会员不存在")

    assigned_at = datetime.now() if assigned_member else None
    codes = _generate_unique_gift_codes(db, data.count)
    gift_codes = [
        CouponGiftCode(
            code=code,
            template_id=template.id,
            status="unused",
            member_id=None,
            assigned_member_id=assigned_member.id if assigned_member else None,
            assigned_at=assigned_at,
            created_by=current_user.username,
            remark=data.remark,
        )
        for code in codes
    ]
    db.add_all(gift_codes)
    db.commit()

    return ResponseModel(message="生成成功", data={
        "generated": [{"id": item.id, "code": item.code} for item in gift_codes]
    })


@router.post("/gift-codes/{gift_code_id}/assign", response_model=ResponseModel)
def assign_gift_code(
    gift_code_id: int,
    data: GiftCodeAssignRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_gift_admin)
):
    """将未兑换的礼品码分配或改派给会员。"""
    gift_code = db.query(CouponGiftCode).filter(
        CouponGiftCode.id == gift_code_id
    ).populate_existing().with_for_update().first()
    if not gift_code:
        return ResponseModel(code=404, message="礼品码不存在")
    if gift_code.status != "unused":
        return ResponseModel(code=400, message="仅未兑换的礼品码可分配")

    member = db.query(Member).filter(
        Member.id == data.member_id,
        Member.is_deleted == False
    ).first()
    if not member:
        return ResponseModel(code=404, message="归属会员不存在")

    gift_code.assigned_member_id = member.id
    gift_code.assigned_at = datetime.now()
    db.commit()
    return ResponseModel(message="分配成功", data={
        "id": gift_code.id,
        "assigned_member_id": gift_code.assigned_member_id,
        "assigned_member_nickname": member.nickname,
        "assigned_at": gift_code.assigned_at.strftime("%Y-%m-%d %H:%M:%S"),
    })


@router.get("/gift-codes/list", response_model=ResponseModel)
def get_gift_codes(
    template_id: Optional[int] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_gift_admin)
):
    """分页查询礼品码、归属会员及兑换会员信息。"""
    query = db.query(CouponGiftCode)
    if template_id is not None:
        query = query.filter(CouponGiftCode.template_id == template_id)
    if status:
        query = query.filter(CouponGiftCode.status == status)

    total = query.count()
    gift_codes = query.order_by(
        CouponGiftCode.created_at.desc(), CouponGiftCode.id.desc()
    ).offset((page - 1) * page_size).limit(page_size).all()

    template_ids = {item.template_id for item in gift_codes}
    member_ids = {item.member_id for item in gift_codes if item.member_id is not None}
    member_ids.update(
        item.assigned_member_id for item in gift_codes
        if item.assigned_member_id is not None
    )
    templates = db.query(CouponTemplate).filter(
        CouponTemplate.id.in_(template_ids)
    ).all() if template_ids else []
    members = db.query(Member).filter(
        Member.id.in_(member_ids)
    ).all() if member_ids else []
    template_map = {item.id: item for item in templates}
    member_map = {item.id: item for item in members}

    items = []
    for gift_code in gift_codes:
        template = template_map.get(gift_code.template_id)
        member = member_map.get(gift_code.member_id)
        assigned_member = member_map.get(gift_code.assigned_member_id)
        items.append({
            "id": gift_code.id,
            "code": gift_code.code,
            "template_id": gift_code.template_id,
            "template_name": template.name if template else None,
            "status": gift_code.status,
            "member_nickname": member.nickname if member else None,
            "member_phone": member.phone if member else None,
            "assigned_member_id": gift_code.assigned_member_id,
            "assigned_member_nickname": assigned_member.nickname if assigned_member else None,
            "assigned_at": gift_code.assigned_at.strftime("%Y-%m-%d %H:%M:%S") if gift_code.assigned_at else None,
            "coupon_id": gift_code.coupon_id,
            "used_at": gift_code.used_at.strftime("%Y-%m-%d %H:%M:%S") if gift_code.used_at else None,
            "created_at": gift_code.created_at.strftime("%Y-%m-%d %H:%M:%S") if gift_code.created_at else None,
            "created_by": gift_code.created_by,
            "remark": gift_code.remark,
        })

    return ResponseModel(data={"items": items, "total": total})


@router.post("/gift-codes/{gift_code_id}/disable", response_model=ResponseModel)
def disable_gift_code(
    gift_code_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_gift_admin)
):
    """作废尚未兑换的礼品码。"""
    gift_code = db.query(CouponGiftCode).filter(
        CouponGiftCode.id == gift_code_id
    ).first()
    if not gift_code:
        return ResponseModel(code=404, message="礼品码不存在")
    if gift_code.status != "unused":
        return ResponseModel(code=400, message="仅未兑换的礼品码可作废")

    gift_code.status = "disabled"
    db.commit()
    return ResponseModel(message="作废成功", data={
        "id": gift_code.id,
        "status": gift_code.status,
    })


@router.get("/gift-codes/{gift_code_id}/qrcode", response_model=ResponseModel)
async def get_gift_code_qrcode(
    gift_code_id: int,
    env_version: Literal["release", "trial", "develop"] = Query("release"),
    db: Session = Depends(get_db),
    current_user=Depends(get_gift_admin)
):
    """生成打开首页并携带 g=兑换码 场景值的小程序码。"""
    gift_code = db.query(CouponGiftCode).filter(
        CouponGiftCode.id == gift_code_id
    ).first()
    if not gift_code:
        raise HTTPException(status_code=404, detail="礼品码不存在")

    scene = f"g={gift_code.code}"
    try:
        image_data = await user_wechat_service.get_unlimited_wxacode(
            scene=scene,
            page="pages/index/index",
            width=430,
            env_version=env_version,
        )
        base64_str = base64.b64encode(image_data).decode("utf-8")
        return ResponseModel(data={
            "base64": f"data:image/png;base64,{base64_str}"
        })
    except WeChatAPIError as exc:
        raise HTTPException(status_code=400, detail=f"生成小程序码失败: {exc.errmsg}")
