const app = getApp()
const api = require('../../utils/api')
const wxApi = require('../../utils/wx-api')

Page({
  data: {
    code: '',
    loading: true,
    submitting: false,
    loadError: '',
    claimSucceeded: false,
    claimedEndTime: '',
    validityText: '兑换后30天有效',
    gift: {
      code: '',
      name: '1小时场地免单券',
      description: '',
      type: 'hour_free',
      discount_value: 1,
      valid_days: 30,
      applicable_venue_names: [],
      status: 'available',
      used_by_me: false,
      phone_bound: false
    }
  },

  onLoad(options) {
    const code = this.resolveGiftCode(options || {})
    if (!code) {
      this.setData({
        loading: false,
        loadError: '礼品券参数无效，请重新扫描小程序码或联系赠礼好友。'
      })
      return
    }

    this.setData({
      code,
      gift: { ...this.data.gift, code }
    })
    this.initialize()
  },

  // 同时支持分享卡片 ?code=ABC123 和小程序码 scene=g%3DABC123 / scene=g=ABC123
  resolveGiftCode(options) {
    let value = options.code || ''
    if (!value && options.scene) {
      let scene = String(options.scene)
      try {
        scene = decodeURIComponent(scene)
      } catch (err) {
        console.warn('礼品券 scene 解码失败:', err)
      }
      const matched = scene.match(/(?:^|&)g=([A-Za-z0-9]+)(?:&|$)/)
      value = matched ? matched[1] : ''
    }

    const code = String(value).trim()
    return /^[A-Za-z0-9]+$/.test(code) ? code : ''
  },

  async initialize() {
    if (this._initializing) return
    this._initializing = true
    this.setData({ loading: true, loadError: '' })

    try {
      await this.ensureLogin()
      await this.loadGift()
    } catch (err) {
      console.error('加载礼品券失败:', err)
      this.setData({
        loadError: (err && err.message) || '礼品券加载失败，请稍后重试。'
      })
    } finally {
      this._initializing = false
      this.setData({ loading: false })
    }
  },

  // 复用会员微信登录接口；新微信首次登录时由后端自动注册会员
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

  async loadGift() {
    const res = await api.getGiftCoupon(this.data.code)
    const data = res.data || {}
    const validDays = Number(data.valid_days) || 30

    this.setData({
      gift: {
        code: data.code || this.data.code,
        name: data.name || '1小时场地免单券',
        description: data.description || '',
        type: data.type || 'hour_free',
        discount_value: data.discount_value === undefined ? 1 : data.discount_value,
        valid_days: validDays,
        applicable_venue_names: Array.isArray(data.applicable_venue_names) ? data.applicable_venue_names : [],
        status: data.status || 'available',
        used_by_me: data.used_by_me === true,
        phone_bound: data.phone_bound === true
      },
      claimSucceeded: false,
      claimedEndTime: '',
      validityText: `兑换后${validDays}天有效`,
      loadError: ''
    })
  },

  canClaim() {
    const { gift, loading, loadError } = this.data
    return !loading && !loadError && gift.status === 'available'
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
        gift: { ...this.data.gift, phone_bound: true }
      })
      await this.performClaim()
    } catch (err) {
      this.handleClaimError(err)
    } finally {
      this.setData({ submitting: false })
    }
  },

  async performClaim() {
    const res = await api.claimGiftCoupon(this.data.code)
    const data = res.data || {}
    const endTime = this.formatEndTime(data.end_time)
    const validDays = this.data.gift.valid_days

    this.setData({
      gift: {
        ...this.data.gift,
        status: 'used',
        used_by_me: true,
        phone_bound: true
      },
      claimSucceeded: true,
      claimedEndTime: endTime,
      validityText: endTime ? `有效期至 ${endTime}` : `兑换后${validDays}天有效`
    })

    wx.showToast({
      title: data.already_claimed ? '已领取' : '领取成功',
      icon: 'success'
    })
  },

  handleClaimError(err) {
    console.error('领取礼品券失败:', err)
    const responseData = err && err.data
    const errorData = responseData && responseData.data
    const errorCode = (errorData && errorData.error_code) || (responseData && responseData.error_code)
    const message = (err && err.message) || (responseData && responseData.message) || ''

    if (errorCode === 'PHONE_REQUIRED') {
      this.setData({
        gift: { ...this.data.gift, phone_bound: false }
      })
      wx.showToast({ title: '请先绑定手机号后再领取', icon: 'none' })
      return
    }

    // 领取接口与详情接口的状态保持一致，失败后立即禁用重复操作
    if (message.includes('已被领取')) {
      this.setData({
        gift: { ...this.data.gift, status: 'used', used_by_me: false },
        claimSucceeded: false
      })
    } else if (message.includes('已作废')) {
      this.setData({
        gift: { ...this.data.gift, status: 'disabled', used_by_me: false },
        claimSucceeded: false
      })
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
      title: this.data.gift.name || '好友赠礼',
      path: `/pages/campaign/gift?code=${this.data.code}`
    }
  }
})
