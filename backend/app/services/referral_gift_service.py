"""年卡裂变礼品兑换码发放服务。"""
from datetime import datetime
import logging

from sqlalchemy.orm import Session

from app.models.coupon import CouponGiftCode, CouponTemplate


logger = logging.getLogger(__name__)

REFERRAL_TEMPLATE_NAME = '好友畅打·1小时场地免单券'
REFERRAL_GIFT_COUNT = 2


def issue_for_card_order(db: Session, order) -> int:
    """为年卡订单归属会员生成两个一次性礼品码，不提交当前事务。"""
    if (order.duration_days or 0) < 365:
        return 0

    remark = f'年卡裂变:{order.order_no}'
    existing = db.query(CouponGiftCode.id).filter(
        CouponGiftCode.remark == remark
    ).first()
    if existing:
        return 0

    template = db.query(CouponTemplate).filter(
        CouponTemplate.name == REFERRAL_TEMPLATE_NAME,
        CouponTemplate.is_active == True,
        CouponTemplate.is_deleted == False,
    ).first()
    if not template:
        logger.warning('年卡裂变发码跳过：未找到启用的券模板 %s', REFERRAL_TEMPLATE_NAME)
        return 0

    # 复用管理后台现有生成函数，保持码格式和数据库查重逻辑一致。
    from app.api.v1.coupons import _generate_unique_gift_codes

    codes = _generate_unique_gift_codes(db, REFERRAL_GIFT_COUNT)
    assigned_at = datetime.now()
    db.add_all([
        CouponGiftCode(
            template_id=template.id,
            code=code,
            status='unused',
            assigned_member_id=order.member_id,
            assigned_at=assigned_at,
            created_by='system',
            remark=remark,
        )
        for code in codes
    ])
    db.flush()
    return REFERRAL_GIFT_COUNT
