const app = getApp()
const api = require('../../utils/api')

Page({
  data: {
    coupons: [],
    giftCodes: [],
    loading: true,
    revokingId: null,
    activeTab: 'unused' // unused / used / expired / gift
  },

  onLoad() {
    this.loadCoupons()
  },

  onShow() {
    this.loadCoupons()
  },

  // 切换 tab
  onTabChange(e) {
    this.setData({ activeTab: e.currentTarget.dataset.tab })
    this.loadCoupons()
  },

  async loadCoupons() {
    if (this.data.activeTab === 'gift') {
      await this.loadGiftCodes()
      return
    }

    this.setData({ loading: true })
    try {
      const res = await app.request({ url: '/member/coupons' })
      const now = new Date().getTime()
      const list = (res.data || []).map(item => {
        // 计算是否过期
        const endTime = item.end_time ? new Date(item.end_time.replace(/-/g, '/')).getTime() : 0
        const isExpired = item.status === 'expired' || (endTime > 0 && endTime < now)
        const isUsed = item.status === 'used'

        // 计算显示状态
        let displayStatus = 'unused'
        if (isUsed) displayStatus = 'used'
        else if (isExpired) displayStatus = 'expired'

        // 格式化到期时间
        let expireText = ''
        if (item.end_time) {
          const endDate = item.end_time.substring(0, 10)
          const today = new Date().toISOString().substring(0, 10)
          if (endDate === today) {
            expireText = '今日 ' + item.end_time.substring(11, 16) + ' 到期'
          } else {
            expireText = endDate + ' 到期'
          }
        }

        // 左侧显示内容（根据类型）
        let leftLabel = ''
        let leftValue = ''
        if (item.type === 'gift') {
          leftLabel = '赠品'
          leftValue = '免费'
        } else if (item.type === 'hour_free') {
          leftLabel = '时长券'
          leftValue = (item.discount_value || 1) + 'h'
        } else if (item.type === 'cash') {
          leftLabel = '代金券'
          leftValue = '¥' + (item.discount_value || 0)
        } else if (item.type === 'discount') {
          leftLabel = '折扣券'
          leftValue = (item.discount_value || 0) + '折'
        } else {
          leftLabel = ''
          leftValue = '¥' + (item.discount_value || 0)
        }

        return {
          ...item,
          displayStatus,
          isExpired,
          isUsed,
          expireText,
          leftLabel,
          leftValue,
          conditionText: item.min_amount > 0 ? '满' + item.min_amount + '可用' : '无门槛'
        }
      })

      // 按 tab 过滤
      const tab = this.data.activeTab
      const filtered = list.filter(item => item.displayStatus === tab)

      this.setData({ coupons: filtered, loading: false })
    } catch (err) {
      console.error('加载优惠券失败:', err)
      this.setData({ loading: false })
    }
  },

  // 加载当前会员名下可赠送的一次性兑换码
  async loadGiftCodes() {
    this.setData({ loading: true })
    try {
      const res = await api.getMyGiftCodes()
      const giftCodes = (res.data || []).map(item => {
        let leftLabel = '优惠券'
        let leftValue = '¥' + (item.discount_value || 0)

        if (item.type === 'hour_free') {
          leftLabel = '场地免单'
          leftValue = (item.discount_value || 1) + '小时'
        } else if (item.type === 'gift') {
          leftLabel = '赠品'
          leftValue = '免费'
        } else if (item.type === 'cash') {
          leftLabel = '代金券'
        } else if (item.type === 'discount') {
          leftLabel = '折扣券'
          leftValue = (item.discount_value || 0) + '折'
        }

        return {
          ...item,
          leftLabel,
          leftValue,
          validityText: Number(item.valid_days) > 0 ? `兑换后${item.valid_days}天有效` : '',
          usedAtText: this.formatGiftTime(item.used_at)
        }
      })

      this.setData({ giftCodes, loading: false })
    } catch (err) {
      console.error('加载可赠送优惠券失败:', err)
      this.setData({ loading: false })
    }
  },

  formatGiftTime(value) {
    if (!value) return ''
    return String(value)
      .replace('T', ' ')
      .replace(/\.\d+/, '')
      .replace(/(Z|[+-]\d{2}:?\d{2})$/, '')
      .slice(0, 16)
  },

  // 撤回本人名下尚未被领取的兑换码
  onRevokeGift(e) {
    const { id, name } = e.currentTarget.dataset
    if (!id || this.data.revokingId !== null) return

    wx.showModal({
      title: '撤回赠送',
      content: `确定撤回「${name || '这张券'}」吗？撤回后好友将无法通过原分享链接领取。`,
      confirmText: '撤回',
      confirmColor: '#B43C32',
      success: async (res) => {
        if (!res.confirm) return

        this.setData({ revokingId: id })
        try {
          await api.revokeGiftCode(id)
          wx.showToast({ title: '撤回成功', icon: 'success' })
          await this.loadGiftCodes()
        } catch (err) {
          console.error('撤回赠送优惠券失败:', err)
        } finally {
          this.setData({ revokingId: null })
        }
      }
    })
  },

  // 点击优惠券
  onCouponTap(e) {
    const coupon = e.currentTarget.dataset.coupon
    if (coupon.displayStatus !== 'unused') return

    if (coupon.type === 'gift') {
      // 赠品券跳转核销页，展示二维码
      wx.navigateTo({ url: '/pages/coupon-use/coupon-use?id=' + coupon.id })
    } else {
      // 场馆相关券跳转预约
      wx.switchTab({ url: '/pages/venue/venue' })
    }
  },

  onShareAppMessage(e) {
    const dataset = e && e.target && e.target.dataset
    if (e && e.from === 'button' && dataset && dataset.code) {
      return {
        title: `${dataset.name}，送你一张场地免单券`,
        path: `/pages/campaign/gift?code=${dataset.code}`
      }
    }

    return {
      title: '我的优惠券',
      path: '/pages/coupons/coupons'
    }
  }
})
