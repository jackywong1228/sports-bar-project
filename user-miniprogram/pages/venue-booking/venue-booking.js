const app = getApp()
const util = require('../../utils/util.js')
const api = require('../../utils/api.js')

// 场馆类型图标映射（英文key → 本地图片路径）
const SPORT_ICON_MAP = {
  tennis: '/assets/icons/sports/tennis.svg',
  pickleball: '/assets/icons/sports/pickleball.svg',
  squash: '/assets/icons/sports/squash.svg',
  golf: '/assets/icons/sports/golf.svg',
  'golf-vip': '/assets/icons/sports/golf.svg',
  golf_vip: '/assets/icons/sports/golf.svg',
  basketball: '/assets/icons/sports/basketball.svg',
  badminton: '/assets/icons/sports/badminton.svg',
}

Page({
  data: {
    venueTypes: [],
    currentTypeId: null,
    dates: [],
    selectedDate: '',
    calendarData: {
      venues: [],
      time_slots: []
    },
    selectedVenueId: null,
    selectedVenueName: '',
    selectedVenuePrice: 0,
    selectedSlots: [], // [{hour: 6}, {hour: 7}, ...]
    loading: true,
    submitting: false,
    calendarHeight: 800,
    scrollLeft: 0,
    // 会员权限相关（三级会员制）
    canBook: true,
    isMember: false,
    memberLevel: 'S',
    permissionReason: '',
    freeUsageInfo: null,  // SSS免费时长信息
    // 开业免单券预约权限
    couponRequired: false,
    couponTemplateIds: [],
    permissionCoupons: [],
    // 支付相关
    showPayModal: false,
    selectedPayType: 'coin',
    coinBalance: 0,
    estimatedPrice: 0,
    freeDeductTip: '',  // SSS部分免费时的抵扣提示
    // 优惠券相关
    availableCoupons: [],
    selectedCouponIndex: -1,
    couponDiscount: 0,
    actualPrice: 0
  },

  onLoad(options) {
    // 计算日历高度（18个时间段 * 80rpx）
    const systemInfo = wx.getSystemInfoSync()
    const calendarHeight = systemInfo.windowHeight - 280 // 减去顶部高度
    this.setData({ calendarHeight })

    this.initDates()

    console.log('[venue-booking] onLoad options:', JSON.stringify(options))

    if (options.type_id) {
      // 直接传入 type_id（正常路径）
      console.log('[venue-booking] using type_id:', options.type_id)
      this.loadVenueTypes(options.type_id).then(() => {
        this.checkMemberPermission()
      })
    } else if (options.id) {
      // 传入 venue_id（兼容旧路径）→ 先查场馆获取 type_id
      this.loadVenueTypeFromVenueId(options.id)
    } else {
      this.loadVenueTypes().then(() => {
        this.checkMemberPermission()
      })
    }
  },

  onShow() {
    if (this.data.currentTypeId) {
      this.loadCalendarData()
    }
    this.checkMemberPermission()
    this.loadCoinBalance()
  },

  // 加载金币余额
  async loadCoinBalance() {
    try {
      const res = await app.request({ url: '/member/profile' })
      if (res.data) {
        this.setData({ coinBalance: parseFloat(res.data.coin_balance || 0) })
      }
    } catch (err) {
      console.error('加载余额失败:', err)
    }
  },

  // 检查会员预约权限（三级会员制 + 开业免单券）
  async checkMemberPermission() {
    const legacyMap = { GUEST: 'S', TRIAL: 'S', MEMBER: 'SS' }

    try {
      const res = await api.checkBookingPermission({
        venue_type_id: this.data.currentTypeId || 1,
        booking_date: this.data.selectedDate
      })
      if (res.code === 200) {
        const data = res.data || {}
        const levelCode = data.level_code || app.globalData.memberLevel || 'S'
        const mappedLevel = legacyMap[levelCode] || levelCode
        const isMember = (mappedLevel === 'SS' || mappedLevel === 'SSS')
        const couponRequired = data.coupon_required === true
        const permissionCoupons = Array.isArray(data.available_coupons) ? data.available_coupons : []
        const couponTemplateIds = (Array.isArray(data.coupon_template_ids) ? data.coupon_template_ids : [])
          .map(id => Number(id))
          .filter(id => id > 0)
        const requiredCoupons = couponRequired
          ? this.getRequiredCoupons(permissionCoupons, couponTemplateIds)
          : []

        this.setData({
          canBook: data.can_book !== false,
          isMember: isMember,
          memberLevel: mappedLevel,
          permissionReason: data.reason || '',
          freeUsageInfo: data.free_usage_info || null,
          couponRequired,
          couponTemplateIds,
          permissionCoupons,
          availableCoupons: requiredCoupons,
          selectedCouponIndex: requiredCoupons.length > 0 ? 0 : -1,
          couponDiscount: 0
        })

        if (couponRequired) {
          this.applyCouponBookingRange(data.booking_range)
        }

        if (couponRequired) {
          // 记录用户曾持活动券：券核销后再次检查权限时，不再弹开通会员引导
          this._hadCampaignCoupon = true
        }

        if (!data.can_book) {
          if (couponRequired) {
            this.showCouponRequiredTip(data.reason)
          } else if (this._hadCampaignCoupon) {
            this.showCouponUsedTip()
          } else {
            this.showBookingTip(mappedLevel, data.reason)
          }
        }
      }
    } catch (err) {
      console.error('检查预约权限失败:', err)
      const couponRequired = this.data.couponRequired
      this.setData({
        canBook: couponRequired ? this.data.canBook : app.checkCanBook(),
        isMember: app.globalData.isMember,
        memberLevel: app.globalData.memberLevel
      })
      if (!couponRequired && !app.globalData.isMember && !this._hadCampaignCoupon) {
        this.showBookingTip(app.globalData.memberLevel, '')
      }
    }
  },

  // 有模板ID时优先精确匹配；旧响应未返回券模板ID时，沿用权限接口已筛选的列表
  getRequiredCoupons(coupons, templateIds = this.data.couponTemplateIds) {
    const list = Array.isArray(coupons) ? coupons : []
    if (!templateIds || templateIds.length === 0) return list

    const withTemplateId = list.filter(c => c.template_id !== undefined && c.template_id !== null)
    if (withTemplateId.length === 0) return list

    return withTemplateId.filter(c => templateIds.indexOf(Number(c.template_id)) > -1)
  },

  // S级持开业券时，可约日期严格使用权限接口返回的 booking_range（通常仅当天）
  applyCouponBookingRange(range) {
    if (!range || !range.min_date || !range.max_date) return

    const parseDate = (value) => {
      const parts = String(value).split('-').map(Number)
      if (parts.length !== 3 || parts.some(part => !part)) return null
      return new Date(parts[0], parts[1] - 1, parts[2])
    }
    const start = parseDate(range.min_date)
    const end = parseDate(range.max_date)
    if (!start || !end || start > end) return

    const dates = []
    const weekDays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
    const todayText = util.formatDate(new Date(), 'YYYY-MM-DD')
    const cursor = new Date(start.getTime())
    while (cursor <= end && dates.length < 31) {
      const dateText = util.formatDate(cursor, 'YYYY-MM-DD')
      dates.push({
        date: dateText,
        day: cursor.getDate(),
        weekDay: dateText === todayText ? '今天' : weekDays[cursor.getDay()]
      })
      cursor.setDate(cursor.getDate() + 1)
    }
    if (dates.length === 0) return

    const selectedDate = dates.some(item => item.date === this.data.selectedDate)
      ? this.data.selectedDate
      : dates[0].date
    const dateChanged = selectedDate !== this.data.selectedDate
    const updates = { dates, selectedDate }
    if (dateChanged) {
      Object.assign(updates, {
        selectedSlots: [],
        selectedVenueId: null,
        selectedVenueName: '',
        selectedVenuePrice: 0
      })
    }
    this.setData(updates)

    if (dateChanged && this.data.currentTypeId) {
      this.loadCalendarData()
    }
  },

  showCouponRequiredTip(reason) {
    const defaultContent = '本活动订单需使用1小时场地免单券，请先回开业活动页领券。'
    // 即使后端沿用旧的S级 reason，也不能在活动订单中再弹出开通会员引导
    const content = reason && !/开通|升级会员|SS会员|SSS会员/.test(reason) ? reason : defaultContent
    wx.showModal({
      title: '预约提示',
      content,
      confirmText: '去领券',
      cancelText: '知道了',
      success: (res) => {
        if (res.confirm) this.goToCampaign()
      }
    })
  },

  // 活动券已核销后的提示（预约成功后回页面再次检查权限时触发）
  showCouponUsedTip() {
    wx.showModal({
      title: '预约提示',
      content: '您的1小时场地免单券已使用，可在「我的订单」中查看预约详情。如需继续预约，可开通会员或联系场馆工作人员。',
      confirmText: '查看订单',
      cancelText: '知道了',
      success: (res) => {
        if (res.confirm) {
          wx.navigateTo({ url: '/pages/orders/orders?type=venue' })
        }
      }
    })
  },

  goToCampaign() {
    const templateId = this.data.couponTemplateIds[0]
    if (!templateId) {
      wx.showToast({ title: '请先回开业活动页领取免单券', icon: 'none' })
      return
    }
    wx.navigateTo({ url: `/pages/campaign/campaign?id=${templateId}` })
  },

  // 显示预约权限提示（根据等级差异化）
  showBookingTip(level, reason) {
    let content = reason || ''
    if (level === 'S') {
      content = '当前为S级会员，无法预约场馆。\n开通SS会员可预约当天场馆，SSS会员可提前3天预约。'
    } else if (level === 'SS' && !content) {
      content = 'SS级会员仅可预约当天场馆。如需提前预约，请升级为SSS会员。'
    }

    wx.showModal({
      title: '预约提示',
      content: content,
      confirmText: '查看会员',
      cancelText: '知道了',
      success: (res) => {
        if (res.confirm) {
          wx.navigateTo({ url: '/pages/member/member' })
        }
      }
    })
  },

  // 初始化日期列表（根据会员等级限制天数）
  initDates() {
    const dates = []
    const weekDays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
    const today = new Date()
    const level = app.globalData.memberLevel || 'S'

    // SS仅当天, SSS提前3天, 默认7天
    let maxDays = 7
    if (level === 'SS') maxDays = 1
    else if (level === 'SSS') maxDays = 4  // 今天 + 3天

    for (let i = 0; i < maxDays; i++) {
      const date = new Date(today)
      date.setDate(today.getDate() + i)
      dates.push({
        date: util.formatDate(date, 'YYYY-MM-DD'),
        day: date.getDate(),
        weekDay: i === 0 ? '今天' : weekDays[date.getDay()]
      })
    }

    this.setData({
      dates,
      selectedDate: dates[0].date
    })
  },

  // 通过 venue_id 查询其 type_id（兼容旧路径）
  async loadVenueTypeFromVenueId(venueId) {
    try {
      const res = await app.request({ url: `/member/venues/${venueId}` })
      const typeId = res.data && res.data.type_id ? res.data.type_id : null
      await this.loadVenueTypes(typeId)
      this.checkMemberPermission()
    } catch (err) {
      console.error('查询场馆类型失败:', err)
      await this.loadVenueTypes()
      this.checkMemberPermission()
    }
  },

  // 加载场馆类型
  async loadVenueTypes(defaultTypeId) {
    try {
      const res = await app.request({
        url: '/member/venue-types'
      })

      const types = (res.data || []).map(type => ({
        ...type,
        iconPath: SPORT_ICON_MAP[(type.icon || '').toLowerCase()] || SPORT_ICON_MAP.basketball
      }))
      if (types.length > 0) {
        const typeId = defaultTypeId ? parseInt(defaultTypeId) : types[0].id
        this.setData({
          venueTypes: types,
          currentTypeId: typeId
        })
        this.loadCalendarData()
      } else {
        this.setData({
          venueTypes: [],
          loading: false
        })
      }
    } catch (err) {
      console.error('加载场馆类型失败:', err)
      this.setData({ loading: false })
    }
  },

  // 加载日历数据
  async loadCalendarData() {
    this.setData({ loading: true })

    try {
      const res = await app.request({
        url: `/member/venue-calendar?type_id=${this.data.currentTypeId}&date=${this.data.selectedDate}`
      })

      this.setData({
        calendarData: res.data || { venues: [], time_slots: [] },
        loading: false
      })
    } catch (err) {
      console.error('加载日历数据失败:', err)
      this.setData({
        calendarData: { venues: [], time_slots: [] },
        loading: false
      })
    }
  },

  // 选择场馆类型
  selectType(e) {
    const typeId = e.currentTarget.dataset.id
    if (typeId === this.data.currentTypeId) return

    this.setData({
      currentTypeId: typeId,
      selectedSlots: [],
      selectedVenueId: null,
      selectedVenueName: '',
      selectedVenuePrice: 0
    })
    this.loadCalendarData()
    // 活动券可能按场馆类型限定适用范围，切换类型后重新获取权限与可用券
    this.checkMemberPermission()
  },

  // 选择日期
  selectDate(e) {
    const date = e.currentTarget.dataset.date
    if (date === this.data.selectedDate) return

    this.setData({
      selectedDate: date,
      selectedSlots: [],
      selectedVenueId: null,
      selectedVenueName: '',
      selectedVenuePrice: 0
    })
    this.loadCalendarData()
  },

  // 选择时间段
  selectSlot(e) {
    const { venueId, venueName, venuePrice, hour } = e.currentTarget.dataset

    // 找到对应场馆和时段的状态
    const venue = this.data.calendarData.venues.find(v => v.id === venueId)
    if (!venue) return

    const slot = venue.slots.find(s => s.hour === hour)
    if (slot.status === 'closed') {
      wx.showToast({
        title: '非营业时段',
        icon: 'none'
      })
      return
    }
    if (slot.status === 'past') {
      wx.showToast({
        title: '该时段已过期',
        icon: 'none'
      })
      return
    }
    if (slot.status === 'reserved') {
      wx.showToast({
        title: '该时段已被预约',
        icon: 'none'
      })
      return
    }

    let { selectedSlots, selectedVenueId } = this.data

    // 如果选择了不同的场馆，清空已选时段
    if (selectedVenueId && selectedVenueId !== venueId) {
      selectedSlots = []
    }

    // 检查是否已选中
    const index = selectedSlots.findIndex(s => s.hour === hour)

    if (index > -1) {
      // 取消选中
      selectedSlots.splice(index, 1)
    } else {
      // 选中 - 检查是否连续
      if (selectedSlots.length > 0) {
        const hours = selectedSlots.map(s => s.hour).sort((a, b) => a - b)
        const minHour = hours[0]
        const maxHour = hours[hours.length - 1]

        // 只允许选择连续的时段
        if (hour !== minHour - 1 && hour !== maxHour + 1) {
          wx.showToast({
            title: '请选择连续的时段',
            icon: 'none'
          })
          return
        }
      }
      selectedSlots.push({ hour })
    }

    // 按时间排序
    selectedSlots.sort((a, b) => a.hour - b.hour)

    this.setData({
      selectedSlots,
      selectedVenueId: selectedSlots.length > 0 ? venueId : null,
      selectedVenueName: selectedSlots.length > 0 ? venueName : '',
      selectedVenuePrice: selectedSlots.length > 0 ? venuePrice : 0
    })
  },

  // 同步滚动
  onCalendarScroll(e) {
    this.setData({
      scrollLeft: e.detail.scrollLeft
    })
  },

  // 跳转会员中心
  goToMember() {
    wx.navigateTo({
      url: '/pages/member/member'
    })
  },

  // 提交预约 — 弹出支付选择
  submitBooking() {
    if (this.data.selectedSlots.length === 0) {
      wx.showToast({ title: '请选择时间段', icon: 'none' })
      return
    }

    if (!this.data.canBook) {
      if (this.data.couponRequired) {
        this.showCouponRequiredTip(this.data.permissionReason)
      } else {
        this.showBookingTip(this.data.memberLevel, this.data.permissionReason)
      }
      return
    }

    // 计算预估价格
    const estimatedPrice = this.data.selectedVenuePrice * this.data.selectedSlots.length

    // SSS免费时长：仅当免费分钟数完全覆盖预约时长（全免）时才直接提交；
    // 部分免费或免费已用完 → 弹出支付方式选择（金币/微信），应付为抵扣后的部分
    const freeInfo = this.data.freeUsageInfo
    const bookedMinutes = this.data.selectedSlots.length * 60
    const isSSS = this.data.memberLevel === 'SSS'
    const freeMinutes = Math.min(
      (isSSS && freeInfo && freeInfo.remaining_free_minutes) || 0,
      bookedMinutes
    )
    const isFullyFree = freeMinutes >= bookedMinutes

    // 活动订单即使场地标价免费，也必须进入用券流程，不能绕过 coupon_id
    if (!this.data.couponRequired && (estimatedPrice <= 0 || isFullyFree)) {
      this.doSubmit('coin')
      return
    }

    // 部分免费：按付费分钟比例折算预估应付（与后端 sss_discount 口径一致，最终以后端计算为准）
    let actualEstimated = estimatedPrice
    let freeDeductTip = ''
    if (freeMinutes > 0) {
      const paidMinutes = bookedMinutes - freeMinutes
      actualEstimated = Math.round(estimatedPrice * (paidMinutes / bookedMinutes) * 100) / 100
      freeDeductTip = `已抵扣 SSS 免费时长 ${freeMinutes} 分钟，应付为超出部分`
    }

    if (this.data.couponRequired) {
      const requiredCoupons = this.getRequiredCoupons(this.data.permissionCoupons)
      if (requiredCoupons.length === 0) {
        this.setData({ availableCoupons: [], selectedCouponIndex: -1 })
        this.showCouponRequiredTip('暂无可用开业免单券，请先回活动页领券。')
        return
      }

      this.setData({
        estimatedPrice: actualEstimated,
        actualPrice: actualEstimated,
        freeDeductTip,
        selectedPayType: 'coin',
        availableCoupons: requiredCoupons,
        selectedCouponIndex: 0,
        couponDiscount: 0,
        showPayModal: true
      }, () => {
        // 第一张可用券自动选中，沿用现有 hour_free 比例抵扣逻辑计算补差金额
        this.applyCouponAtIndex(0)
      })
      return
    }

    // 加载优惠券并弹出支付弹窗
    this.loadAvailableCoupons(actualEstimated)
    this.setData({
      estimatedPrice: actualEstimated,
      actualPrice: actualEstimated,
      freeDeductTip,
      selectedPayType: 'coin',
      selectedCouponIndex: -1,
      couponDiscount: 0,
      showPayModal: true
    })
  },

  // 选择支付方式
  selectPayType(e) {
    // 免单（优惠券已覆盖全价）时禁止选择支付方式
    if (this.data.actualPrice === 0) return
    const type = e.currentTarget.dataset.type
    // 点击已选项 → 取消选中
    if (this.data.selectedPayType === type) {
      this.setData({ selectedPayType: '' })
    } else {
      this.setData({ selectedPayType: type })
    }
  },

  // 阻止事件冒泡（空操作）
  noop() {},

  // 关闭支付弹窗
  closePayModal() {
    this.setData({ showPayModal: false })
  },

  // 加载可用优惠券
  async loadAvailableCoupons(totalPrice) {
    try {
      const res = await api.getMyCoupons('unused', 'venue')
      const coupons = (res.data || []).filter(c => {
        if (c.type === 'experience') return false
        if (c.min_amount && c.min_amount > totalPrice) return false
        // 严格过滤：只允许 venue 和 all 类型的券用于场馆预约
        if (c.applicable_type && c.applicable_type !== 'venue' && c.applicable_type !== 'all') return false
        return true
      })
      this.setData({ availableCoupons: coupons })
    } catch (err) {
      console.error('加载优惠券失败:', err)
      this.setData({ availableCoupons: [] })
    }
  },

  // 选择/取消优惠券
  selectCoupon(e) {
    const index = e.currentTarget.dataset.index
    const { availableCoupons, selectedCouponIndex, estimatedPrice } = this.data

    if (index === selectedCouponIndex) {
      if (this.data.couponRequired) {
        wx.showToast({ title: '本券订单需使用免单券', icon: 'none' })
        return
      }
      // 普通订单可取消选中 → 恢复默认金币支付
      this.setData({
        selectedCouponIndex: -1,
        couponDiscount: 0,
        actualPrice: estimatedPrice,
        selectedPayType: 'coin'
      })
      return
    }

    if (!availableCoupons[index]) return
    this.applyCouponAtIndex(index)
  },

  // 计算券抵扣；保留现有 hour_free 按预约时长比例抵扣的口径
  applyCouponAtIndex(index) {
    const { availableCoupons, estimatedPrice, selectedSlots } = this.data
    const coupon = availableCoupons[index]
    if (!coupon) return

    let discount = 0
    const bookedHours = selectedSlots.length || 1
    if (coupon.type === 'cash') {
      discount = Math.min(coupon.discount_value || 0, estimatedPrice)
    } else if (coupon.type === 'gift') {
      discount = estimatedPrice
    } else if (coupon.type === 'hour_free') {
      const freeHours = parseFloat(coupon.discount_value || 0)
      if (bookedHours <= freeHours) {
        discount = estimatedPrice
      } else {
        discount = Math.round(estimatedPrice * (freeHours / bookedHours) * 100) / 100
      }
    }
    const newActual = Math.max(0, estimatedPrice - discount)
    this.setData({
      selectedCouponIndex: index,
      couponDiscount: discount,
      actualPrice: newActual,
      // 优惠券覆盖全价时清除支付方式选中；否则保持当前或默认金币
      selectedPayType: newActual === 0 ? '' : (this.data.selectedPayType || 'coin')
    })
  },

  // 确认支付方式后提交
  confirmPay() {
    const { actualPrice, selectedPayType, couponRequired, availableCoupons, selectedCouponIndex } = this.data
    if (couponRequired && !availableCoupons[selectedCouponIndex]) {
      wx.showToast({ title: '本券订单需使用免单券', icon: 'none' })
      return
    }
    // 需付款但未选支付方式 → 拦截
    if (actualPrice > 0 && !selectedPayType) {
      wx.showToast({ title: '请选择支付方式', icon: 'none' })
      return
    }
    this.setData({ showPayModal: false })
    // 免单时 pay_type 兜底传 coin（后端 actualPrice=0 会跳过余额校验）
    this.doSubmit(selectedPayType || 'coin')
  },

  // 实际提交预约
  async doSubmit(payType) {
    if (this.data.submitting) return
    const { availableCoupons, selectedCouponIndex } = this.data
    const selectedCoupon = selectedCouponIndex >= 0 ? availableCoupons[selectedCouponIndex] : null
    if (this.data.couponRequired && !selectedCoupon) {
      wx.showToast({ title: '本券订单需使用免单券', icon: 'none' })
      return
    }
    this.setData({ submitting: true })

    try {
      const slots = this.data.selectedSlots
      const startHour = slots[0].hour
      const endHour = slots[slots.length - 1].hour + 1

      // 获取选中的优惠券ID
      const couponId = selectedCoupon ? selectedCoupon.id : null

      const res = await app.request({
        url: '/member/reservations',
        method: 'POST',
        data: {
          venue_id: this.data.selectedVenueId,
          reservation_date: this.data.selectedDate,
          start_time: `${String(startHour).padStart(2, '0')}:00`,
          end_time: `${String(endHour).padStart(2, '0')}:00`,
          duration: this.data.selectedSlots.length * 60,
          pay_type: payType,
          coupon_id: couponId
        }
      })

      const data = res.data || {}

      // 微信支付：拉起支付
      if (data.pay_params) {
        this.handleWechatPay(data)
        return
      }

      // 金币支付或免费：直接成功
      wx.showToast({ title: '预约成功', icon: 'success' })
      this.resetAndRefresh()

    } catch (err) {
      console.error('预约失败:', err)
      wx.showToast({ title: err.message || '预约失败', icon: 'none' })
    } finally {
      this.setData({ submitting: false })
    }
  },

  // 处理微信支付
  handleWechatPay(data) {
    const { reservation_id, pay_params } = data

    wx.requestPayment({
      ...pay_params,
      success: () => {
        wx.showLoading({ title: '支付确认中...' })
        this.pollPaymentStatus(reservation_id, 0)
      },
      fail: (err) => {
        this.setData({ submitting: false })
        if (err.errMsg && err.errMsg.includes('cancel')) {
          wx.showToast({ title: '已取消支付', icon: 'none' })
        } else {
          wx.showToast({ title: '支付失败', icon: 'none' })
        }
      }
    })
  },

  // 轮询支付状态
  async pollPaymentStatus(reservationId, attempt) {
    if (attempt >= 10) {
      wx.hideLoading()
      this.setData({ submitting: false })
      wx.showToast({ title: '支付处理中，请稍后查看', icon: 'none' })
      this.resetAndRefresh()
      return
    }

    try {
      const res = await app.request({
        url: `/member/reservations/${reservationId}/pay-status`
      })

      if (res.data && res.data.status === 'pending') {
        wx.hideLoading()
        this.setData({ submitting: false })
        wx.showToast({ title: '预约成功', icon: 'success' })
        this.resetAndRefresh()
        return
      }
    } catch (err) {
      console.error('查询支付状态失败:', err)
    }

    // 1秒后重试
    setTimeout(() => {
      this.pollPaymentStatus(reservationId, attempt + 1)
    }, 1000)
  },

  // 重置选择并刷新数据
  resetAndRefresh() {
    this.setData({
      selectedSlots: [],
      selectedVenueId: null,
      selectedVenueName: '',
      selectedVenuePrice: 0
    })
    this.loadCoinBalance()
    // 券核销后重新拉取权限，避免继续使用已消耗的免单券
    this.checkMemberPermission()
    setTimeout(() => {
      this.loadCalendarData()
    }, 1000)
  }
})
