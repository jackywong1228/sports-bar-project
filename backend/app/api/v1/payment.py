"""
微信支付相关API（小程序端使用）
"""
from fastapi import APIRouter, Depends, Request, Header, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from decimal import Decimal
import json

from app.core.database import get_db
from app.core.wechat_pay import wechat_pay
from app.api.deps import get_current_member
from app.models.finance import RechargeOrder, RechargePackage
from app.models.member import Member, CoinRecord, PointRecord, MemberCardOrder, MemberCard
from app.models import Reservation, CoachBooking, CoachCourseSession, FoodOrder
from app.models.coupon import MemberCoupon
from app.services import food_service
from app.services import printer_service
from app.services.referral_gift_service import issue_for_card_order
from app.schemas.response import ResponseModel

import logging
logger = logging.getLogger(__name__)

router = APIRouter()


def _confirm_recharge_paid(out_trade_no: str, transaction_id: str, db: Session) -> bool:
    """确认充值订单已支付（带行锁 + 幂等检查）

    供微信回调和前端轮询两条路径共用，防止并发重复发放金币（P0-2 修复）。
    返回 True 表示订单已是 paid 状态（本次确认或之前已确认）。
    """
    order = db.query(RechargeOrder).filter(
        RechargeOrder.order_no == out_trade_no
    ).with_for_update().first()

    if not order:
        return False

    # 幂等：已支付则直接返回，不重复加金币
    if order.status == "paid":
        return True

    order.status = "paid"
    order.transaction_id = transaction_id
    order.pay_time = datetime.now()

    # 会员加金币（带会员锁防并发）
    member = db.query(Member).filter(Member.id == order.member_id).with_for_update().first()
    if member:
        total_coins = order.coins + order.bonus_coins
        member.coin_balance = (member.coin_balance or 0) + total_coins
        coin_record = CoinRecord(
            member_id=member.id,
            type="recharge",
            amount=total_coins,
            balance=member.coin_balance,
            remark=f"充值{order.amount}元，获得{order.coins}金币，赠送{order.bonus_coins}金币"
        )
        db.add(coin_record)

    db.commit()
    return True


def _package_to_legacy_dict(pkg: RechargePackage) -> dict:
    """将 RechargePackage ORM 对象映射到旧 API 字段结构（保持前端兼容）"""
    amount = float(pkg.amount)
    coins = pkg.coin_amount
    bonus = pkg.bonus_coins or 0
    total = coins + bonus
    return {
        "id": pkg.id,
        "amount": amount,
        "coins": coins,
        "bonus": bonus,
        "label": f"{int(amount) if amount.is_integer() else amount}元={total}金币",
    }


@router.get("/packages", response_model=ResponseModel)
def get_recharge_packages(db: Session = Depends(get_db)):
    """获取充值套餐列表（从数据库读取，1元=1金币）"""
    packages = db.query(RechargePackage).filter(
        RechargePackage.is_active == True,
        RechargePackage.is_deleted == False
    ).order_by(RechargePackage.sort_order, RechargePackage.id).all()
    return ResponseModel(data=[_package_to_legacy_dict(p) for p in packages])


@router.post("/create-order", response_model=ResponseModel)
def create_recharge_order(
    data: dict,
    current_member: Member = Depends(get_current_member),
    db: Session = Depends(get_db)
):
    """
    创建充值订单

    认证：需要会员 token（P0-1 修复，禁止匿名为他人发起支付）
    参数:
        package_id: 套餐ID
    """
    package_id = data.get("package_id")
    if not package_id:
        return ResponseModel(code=400, message="缺少 package_id")

    # 从数据库读取套餐
    package = db.query(RechargePackage).filter(
        RechargePackage.id == package_id,
        RechargePackage.is_active == True,
        RechargePackage.is_deleted == False
    ).first()
    if not package:
        return ResponseModel(code=400, message="套餐不存在")

    pkg_amount = float(package.amount)
    pkg_coins = package.coin_amount
    pkg_bonus = package.bonus_coins or 0
    pkg_label = f"{int(pkg_amount) if pkg_amount.is_integer() else pkg_amount}元={pkg_coins + pkg_bonus}金币"

    # 从 token 解出的当前会员获取身份（不再信请求体的 member_id/openid）
    member_id = current_member.id
    openid = current_member.openid
    if not openid:
        return ResponseModel(code=400, message="请先完成微信授权")

    # 生成订单号
    order_no = wechat_pay.generate_out_trade_no("CZ")

    # 创建充值订单
    order = RechargeOrder(
        order_no=order_no,
        member_id=member_id,
        amount=pkg_amount,
        coins=pkg_coins,
        bonus_coins=pkg_bonus,
        status="pending",
        expire_time=datetime.now() + timedelta(minutes=30)
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    # 调用微信支付创建预支付订单
    total_amount = int(pkg_amount * 100)  # 元转分（微信支付要求）
    result = wechat_pay.create_jsapi_order(
        out_trade_no=order_no,
        total_amount=total_amount,
        description=f"金币充值-{pkg_label}",
        openid=openid,
        attach=json.dumps({"order_id": order.id, "type": "recharge"})
    )

    if "error" in result:
        order.status = "failed"
        db.commit()
        return ResponseModel(code=500, message=result["error"])

    return ResponseModel(data={
        "order_id": order.id,
        "order_no": order_no,
        "pay_params": result
    })


@router.post("/notify", response_model=ResponseModel)
async def payment_notify(
    request: Request,
    db: Session = Depends(get_db),
    wechatpay_timestamp: str = Header(None, alias="Wechatpay-Timestamp"),
    wechatpay_nonce: str = Header(None, alias="Wechatpay-Nonce"),
    wechatpay_signature: str = Header(None, alias="Wechatpay-Signature"),
    wechatpay_serial: str = Header(None, alias="Wechatpay-Serial")
):
    """
    微信支付回调通知
    """
    body = await request.body()
    body_str = body.decode('utf-8')

    # 验证签名
    if not wechat_pay.verify_signature(
        wechatpay_timestamp,
        wechatpay_nonce,
        body_str,
        wechatpay_signature,
        wechatpay_serial
    ):
        return {"code": "FAIL", "message": "签名验证失败"}

    # 解析通知数据
    try:
        notify_data = json.loads(body_str)
        resource = notify_data.get("resource", {})

        # 解密resource
        decrypted = wechat_pay.decrypt_resource(
            resource.get("ciphertext"),
            resource.get("nonce"),
            resource.get("associated_data")
        )

        if not decrypted:
            return {"code": "FAIL", "message": "解密失败"}

        out_trade_no = decrypted.get("out_trade_no")
        transaction_id = decrypted.get("transaction_id")
        trade_state = decrypted.get("trade_state")
        attach = decrypted.get("attach")

        # 根据订单号前缀判断订单类型（P1-3 修复：用显式 elif 代替兜底 else，未知前缀拒绝处理）
        if out_trade_no.startswith("MC"):
            # 会员卡订单
            return _handle_member_card_notify(out_trade_no, transaction_id, trade_state, db)
        elif out_trade_no.startswith("RV"):
            # 场馆预约订单
            return _handle_reservation_notify(out_trade_no, transaction_id, trade_state, attach, db)
        elif out_trade_no.startswith("CB"):
            # 教练约课订单（CoachBooking，阶段 2 新链路）
            return _handle_coach_booking_notify(out_trade_no, transaction_id, trade_state, db)
        elif out_trade_no.startswith("FD"):
            # 餐饮订单（FoodOrder，餐饮点单收银 Phase 1 新链路）
            return _handle_food_order_notify(out_trade_no, transaction_id, trade_state, db)
        elif out_trade_no.startswith("CZ"):
            # 充值订单
            return _handle_recharge_notify(out_trade_no, transaction_id, trade_state, db)
        else:
            logger.warning(f"未知订单类型，前缀不匹配: {out_trade_no}")
            return {"code": "FAIL", "message": "未知订单类型"}

    except Exception as e:
        return {"code": "FAIL", "message": str(e)}


def _handle_recharge_notify(out_trade_no: str, transaction_id: str, trade_state: str, db: Session):
    """处理充值订单支付回调（薄包装，实际逻辑在 _confirm_recharge_paid 中）"""
    try:
        if trade_state == "SUCCESS":
            ok = _confirm_recharge_paid(out_trade_no, transaction_id, db)
            if not ok:
                return {"code": "FAIL", "message": "订单不存在"}
        return {"code": "SUCCESS", "message": "成功"}
    except Exception as e:
        db.rollback()
        return {"code": "FAIL", "message": f"处理失败: {str(e)}"}


def _handle_member_card_notify(out_trade_no: str, transaction_id: str, trade_state: str, db: Session):
    """处理会员卡订单支付回调"""
    try:
        # 使用悲观锁查询订单，确保幂等性
        order = db.query(MemberCardOrder).filter(
            MemberCardOrder.order_no == out_trade_no
        ).with_for_update().first()

        if not order:
            db.rollback()
            return {"code": "FAIL", "message": "订单不存在"}

        # 幂等性检查：如果订单已支付，直接返回成功
        if order.status == "paid":
            db.rollback()
            return {"code": "SUCCESS", "message": "成功"}

        if trade_state == "SUCCESS":
            now = datetime.now()

            # 更新订单状态
            order.status = "paid"
            order.transaction_id = transaction_id
            order.pay_time = now

            try:
                issue_for_card_order(db, order)
            except Exception:
                logger.exception("年卡裂变发码失败，订单号：%s", order.order_no)

            # 使用悲观锁获取会员，防止并发问题
            member = db.query(Member).filter(Member.id == order.member_id).with_for_update().first()
            if member:
                # 计算会员有效期
                if member.member_expire_time and member.member_expire_time > now:
                    start_time = member.member_expire_time
                    expire_time = start_time + timedelta(days=order.duration_days)
                else:
                    start_time = now
                    expire_time = now + timedelta(days=order.duration_days)

                order.start_time = start_time
                order.expire_time = expire_time

                # 升级会员等级 + 修复subscription_status
                member.level_id = order.level_id
                member.member_expire_time = expire_time
                member.subscription_status = 'active'
                member.subscription_start_date = start_time.date() if hasattr(start_time, 'date') else now.date()

                # 发放赠送金币
                if order.bonus_coins and float(order.bonus_coins) > 0:
                    member.coin_balance = float(member.coin_balance or 0) + float(order.bonus_coins)
                    coin_record = CoinRecord(
                        member_id=member.id,
                        type="income",
                        amount=order.bonus_coins,
                        balance=member.coin_balance,
                        source="会员卡赠送",
                        remark=f"购买会员卡赠送金币，订单号：{order.order_no}"
                    )
                    db.add(coin_record)

                # 发放赠送积分
                if order.bonus_points and order.bonus_points > 0:
                    member.point_balance = (member.point_balance or 0) + order.bonus_points
                    point_record = PointRecord(
                        member_id=member.id,
                        type="income",
                        amount=order.bonus_points,
                        balance=member.point_balance,
                        source="会员卡赠送",
                        remark=f"购买会员卡赠送积分，订单号：{order.order_no}"
                    )
                    db.add(point_record)

                # 更新会员卡销量
                card = db.query(MemberCard).filter(MemberCard.id == order.card_id).first()
                if card:
                    card.sales_count = (card.sales_count or 0) + 1

            db.commit()
        else:
            db.rollback()

        return {"code": "SUCCESS", "message": "成功"}
    except Exception as e:
        db.rollback()
        return {"code": "FAIL", "message": f"处理失败: {str(e)}"}


def _handle_reservation_notify(out_trade_no: str, transaction_id: str, trade_state: str, attach: str, db: Session):
    """处理场馆预约订单支付回调"""
    try:
        reservation = db.query(Reservation).filter(
            Reservation.out_trade_no == out_trade_no
        ).with_for_update().first()

        if not reservation:
            db.rollback()
            return {"code": "FAIL", "message": "预约订单不存在"}

        # 幂等性检查
        if reservation.status != "unpaid":
            db.rollback()
            return {"code": "SUCCESS", "message": "成功"}

        # 解析attach数据
        try:
            attach_data = json.loads(attach) if attach else {}
        except (json.JSONDecodeError, TypeError):
            attach_data = {}
        coupon_id = attach_data.get("coupon_id")

        if trade_state == "SUCCESS":
            reservation.status = "pending"
            reservation.transaction_id = transaction_id
            if coupon_id:
                coupon = db.query(MemberCoupon).filter(
                    MemberCoupon.id == coupon_id,
                    MemberCoupon.member_id == reservation.member_id,
                    MemberCoupon.status.in_(['locked', 'unused'])
                ).with_for_update().first()
                if coupon:
                    coupon.status = 'used'
                    coupon.use_time = datetime.now()
                    coupon.order_type = 'reservation'
                    coupon.order_id = reservation.id

            db.commit()
        else:
            # 支付失败：取消预约，解锁优惠券
            reservation.status = "cancelled"
            if coupon_id:
                coupon = db.query(MemberCoupon).filter(
                    MemberCoupon.id == coupon_id,
                    MemberCoupon.member_id == reservation.member_id,
                    MemberCoupon.status == 'locked'
                ).first()
                if coupon:
                    coupon.status = 'unused'
            db.commit()

        return {"code": "SUCCESS", "message": "成功"}
    except Exception as e:
        db.rollback()
        return {"code": "FAIL", "message": f"处理失败: {str(e)}"}


def _handle_coach_booking_notify(out_trade_no: str, transaction_id: str, trade_state: str, db: Session):
    """处理教练约课订单支付回调（CoachBooking，CB 前缀商户单号）"""
    try:
        booking = db.query(CoachBooking).filter(
            CoachBooking.out_trade_no == out_trade_no
        ).with_for_update().first()

        if not booking:
            db.rollback()
            return {"code": "FAIL", "message": "约课订单不存在"}

        # 幂等性检查：只有 pending（待支付）才处理
        if booking.status != "pending":
            db.rollback()
            return {"code": "SUCCESS", "message": "成功"}

        if trade_state == "SUCCESS":
            booking.status = "confirmed"
            booking.transaction_id = transaction_id
        else:
            # 支付失败/关闭：取消订单并释放座位
            booking.status = "cancelled"
            booking.cancel_reason = "微信支付未完成"
            booking.cancel_time = datetime.now()
            db.execute(
                CoachCourseSession.__table__.update()
                .where(CoachCourseSession.id == booking.session_id)
                .where(CoachCourseSession.booked_count > 0)
                .values(booked_count=CoachCourseSession.booked_count - 1)
            )

        db.commit()
        return {"code": "SUCCESS", "message": "成功"}
    except Exception as e:
        db.rollback()
        return {"code": "FAIL", "message": f"处理失败: {str(e)}"}


def _handle_food_order_notify(out_trade_no: str, transaction_id: str, trade_state: str, db: Session):
    """处理餐饮订单支付回调（FoodOrder，FD 前缀商户单号）

    行锁 + 幂等写法与 CB（教练约课）handler 一致：
    仅 unpaid 状态处理；成功走 mark_order_paid 统一落账（核销券/销量/统计）；
    非成功则取消订单、回补库存、解锁优惠券。
    注意：惰性超时关单与回调存在竞态——若回调到达时订单已被超时关闭，
    幂等分支直接返回成功（款项已收，需人工退款，属极小概率边界）。
    """
    try:
        order = db.query(FoodOrder).filter(
            FoodOrder.out_trade_no == out_trade_no
        ).with_for_update().first()

        if not order:
            db.rollback()
            return {"code": "FAIL", "message": "餐饮订单不存在"}

        # 幂等性检查：只有 unpaid（待支付）才处理
        if order.status != "unpaid":
            db.rollback()
            return {"code": "SUCCESS", "message": "成功"}

        if trade_state == "SUCCESS":
            food_service.mark_order_paid(db, order, transaction_id=transaction_id)
        else:
            # 支付失败/关闭：取消订单、回补库存、解锁优惠券
            order.status = "cancelled"
            order.handled_by = "system_pay_fail"
            food_service.restore_stock(db, order.id)
            if order.coupon_id:
                coupon = db.query(MemberCoupon).filter(MemberCoupon.id == order.coupon_id).first()
                if coupon and coupon.status == "locked":
                    coupon.status = "unused"
                    coupon.order_type = None

        db.commit()
        if trade_state == "SUCCESS":
            # 微信支付回调成功后触发云打印（异步线程，失败不影响回调应答）
            printer_service.trigger_print(order.id)
        return {"code": "SUCCESS", "message": "成功"}
    except Exception as e:
        db.rollback()
        return {"code": "FAIL", "message": f"处理失败: {str(e)}"}


@router.get("/order/{order_no}", response_model=ResponseModel)
def query_order(
    order_no: str,
    current_member: Member = Depends(get_current_member),
    db: Session = Depends(get_db)
):
    """查询充值订单状态

    认证：需要会员 token（P0-1 修复，防止匿名遍历订单）
    并发：通过 _confirm_recharge_paid 加行锁 + 幂等检查（P0-2 修复，防止回调与轮询双发金币）
    """
    order = db.query(RechargeOrder).filter(
        RechargeOrder.order_no == order_no,
        RechargeOrder.member_id == current_member.id  # 归属校验，防止越权查他人订单
    ).first()

    if not order:
        return ResponseModel(code=404, message="订单不存在")

    # 如果订单仍 pending，主动查询微信确认状态（处理回调延迟场景）
    if order.status == "pending":
        result = wechat_pay.query_order(order_no)
        if result.get("trade_state") == "SUCCESS":
            # 复用回调路径的带锁幂等逻辑，与 _handle_recharge_notify 完全一致
            _confirm_recharge_paid(
                out_trade_no=order_no,
                transaction_id=result.get("transaction_id"),
                db=db
            )
            db.refresh(order)

    return ResponseModel(data={
        "order_no": order.order_no,
        "amount": float(order.amount),
        "coins": order.coins,
        "bonus_coins": order.bonus_coins,
        "status": order.status,
        "pay_time": order.pay_time.strftime("%Y-%m-%d %H:%M:%S") if order.pay_time else None
    })


@router.post("/close/{order_no}", response_model=ResponseModel)
def close_order(
    order_no: str,
    current_member: Member = Depends(get_current_member),
    db: Session = Depends(get_db)
):
    """关闭充值订单（P0-1 修复：需会员认证 + 归属校验，禁止恶意关闭他人订单）"""
    order = db.query(RechargeOrder).filter(
        RechargeOrder.order_no == order_no,
        RechargeOrder.member_id == current_member.id,
        RechargeOrder.status == "pending"
    ).first()

    if not order:
        return ResponseModel(code=404, message="订单不存在或已处理")

    # 关闭微信订单
    wechat_pay.close_order(order_no)

    order.status = "closed"
    db.commit()

    return ResponseModel(message="订单已关闭")
