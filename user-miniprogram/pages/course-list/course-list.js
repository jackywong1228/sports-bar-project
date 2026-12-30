const app = getApp()

// 教练团队展示页（原私教课程预约页）
// 业务调整：小程序不再提供教练课在线预约，仅展示教练介绍，约课通过客服微信完成
Page({
  data: {
    coaches: [],
    loading: false,
    loaded: false,
  },

  onLoad() {
    this.loadCoaches()
  },

  onPullDownRefresh() {
    this.loadCoaches().finally(() => wx.stopPullDownRefresh())
  },

  async loadCoaches() {
    if (this.data.loading) return
    this.setData({ loading: true })
    try {
      const res = await app.request({ url: '/member/coaches?limit=50' })
      const coaches = (res.data || []).map(c => ({
        ...c,
        avatar: app.resolveImageUrl(c.avatar),
      }))
      this.setData({ coaches, loaded: true })
    } catch (err) {
      console.error('加载教练列表失败:', err)
      this.setData({ coaches: [], loaded: true })
    } finally {
      this.setData({ loading: false })
    }
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({ url: `/pages/coach-detail/coach-detail?id=${id}` })
  },

  // 联系客服预约课程（与「我的-联系客服」同一企业微信客服）
  contactService() {
    wx.openCustomerServiceChat({
      extInfo: { url: 'https://work.weixin.qq.com/kfid/kfc3f52c3f15337a8a7' },
      corpId: 'wwafc76013f12d9ba1',
      fail: () => {
        wx.showToast({ title: '客服打开失败，请稍后重试', icon: 'none' })
      }
    })
  },
})
