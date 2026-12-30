const app = getApp()
const uiConfig = require('../../utils/ui-config')

Page({
  data: {
    // Hero区域数据
    heroImage: '/assets/images/hero-bg.jpg', // 默认背景图（皮革质感+Logo）
    showScrollHint: true,

    // 公告数据
    announcements: [],

    // 原有数据
    banners: [],
    quickEntries: [],
    hotVenues: [],
    hotActivities: [],
    hotCoaches: [],
    loading: true,

    // UI配置相关
    visibleBlocks: ['banner', 'quick_entry', 'hot_venues', 'hot_activities', 'hot_coaches'],
    uiConfigLoaded: false,

    // 餐饮点单开关（许可证审核期间为 false，隐藏 hero 餐饮入口）
    foodEnabled: app.globalData.foodEnabled
  },

  // 过滤快捷入口：foodEnabled=false 时移除点单相关项；会员中心/积分商城入口整体隐藏
  _filterFoodEntries(list) {
    return (list || []).filter(e => {
      const url = e.url || ''
      if (url === '/pages/member/member' || url === '/pages/mall/mall') return false
      return app.globalData.foodEnabled || url.indexOf('/pages/food-') !== 0
    })
  },

  onLoad(options) {
    this.loadUIConfig()
    this.handleSceneEntry(options)
  },

  // 小程序码 scene 路由：page 固定为首页，t={券模板ID} 跳开业活动页，g={字母数字码} 跳礼品券页
  // （getUnlimited 对新页面会报 invalid page，故活动码统一走首页+scene 中转）
  handleSceneEntry(options) {
    const scene = decodeURIComponent((options && options.scene) || '')
    const match = scene.match(/^t=(\d+)$/)
    if (match) {
      wx.navigateTo({ url: `/pages/campaign/campaign?id=${match[1]}` })
      return
    }

    const giftMatch = scene.match(/^g=([A-Za-z0-9]+)$/)
    if (giftMatch) {
      wx.navigateTo({ url: `/pages/campaign/gift?code=${giftMatch[1]}` })
    }
  },

  onShow() {
    // 更新会员信息
    if (app.globalData.token) {
      app.getMemberInfo()
    }
  },

  onPullDownRefresh() {
    this.loadData(true).then(() => {
      wx.stopPullDownRefresh()
    })
  },

  onPageScroll(e) {
    // 滚动时隐藏下滑提示
    if (e.scrollTop > 50 && this.data.showScrollHint) {
      this.setData({ showScrollHint: false })
    }
  },

  // 加载UI配置
  async loadUIConfig() {
    try {
      const [blocksConfig, quickEntriesConfig] = await Promise.all([
        uiConfig.getVisibleBlocks('home'),
        uiConfig.getQuickEntries()
      ])

      // 转换快捷入口格式
      const quickEntries = quickEntriesConfig.map(item => ({
        icon: item.icon || '/assets/icons/default.png',
        text: item.title,
        url: item.link_value || '',
        linkType: item.link_type
      }))

      this.setData({
        visibleBlocks: blocksConfig.length > 0 ? blocksConfig : this.data.visibleBlocks,
        quickEntries: this._filterFoodEntries(quickEntries.length > 0 ? quickEntries : this.getDefaultQuickEntries()),
        uiConfigLoaded: true
      })

      // 加载业务数据
      await this.loadData()
    } catch (err) {
      console.error('加载UI配置失败:', err)
      // 使用默认快捷入口
      this.setData({
        quickEntries: this.getDefaultQuickEntries(),
        uiConfigLoaded: true
      })
      await this.loadData()
    }
  },

  // 获取默认快捷入口
  getDefaultQuickEntries() {
    return this._filterFoodEntries([
      { icon: '/assets/icons/venue-entry.png', text: '场馆预约', url: '/pages/venue/venue', linkType: 'tab' },
      { icon: '/assets/icons/coach-entry.png', text: '教练预约', url: '/pages/coach-list/coach-list', linkType: 'page' },
      { icon: '/assets/icons/activity-entry.png', text: '活动报名', url: '/pages/activity/activity', linkType: 'tab' },
      { icon: '/assets/icons/team-entry.png', text: '组队广场', url: '/pages/team/team', linkType: 'page' },
      { icon: '/assets/icons/mall-entry.png', text: '积分商城', url: '/pages/mall/mall', linkType: 'page' },
      { icon: '/assets/icons/mall-entry.png', text: '餐饮点单', url: '/pages/food-menu/food-menu', linkType: 'page' },
      { icon: '/assets/icons/member-entry.png', text: '会员中心', url: '/pages/member/member', linkType: 'page' },
      { icon: '/assets/icons/coupon-entry.png', text: '我的券包', url: '/pages/coupons/coupons', linkType: 'page' }
    ])
  },

  // tabBar 页面清单（与 app.json 一致）：navigateTo 跳转这些页面会静默失败，必须 switchTab
  _tabBarPages: [
    '/pages/index/index',
    '/pages/venue/venue',
    '/pages/activity/activity',
    '/pages/profile/profile'
  ],

  // 智能跳转：自动识别 tabBar 页面，避免后台配置的链接指向 tab 页时点击无反应
  navigateSmart(url) {
    if (!url) return
    const path = url.split('?')[0]
    if (this._tabBarPages.includes(path)) {
      wx.switchTab({ url: path })
    } else {
      wx.navigateTo({ url })
    }
  },

  // 处理快捷入口跳转
  handleQuickEntryNav(url, linkType) {
    if (!url) return

    // 根据链接类型跳转
    if (linkType === 'tab') {
      wx.switchTab({ url })
    } else if (linkType === 'webview') {
      wx.navigateTo({ url: `/pages/webview/webview?url=${encodeURIComponent(url)}` })
    } else {
      this.navigateSmart(url)
    }
  },

  // 检查区块是否可见
  isBlockVisible(blockCode) {
    return this.data.visibleBlocks.includes(blockCode)
  },

  // 加载数据
  async loadData(forceRefresh = false) {
    this.setData({ loading: true })

    try {
      const promises = []

      // 加载公告
      promises.push(this.loadAnnouncements())

      // Hero背景图使用本地固定图片，不从API加载

      // 根据可见区块加载对应数据
      if (this.isBlockVisible('banner')) {
        promises.push(this.loadBanners())
      }
      if (this.isBlockVisible('hot_venues') || this.isBlockVisible('list')) {
        promises.push(this.loadHotVenues())
      }
      if (this.isBlockVisible('hot_activities') || this.isBlockVisible('scroll')) {
        promises.push(this.loadHotActivities())
      }
      if (this.isBlockVisible('hot_coaches')) {
        promises.push(this.loadHotCoaches())
      }

      const results = await Promise.all(promises)

      let resultIndex = 0
      const updateData = { loading: false }

      // 公告
      updateData.announcements = results[resultIndex++] || []

      if (this.isBlockVisible('banner')) {
        updateData.banners = results[resultIndex++] || []
      }
      if (this.isBlockVisible('hot_venues') || this.isBlockVisible('list')) {
        updateData.hotVenues = results[resultIndex++] || []
      }
      if (this.isBlockVisible('hot_activities') || this.isBlockVisible('scroll')) {
        updateData.hotActivities = results[resultIndex++] || []
      }
      if (this.isBlockVisible('hot_coaches')) {
        updateData.hotCoaches = results[resultIndex++] || []
      }

      this.setData(updateData)
    } catch (err) {
      console.error('加载数据失败:', err)
      this.setData({ loading: false })
    }
  },

  // 加载公告
  async loadAnnouncements() {
    try {
      const res = await app.request({ url: '/member/announcements?limit=5' })
      return res.data || []
    } catch (err) {
      console.log('加载公告失败:', err)
      return []
    }
  },

  // 加载Hero背景图
  async loadHeroImage() {
    try {
      // 尝试从轮播图配置中获取第一张作为Hero背景
      const res = await app.request({ url: '/member/banners?position=hero' })
      if (res.data && res.data.length > 0) {
        return res.data[0].image
      }
      return null
    } catch (err) {
      return null
    }
  },

  // 加载轮播图
  async loadBanners() {
    try {
      const res = await app.request({ url: '/member/banners' })
      return res.data || []
    } catch (err) {
      // 使用默认数据
      return [
        { id: 1, image: '/assets/images/banner1.jpg', url: '' },
        { id: 2, image: '/assets/images/banner2.jpg', url: '' }
      ]
    }
  },

  // 加载热门场馆
  async loadHotVenues() {
    try {
      const res = await app.request({ url: '/member/venues?limit=4' })
      return (res.data || []).map(v => ({
        ...v,
        image: app.resolveImageUrl(v.image)
      }))
    } catch (err) {
      return []
    }
  },

  // 加载热门活动
  async loadHotActivities() {
    try {
      const res = await app.request({ url: '/member/activities?limit=3' })
      return res.data || []
    } catch (err) {
      return []
    }
  },

  // 加载热门教练
  async loadHotCoaches() {
    try {
      const res = await app.request({ url: '/member/coaches?limit=4' })
      return (res.data || []).map(c => ({
        ...c,
        avatar: app.resolveImageUrl(c.avatar)
      }))
    } catch (err) {
      return []
    }
  },

  // 公告点击
  onAnnouncementTap(e) {
    const item = e.currentTarget.dataset.item
    if (item && item.url) {
      this.navigateSmart(item.url)
    }
  },

  // 轮播图点击
  onBannerTap(e) {
    const url = e.currentTarget.dataset.url
    if (url) {
      this.navigateSmart(url)
    }
  },

  // 快捷入口点击
  onEntryTap(e) {
    const { url, linktype } = e.currentTarget.dataset
    if (!url) return

    // 需要登录的页面
    const loginRequiredPages = ['/pages/profile/', '/pages/member/', '/pages/coupons/', '/pages/wallet/', '/pages/orders/', '/pages/food-']
    if (loginRequiredPages.some(page => url.includes(page))) {
      if (!app.checkLogin()) return
    }

    // 根据链接类型跳转
    this.handleQuickEntryNav(url, linktype)
  },

  // 跳转到场馆预约（主CTA按钮）
  goToVenue() {
    wx.switchTab({
      url: '/pages/venue/venue'
    })
  },

  // 查看更多场馆
  viewMoreVenues() {
    wx.switchTab({
      url: '/pages/venue/venue'
    })
  },

  // 跳转到活动报名
  goToActivity() {
    wx.switchTab({
      url: '/pages/activity/activity'
    })
  },

  // 餐饮点单（首页 hero 快捷入口）
  goToFood() {
    wx.navigateTo({
      url: '/pages/food-menu/food-menu'
    })
  },

  // 查看更多活动
  viewMoreActivities() {
    wx.switchTab({
      url: '/pages/activity/activity'
    })
  },

  // 私教课程（新链路：课程列表，四分类 Tab）
  viewMoreCoaches() {
    wx.navigateTo({
      url: '/pages/course-list/course-list'
    })
  },

  // 场馆详情
  goToVenueDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({
      url: `/pages/venue-detail/venue-detail?id=${id}`
    })
  },

  // 活动详情
  goToActivityDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({
      url: `/pages/activity-detail/activity-detail?id=${id}`
    })
  },

  // 教练详情
  goToCoachDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({
      url: `/pages/coach-detail/coach-detail?id=${id}`
    })
  }
})
