from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # 数据库配置
    DATABASE_URL: str = "mysql+pymysql://root:123456@localhost:3306/sports_bar"

    # JWT 配置
    SECRET_KEY: str = "your-secret-key-here-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24小时

    # 应用配置
    APP_NAME: str = "场馆体育社交管理系统"
    DEBUG: bool = False  # 生产环境默认关闭调试模式
    API_V1_PREFIX: str = "/api/v1"
    # 礼品券管理白名单，多个管理员用户名以英文逗号分隔
    GIFT_ADMIN_USERNAMES: str = "admin"

    # 微信小程序配置（用户端）
    WECHAT_APP_ID: str = ""  # 小程序AppID
    WECHAT_APP_SECRET: str = ""  # 小程序AppSecret

    # 微信小程序配置（教练端）
    WECHAT_COACH_APP_ID: str = ""  # 教练端小程序AppID
    WECHAT_COACH_APP_SECRET: str = ""  # 教练端小程序AppSecret

    # 微信支付配置
    WECHAT_MCH_ID: str = ""  # 商户号
    WECHAT_API_KEY: str = ""  # APIv3密钥
    WECHAT_SERIAL_NO: str = ""  # 商户证书序列号（用于请求签名）
    WECHAT_PRIVATE_KEY_PATH: str = "certs/apiclient_key.pem"  # 商户私钥路径
    WECHAT_NOTIFY_URL: str = ""  # 支付回调地址
    # 微信支付公钥（用于验证微信回调签名）
    WECHAT_PAY_PUBLIC_KEY_ID: str = ""  # 微信支付公钥ID
    WECHAT_PAY_PUBLIC_KEY_PATH: str = "certs/wechatpay_public_key.pem"  # 微信支付公钥路径

    # 微信支付 V2（付款码支付 micropay，收银台扫顾客付款码扣款用；仅 V2 接口，XML+MD5 签名）
    WECHAT_PAY_V2_KEY: str = ""  # 商户平台 账户中心→API安全 设置的 APIv2 密钥（32位），空则付款码收款不可用
    WECHAT_APICLIENT_CERT_PATH: str = "certs/apiclient_cert.pem"  # 商户 API 证书（V2 撤销接口 reverse 需双向 TLS）

    # 订阅消息模板ID
    WECHAT_TEMPLATE_RESERVATION_SUCCESS: str = ""  # 预约成功通知
    WECHAT_TEMPLATE_RESERVATION_CANCEL: str = ""  # 预约取消通知
    WECHAT_TEMPLATE_ACTIVITY_REMIND: str = ""  # 活动提醒通知
    WECHAT_TEMPLATE_ORDER_STATUS: str = ""  # 订单状态通知
    WECHAT_TEMPLATE_MEMBER_EXPIRE: str = ""  # 会员到期提醒
    WECHAT_TEMPLATE_COUPON_RECEIVED: str = ""  # 优惠券到账通知

    # 静态文件基础URL（用于图片等资源的完整URL拼接）
    STATIC_BASE_URL: str = ""  # 生产环境设为 https://yunlifang.cloud

    # 服务间内部接口共享密钥（供 wechat-bot 等受信任后端调用 /api/v1/internal/*）
    INTERNAL_SERVICE_TOKEN: str = ""

    # 文件上传配置
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB

    # 云打印机配置（餐饮点单收银 Phase 5，账号级凭据；设备 SN/KEY 存 printer_config 表）
    FEIE_USER: str = ""       # 飞鹅开放平台账号 USER
    FEIE_UKEY: str = ""       # 飞鹅开放平台 UKEY
    YLY_CLIENT_ID: str = ""       # 易联云 client_id
    YLY_CLIENT_SECRET: str = ""   # 易联云 client_secret
    PRINTER_ENABLED: bool = True     # 硬件未到货可全局关闭打印
    PRINTER_HTTP_TIMEOUT: int = 5    # 调用厂商 API 的超时（秒）

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
