"""预约权限检查服务（三级会员制版本: S/SS/SSS）"""
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import and_, func

from app.models import Member, MemberLevel, Reservation, MemberCoupon, CouponTemplate, Venue


# 场馆线上预约时段（半开区间 [start, end)）
# 13 表示 13:00 起可线上预约，22 表示 22:00 闭店（即 21:00-22:00 是最后一个可约时段）
# 上午 8:30-12:00 为现场畅打时段，按人头现场售票，不开放线上预约
BUSINESS_HOUR_START = 13
BUSINESS_HOUR_END = 22


def is_coupon_applicable_to_venue(template: CouponTemplate, venue_id: int) -> bool:
    """校验场馆白名单；白名单为空表示不限制，非空则必须精确匹配。"""
    raw_ids = (template.applicable_ids or "").strip()
    if not raw_ids:
        return True

    applicable_ids = set()
    for value in raw_ids.split(','):
        try:
            applicable_ids.add(int(value.strip()))
        except (TypeError, ValueError):
            continue
    return venue_id in applicable_ids


def is_active_paid_member(member: Member) -> bool:
    """是否为当前可订场的有效付费会员。"""
    level = getattr(member, 'level', None)
    return bool(
        level
        and getattr(level, 'can_book_venue', False)
        and member.subscription_status == 'active'
        and member.member_expire_time
        and member.member_expire_time > datetime.now()
    )


class BookingService:
    """预约业务服务 - 三级会员制 S/SS/SSS"""

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def is_business_hour(hour: int) -> bool:
        """判断某个整点小时是否在营业时间内（08:00-22:00）

        hour 代表 "该小时开始的 1 小时段"。
        例如 hour=8 表示 08:00-09:00 段，hour=21 表示 21:00-22:00 段（营业内）；
        hour=22 表示 22:00-23:00 段（已闭店）。
        """
        return BUSINESS_HOUR_START <= hour < BUSINESS_HOUR_END

    @staticmethod
    def check_business_hours_range(start_hour: int, end_hour: int) -> Optional[str]:
        """校验整段预约时间是否完全落在营业时间内

        start_hour: 起始小时（含），如 14 表示 14:00 开始
        end_hour: 结束小时（不含），如 16 表示 16:00 结束（即占用 14:00-16:00 两小时）

        返回 None 表示通过，否则返回拒绝原因。
        """
        if start_hour < BUSINESS_HOUR_START or end_hour > BUSINESS_HOUR_END:
            return (
                f"线上预约时段为 {BUSINESS_HOUR_START:02d}:00-{BUSINESS_HOUR_END:02d}:00；"
                "上午 8:30-12:00 为现场畅打时段，请现场购票入场"
            )
        return None

    def check_booking_permission(
        self,
        member: Member,
        venue_id: int,
        booking_date: date
    ) -> Dict:
        """
        检查会员预约权限（三级会员制）

        规则:
        - S级: 默认无预约权限；持当前场馆可用的有效 hour_free 券时，可凭券预约当天
        - SS级: can_book_venue=True, 仅当天
        - SSS级: can_book_venue=True, 提前3天, 每日2h免费(超出部分付费)
        """
        level = member.level
        permission_denial = None

        # 1. 检查会员等级及订阅有效期；无权限时先尝试 hour_free 券兜底
        if not level or not getattr(level, 'can_book_venue', False):
            permission_denial = {
                "can_book": False,
                "reason": "当前等级无预约权限，请开通SS/SSS会员",
                "need_membership": True
            }
        elif member.subscription_status != 'active' or not member.member_expire_time:
            permission_denial = {
                "can_book": False,
                "reason": "请先开通会员",
                "need_membership": True
            }
        elif member.member_expire_time < datetime.now():
            permission_denial = {
                "can_book": False,
                "reason": "会员已过期，请续费",
                "need_membership": True
            }

        if permission_denial:
            coupon_permission = self._get_hour_free_booking_permission(
                member.id, venue_id, booking_date
            )
            return coupon_permission or permission_denial

        # 2. 检查日期范围
        today = date.today()

        if booking_date < today:
            return {
                "can_book": False,
                "reason": "不能预约过去的日期"
            }

        level_code = level.level_code

        if level_code == 'SS':
            # SS级只能预约当天
            if booking_date != today:
                return {
                    "can_book": False,
                    "reason": "SS级会员仅可预约当天场馆",
                    "booking_range": {
                        "min_date": today.isoformat(),
                        "max_date": today.isoformat()
                    }
                }
            max_date = today

        elif level_code == 'SSS':
            # SSS级可提前3天（booking_range_days 配置）
            booking_range_days = level.booking_range_days if level.booking_range_days else 3
            max_date = today + timedelta(days=booking_range_days)
            if booking_date > max_date:
                return {
                    "can_book": False,
                    "reason": f"SSS级会员最多可提前{booking_range_days}天预约",
                    "booking_range": {
                        "min_date": today.isoformat(),
                        "max_date": max_date.isoformat()
                    }
                }
        else:
            # 其他有 can_book_venue 权限的等级，使用 booking_range_days
            booking_range_days = level.booking_range_days if level.booking_range_days else 0
            max_date = today + timedelta(days=booking_range_days)
            if booking_date > max_date:
                return {
                    "can_book": False,
                    "reason": f"最多可提前{booking_range_days}天预约",
                    "booking_range": {
                        "min_date": today.isoformat(),
                        "max_date": max_date.isoformat()
                    }
                }

        # 4. SSS级检查每日免费小时上限
        daily_free_hours = getattr(level, 'daily_free_hours', 0) or 0
        free_info = None
        if level_code == 'SSS' and daily_free_hours > 0:
            used_minutes = self._get_daily_used_minutes(member.id, booking_date)
            remaining_free_minutes = max(0, daily_free_hours * 60 - used_minutes)
            free_info = {
                "daily_free_hours": daily_free_hours,
                "used_minutes": used_minutes,
                "remaining_free_minutes": remaining_free_minutes
            }

        # 5. 获取可用优惠券
        available_coupons = self._get_available_coupons(member.id, 'venue')

        result = {
            "can_book": True,
            "booking_range": {
                "min_date": today.isoformat(),
                "max_date": max_date.isoformat()
            },
            "available_coupons": available_coupons,
            "level_code": level_code,
        }
        if free_info:
            result["free_usage_info"] = free_info

        return result

    def _resolve_permission_venue_ids(self, ref_id: int) -> List[int]:
        """权限入口可能传场馆类型ID或场馆ID：类型ID展开为该类型下全部场馆ID；
        查不到对应类型时按场馆ID原样返回（预约创建等直接传场馆ID的调用方）。"""
        venues = self.db.query(Venue).filter(
            Venue.type_id == ref_id,
            Venue.is_deleted == False
        ).all()
        if venues:
            return [v.id for v in venues]
        return [ref_id]

    def _get_hour_free_booking_permission(
        self, member_id: int, venue_id: int, booking_date: date
    ) -> Optional[Dict]:
        """无常规预约权限时，返回当前场馆 hour_free 券的当天预约权限。"""
        candidate_venue_ids = self._resolve_permission_venue_ids(venue_id)
        now = datetime.now()
        rows = self.db.query(MemberCoupon, CouponTemplate).join(
            CouponTemplate, MemberCoupon.template_id == CouponTemplate.id
        ).filter(
            MemberCoupon.member_id == member_id,
            MemberCoupon.status == 'unused',
            MemberCoupon.type == 'hour_free',
            MemberCoupon.start_time <= now,
            MemberCoupon.end_time >= now,
            CouponTemplate.applicable_type.in_(['venue', 'all']),
            CouponTemplate.is_deleted == False
        ).all()

        rows = [
            (coupon, template) for coupon, template in rows
            if any(is_coupon_applicable_to_venue(template, vid) for vid in candidate_venue_ids)
        ]
        if not rows:
            return None

        available_coupons = [
            {
                "id": coupon.id,
                "template_id": coupon.template_id,
                "name": coupon.name,
                "type": coupon.type,
                "applicable_type": template.applicable_type or "all",
                "discount_value": float(coupon.discount_value) if coupon.discount_value else None,
                "min_amount": float(coupon.min_amount) if coupon.min_amount else 0,
                "end_time": coupon.end_time.isoformat() if coupon.end_time else None
            }
            for coupon, template in rows
        ]
        today = date.today()
        can_book_today = booking_date == today
        result = {
            "can_book": can_book_today,
            "booking_range": {
                "min_date": today.isoformat(),
                "max_date": today.isoformat()
            },
            "available_coupons": available_coupons,
            "level_code": "S",
            "coupon_required": True,
            "coupon_template_ids": list(dict.fromkeys(
                coupon.template_id for coupon, _ in rows
            )),
            "reason": "持场地免单券仅可预约当天场馆"
        }
        if not can_book_today:
            result["reason"] = "S级会员凭券仅可预约当天场馆"
        return result

    def check_sss_free_limit(self, member_id: int, booking_date: date, duration_minutes: int, daily_free_hours: int) -> Dict:
        """
        SSS级：计算免费部分和付费部分（不再拒绝，超出部分允许付费）

        Returns:
            {
                "allowed": True,
                "fully_free": bool,       # 是否完全在免费额度内
                "free_minutes": int,      # 本次免费的分钟数
                "paid_minutes": int,      # 本次需付费的分钟数
                "remaining_after": int    # 本次预约后剩余免费分钟数
            }
        """
        used_minutes = self._get_daily_used_minutes(member_id, booking_date)
        total_free_minutes = daily_free_hours * 60
        remaining_free = max(0, total_free_minutes - used_minutes)

        if duration_minutes <= remaining_free:
            return {
                "allowed": True,
                "fully_free": True,
                "free_minutes": duration_minutes,
                "paid_minutes": 0,
                "remaining_after": remaining_free - duration_minutes
            }
        else:
            return {
                "allowed": True,
                "fully_free": False,
                "free_minutes": remaining_free,
                "paid_minutes": duration_minutes - remaining_free,
                "remaining_after": 0
            }

    def _get_daily_used_minutes(self, member_id: int, target_date: date) -> int:
        """计算会员某天已预约的总分钟数（排除已取消的）"""
        result = self.db.query(
            func.coalesce(func.sum(Reservation.duration), 0)
        ).filter(
            Reservation.member_id == member_id,
            Reservation.reservation_date == target_date,
            Reservation.status.notin_(['cancelled']),
            Reservation.is_deleted == False
        ).scalar()
        return int(result)

    def _get_available_coupons(self, member_id: int, applicable_type: str) -> List[Dict]:
        """获取可用优惠券列表（按 applicable_type 过滤，排除体验券）"""
        now = datetime.now()

        rows = self.db.query(MemberCoupon, CouponTemplate.applicable_type).join(
            CouponTemplate, MemberCoupon.template_id == CouponTemplate.id
        ).filter(
            MemberCoupon.member_id == member_id,
            MemberCoupon.status == 'unused',
            MemberCoupon.start_time <= now,
            MemberCoupon.end_time >= now,
            MemberCoupon.type != 'experience',
            CouponTemplate.applicable_type.in_([applicable_type, 'all']),
            CouponTemplate.non_member_only == False
        ).all()

        return [
            {
                "id": c.id,
                "name": c.name,
                "type": c.type,
                "applicable_type": tpl_applicable_type or "all",
                "discount_value": float(c.discount_value) if c.discount_value else None,
                "min_amount": float(c.min_amount) if c.min_amount else 0,
                "end_time": c.end_time.isoformat() if c.end_time else None
            }
            for c, tpl_applicable_type in rows
        ]
