from app.models.user import SysUser, SysRole, SysDepartment, SysPermission
from app.models.member import Member, MemberLevel, MemberTag, CoinRecord, PointRecord, MemberCard, MemberCardOrder
from app.models.venue import Venue, VenueType, VenueTypeConfig
from app.models.venue_price import VenuePriceRule
from app.models.reservation import Reservation
from app.models.coach import Coach, CoachSchedule, CoachApplication
from app.models.coach_course import CoachCourse, CoachCourseSession, CoachBooking
from app.models.activity import Activity, ActivityRegistration
from app.models.food import FoodCategory, FoodItem, FoodOrder, FoodOrderItem, FoodSpecGroup, FoodSpecOption  # 餐饮点单收银（Phase 1 重构）
from app.models.coupon import CouponTemplate, MemberCoupon, CouponPack, CouponPackItem, CouponGiftCode
from app.models.mall import ProductCategory, Product, ProductOrder
from app.models.finance import RechargeOrder, ConsumeRecord, CoachSettlement, FinanceStat, RechargePackage
from app.models.message import MessageTemplate, Message, Announcement, Banner
from app.models.ui_asset import UIIcon, UITheme, UIImage
from app.models.ui_editor import UIPageConfig, UIBlockConfig, UIMenuItem, UIConfigVersion
from app.models.team import Team, TeamMember
from app.models.checkin import GateCheckRecord, PointRuleConfig, Leaderboard
from app.models.member_violation import MemberViolation
from app.models.member_coupon_issuance import MemberCouponIssuance
from app.models.review import ServiceReview, ReviewPointConfig
from app.models.member_invitation import MemberInvitation
from app.models.member_qrcode import MemberQrCode
from app.models.feedback import Feedback
from app.models.printer import PrinterConfig  # 云打印机（餐饮点单收银 Phase 5）

__all__ = [
    "SysUser", "SysRole", "SysDepartment", "SysPermission",
    "Member", "MemberLevel", "MemberTag", "CoinRecord", "PointRecord", "MemberCard", "MemberCardOrder",
    "Venue", "VenueType", "VenueTypeConfig", "VenuePriceRule",
    "Reservation",
    "Coach", "CoachSchedule", "CoachApplication",
    "CoachCourse", "CoachCourseSession", "CoachBooking",
    "Activity", "ActivityRegistration",
    "FoodCategory", "FoodItem", "FoodOrder", "FoodOrderItem", "FoodSpecGroup", "FoodSpecOption",  # 餐饮点单收银（Phase 1 重构）
    "CouponTemplate", "MemberCoupon", "CouponPack", "CouponPackItem", "CouponGiftCode",
    "ProductCategory", "Product", "ProductOrder",
    "RechargeOrder", "ConsumeRecord", "CoachSettlement", "FinanceStat", "RechargePackage",
    "MessageTemplate", "Message", "Announcement", "Banner",
    "UIIcon", "UITheme", "UIImage",
    "UIPageConfig", "UIBlockConfig", "UIMenuItem", "UIConfigVersion",
    "Team", "TeamMember",
    "GateCheckRecord", "PointRuleConfig", "Leaderboard",
    "MemberViolation", "MemberCouponIssuance",
    "ServiceReview", "ReviewPointConfig",
    "MemberInvitation",
    "MemberQrCode",
    "Feedback",
    "PrinterConfig",
]
