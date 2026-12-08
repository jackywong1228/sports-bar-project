const app = getApp()
const api = require('../../utils/api')
const wxApi = require('../../utils/wx-api')

Page({
  data: {
    templateId: null,
    loading: true,
    submitting: false,
    loadError: '',
    soldOut: false,
    claimedEndTime: '',
    claimedValidityText: '领取后30天内有效',
    campaign: {
      id: null,
      name: '1小时场地免单券',
      description: '新客户专享开业体验礼遇，授权微信并绑定手机号即可领取。',
      type: 'hour_free',
      discount_value: 1,
      valid_days: 30,
      total_count: 0,
      issued_count: 0,
      remaining: 0,
      per_limit: 1,
      claim_open: false,
      applicable_venue_names: [],
      phone_bound: false,
      claimed: false,
      my_coupon_id: null,
      level_code: 'S'
    }
  },

  onLoad(options) {
    const templateId = this.resolveTemplateId(options || {})
    if (!templateId) {
      this.setData({
        loading: false,
        loadError: '活动参数无效，请重新扫描小程序码或联系客服。'
      })
      return
    }

    this.setData({ templateId })
    this.initialize()
  },

  // 同时支持分享卡片 ?id=123 和小程序码 scene=t%3D123 / scene=t=123
  resolveTemplateId(options) {
    let value = options.id || ''
    if (!value && options.scene) {
      let scene = String(options.scene)
      try {
        scene = decodeURIComponent(scene)
      } catch (err) {
        console.warn('活动 scene 解码失败:', err)
      }
      const matched = scene.match(/(?:^|&)t=(\d+)(?:&|$)/)
      value = matched ? matched[1] : ''
    }

    const templateId = parseInt(value, 10)
    return templateId > 0 ? templateId : null
  },

  async initialize() {
    if (this._initializing) return
    this._initializing = true
    this.setData({ loading: true, loadError: '' })

    try {
      await this.ensureLogin()
      await this.loadCampaign()
    } catch (err) {
      console.error('加载开业活动失败:', err)
      this.setData({
        loadError: (err && err.message) || '活动加载失败，请稍后重试。'
      })
    } finally {
      this._initializing = false
      this.setData({ loading: false })
    }
  },

  // 复用会员微信登录接口；后端会在新微信首次登录时自动注册 S 级会员
  async ensureLogin() {
    const cachedToken = app.globalData.token || wx.getStorageSync('token')
    if (cachedToken) {
      app.globalData.token = cachedToken
      return
    }

    const loginRes = await wxApi.login()
    if (!loginRes.code) throw new Error('微信登录失败，请重试。')

    const res = await api.wxLogin(loginRes.code, {})
    const data = res.data || {}
    if (!data.access_token) throw new Error('登录响应无效，请重试。')

    wx.setStorageSync('token', data.access_token)
    app.globalData.token = data.access_token
    app.globalData.memberInfo = data.member_info || null

    if (data.openid) {
      wx.setStorageSync('openid', data.openid)
      app.globalData.openid = data.openid
    }

    const memberInfo = data.member_info || {}
    const levelCode = memberInfo.level_code || memberInfo.member_level || 'S'
    app.setMemberTheme(levelCode)
  },

  async loadCampaign() {
    const res = await api.getCouponCampaign(this.data.templateId)
    const data = res.data || {}
    const validDays = Number(data.valid_days) || 30
    const totalCount = Number(data.total_count) || 0
    const issuedCount = Number(data.issued_count) || 0
    const claimed = data.claimed === true
    const claimedEndTime = claimed ? this.data.claimedEndTime : ''

    this.setData({
      campaign: {
        id: data.id || this.data.templateId,
        name: data.name || '1小时场地免单券',
        description: data.description || '新客户专享开业体验礼遇，授权微信并绑定手机号即可领取。',
        type: data.type || 'hour_free',
        discount_value: data.discount_value === undefined ? 1 : data.discount_value,
        valid_days: validDays,
        total_count: totalCount,
        issued_count: issuedCount,
        remaining: Number(data.remaining) || 0,
        per_limit: Number(data.per_limit) || 1,
        claim_open: data.claim_open === true,
        applicable_venue_names: Array.isArray(data.applicable_venue_names) ? data.applicable_venue_names : [],
        phone_bound: data.phone_bound === true,
        claimed,
        my_coupon_id: data.my_coupon_id || null,
        level_code: data.level_code || 'S'
      },
      // 契约约定 remaining=0 表示不限量，因此限量券是否领完按发放数判断
      soldOut: totalCount > 0 && issuedCount >= totalCount,
      claimedEndTime,
      claimedValidityText: claimed
        ? (claimedEndTime ? `有效期至 ${claimedEndTime}` : `领取后${validDays}天内有效`)
        : `领取后${validDays}天内有效`,
      loadError: ''
    })

    if (claimed && data.my_coupon_id && !claimedEndTime) {
      this.loadClaimedCouponValidity(data.my_coupon_id, validDays)
    }
  },

  // 活动详情不含已领券 end_time，用现有券列表补齐准确到期时间
  async loadClaimedCouponValidity(couponId, validDays) {
    try {
      const res = await api.getMyCoupons()
      const coupon = (res.data || []).find(item => Number(item.id) === Number(couponId))
      if (!coupon || !coupon.end_time) return
      if (Number(this.data.campaign.my_coupon_id) !== Number(couponId)) return

      const endTime = this.formatEndTime(coupon.end_time)
      this.setData({
        claimedEndTime: endTime,
        claimedValidityText: endTime ? `有效期至 ${endTime}` : `领取后${validDays}天内有效`
      })
    } catch (err) {
      console.warn('已领券有效期加载失败，使用活动有效天数展示:', err)
    }
  },

  canClaim() {
    const { campaign, soldOut, loading, loadError } = this.data
    return !loading && !loadError && !soldOut && campaign.claim_open && !campaign.claimed
  },

  async onClaim() {
    if (this.data.submitting || !this.canClaim()) return
    this.setData({ submitting: true })

    try {
      await this.performClaim()
    } catch (err) {
      this.handleClaimError(err)
    } finally {
      this.setData({ submitting: false })
    }
  },

  async onGetPhoneNumber(e) {
    if (this.data.submitting || !this.canClaim()) return
    const phoneCode = e.detail && e.detail.code
    if (!phoneCode) {
      wx.showToast({ title: '需要授权手机号才能领取', icon: 'none' })
      return
    }

    this.setData({ submitting: true })
    try {
      const phoneRes = await api.getPhoneNumber(phoneCode)
      if (app.globalData.memberInfo && phoneRes.data && phoneRes.data.phone) {
        app.globalData.memberInfo.phone = phoneRes.data.phone
      }
      this.setData({
        campaign: { ...this.data.campaign, phone_bound: true }
      })
      await this.performClaim()
    } catch (err) {
      this.handleClaimError(err)
    } finally {
      this.setData({ submitting: false })
    }
  },

  async performClaim() {
    const res = await api.claimCoupon(this.data.templateId)
    const data = res.data || {}
    const endTime = this.formatEndTime(data.end_time)
    const validDays = this.data.campaign.valid_days

    this.setData({
      campaign: {
        ...this.data.campaign,
        claimed: true,
        phone_bound: true,
        my_coupon_id: data.coupon_id || this.data.campaign.my_coupon_id
      },
      claimedEndTime: endTime,
      claimedValidityText: endTime ? `有效期至 ${endTime}` : `领取后${validDays}天内有效`
    })

    wx.showToast({
      title: data.already_claimed ? '已领取' : '领取成功',
      icon: 'success'
    })
  },

  handleClaimError(err) {
    console.error('领取开业券失败:', err)
    const responseData = err && err.data
    const errorData = responseData && responseData.data
    const errorCode = (errorData && errorData.error_code) || (responseData && responseData.error_code)

    if (errorCode === 'PHONE_REQUIRED') {
      this.setData({
        campaign: { ...this.data.campaign, phone_bound: false }
      })
      wx.showToast({ title: '请先绑定手机号后再领取', icon: 'none' })
    }
  },

  formatEndTime(value) {
    if (!value) return ''
    return String(value)
      .replace('T', ' ')
      .replace(/\.\d+/, '')
      .replace(/(Z|[+-]\d{2}:?\d{2})$/, '')
      .slice(0, 16)
  },

  retryLoad() {
    this.initialize()
  },

  goBooking() {
    wx.switchTab({ url: '/pages/venue/venue' })
  },

  onShareAppMessage() {
    return {
      title: this.data.campaign.name || '1小时场地免单券',
      path: `/pages/campaign/campaign?id=${this.data.templateId}`
    }
  }
})
