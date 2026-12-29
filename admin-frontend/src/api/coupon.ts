import request from '@/utils/request'

export interface CouponTemplateStats {
  template_id: number
  name: string
  total_count: number
  issued_count: number
  used_count: number
  locked_count: number
  unused_count: number
  expired_count: number
  usage_rate: number
  claim_enabled: boolean
}

export type CouponClaimStatus = 'unused' | 'used' | 'locked'

export interface CouponTemplateClaim {
  coupon_id: number
  member_id: number
  member_nickname: string
  member_phone: string
  status: CouponClaimStatus
  expired: boolean
  claim_time: string
  start_time: string
  end_time: string
  use_time: string | null
  order_id: number | null
}

export interface CouponTemplateClaimsData {
  items: CouponTemplateClaim[]
  total: number
  page: number
  page_size: number
}

export interface CouponTemplateClaimsParams {
  page: number
  page_size: number
}

// 优惠券模板列表
export function getCouponTemplates(params?: any) {
  return request.get('/coupons/templates', { params })
}

// 优惠券模板详情
export function getCouponTemplateDetail(id: number) {
  return request.get(`/coupons/templates/${id}`)
}

// 创建优惠券模板
export function createCouponTemplate(data: any) {
  return request.post('/coupons/templates', data)
}

// 更新优惠券模板
export function updateCouponTemplate(id: number, data: any) {
  return request.put(`/coupons/templates/${id}`, data)
}

// 删除优惠券模板
export function deleteCouponTemplate(id: number) {
  return request.delete(`/coupons/templates/${id}`)
}

// 更新模板状态
export function updateCouponTemplateStatus(id: number, data: { is_active: boolean }) {
  return request.put(`/coupons/templates/${id}/status`, data)
}

// 发放优惠券
export function issueCoupon(templateId: number, data: { member_ids: number[] }) {
  return request.post(`/coupons/templates/${templateId}/issue`, data)
}

// 批量发放优惠券
export function batchIssueCoupon(templateId: number, data: { member_level_id?: number; all_members?: boolean }) {
  return request.post(`/coupons/templates/${templateId}/issue`, data)
}

// 会员优惠券列表（发放记录）
export function getMemberCoupons(params?: any) {
  return request.get('/coupons/member-coupons', { params })
}

// 优惠券统计
export function getCouponStats(params?: any) {
  return request.get('/coupons/stats', { params })
}

// 优惠券模板领取统计
export function getTemplateStats(id: number) {
  return request.get(`/coupons/templates/${id}/stats`)
}

// 优惠券模板领取明细
export function getTemplateClaims(id: number, params: CouponTemplateClaimsParams) {
  return request.get(`/coupons/templates/${id}/claims`, { params })
}

// 扫码核销优惠券
export function verifyCoupon(data: { coupon_id: number }) {
  return request.post('/coupons/verify-coupon', data)
}

export type GiftCodeStatus = 'unused' | 'used' | 'disabled'
export type GiftCodeEnvVersion = 'release' | 'trial' | 'develop'

export interface GiftCodeItem {
  id: number
  code: string
  template_id: number
  template_name: string
  status: GiftCodeStatus
  member_nickname: string | null
  member_phone: string | null
  coupon_id: number | null
  used_at: string | null
  created_at: string
  created_by: string | null
  remark: string | null
  assigned_member_id: number | null
  assigned_member_nickname: string | null
  assigned_at: string | null
}

export interface GiftCodeListParams {
  template_id?: number
  status?: GiftCodeStatus
  page: number
  page_size: number
}

export interface GenerateGiftCodesParams {
  template_id: number
  count: number
  remark?: string
  assigned_member_id?: number
}

export interface GeneratedGiftCode {
  id: number
  code: string
}

// 生成礼品兑换码
export function generateGiftCodes(data: GenerateGiftCodesParams) {
  return request.post('/coupons/gift-codes/generate', data)
}

// 分配礼品兑换码到会员
export function assignGiftCode(id: number, memberId: number) {
  return request.post(`/coupons/gift-codes/${id}/assign`, { member_id: memberId })
}

// 礼品兑换码列表
export function getGiftCodeList(params: GiftCodeListParams) {
  return request.get('/coupons/gift-codes/list', { params })
}

// 作废礼品兑换码
export function disableGiftCode(id: number) {
  return request.post(`/coupons/gift-codes/${id}/disable`)
}

// 获取礼品兑换码小程序二维码
export function getGiftCodeQrCode(id: number, envVersion: GiftCodeEnvVersion) {
  return request.get(`/coupons/gift-codes/${id}/qrcode`, {
    params: { env_version: envVersion }
  })
}
