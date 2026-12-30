const app = getApp()

Page({
  data: {
    coachId: null,
    coach: {},
    loading: true
  },

  onLoad(options) {
    this.setData({ coachId: options.id })
    this.loadCoachDetail()
  },

  // 加载教练详情
  async loadCoachDetail() {
    try {
      const res = await app.request({
        url: `/member/coaches/${this.data.coachId}`
      })
      const coach = res.data || {}
      // 相对路径的头像/相册图补齐完整 URL，否则小程序不渲染
      coach.avatar = app.resolveImageUrl(coach.avatar)
      coach.photos = (coach.photos || []).map(u => app.resolveImageUrl(u))
      this.setData({
        coach,
        loading: false
      })
    } catch (err) {
      console.error('加载教练详情失败:', err)
      this.setData({ loading: false })
    }
  },

  // 预览图片
  previewImage(e) {
    const current = e.currentTarget.dataset.src
    const photos = this.data.coach.photos || []
    wx.previewImage({
      current,
      urls: photos
    })
  },

  // 联系客服预约课程（小程序不再提供教练课在线预约）
  contactService() {
    wx.openCustomerServiceChat({
      extInfo: { url: 'https://work.weixin.qq.com/kfid/kfc3f52c3f15337a8a7' },
      corpId: 'wwafc76013f12d9ba1',
      fail: () => {
        wx.showToast({ title: '客服打开失败，请稍后重试', icon: 'none' })
      }
    })
  },

  // 分享
  onShareAppMessage() {
    return {
      title: `${this.data.coach.name} - 专业教练预约`,
      path: `/pages/coach-detail/coach-detail?id=${this.data.coachId}`
    }
  }
})
