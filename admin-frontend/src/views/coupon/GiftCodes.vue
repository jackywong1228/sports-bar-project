<template>
  <div class="page-container">
    <el-card class="search-card">
      <el-form :inline="true" :model="searchForm" class="search-form">
        <el-form-item label="券模板">
          <el-select
            v-model="searchForm.templateId"
            placeholder="全部券模板"
            clearable
            filterable
            style="width: 220px"
          >
            <el-option
              v-for="template in couponTemplates"
              :key="template.id"
              :label="template.name"
              :value="template.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="searchForm.status" placeholder="全部状态" clearable style="width: 140px">
            <el-option label="未使用" value="unused" />
            <el-option label="已使用" value="used" />
            <el-option label="已作废" value="disabled" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSearch">查询</el-button>
          <el-button @click="resetSearch">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card class="table-card">
      <template #header>
        <div class="card-header">
          <span>礼品兑换码管理</span>
          <el-button type="primary" @click="openGenerateDialog">生成兑换码</el-button>
        </div>
      </template>

      <el-table :data="tableData" v-loading="loading" stripe>
        <el-table-column label="兑换码" min-width="180" fixed="left">
          <template #default="{ row }">
            <span class="gift-code">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="template_name" label="所属券" min-width="150" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="statusMap[row.status as GiftCodeStatus].type">
              {{ statusMap[row.status as GiftCodeStatus].label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || '-' }}</template>
        </el-table-column>
        <el-table-column label="领取人昵称" min-width="120">
          <template #default="{ row }">{{ row.member_nickname || '-' }}</template>
        </el-table-column>
        <el-table-column label="手机号" width="130">
          <template #default="{ row }">{{ row.member_phone || '-' }}</template>
        </el-table-column>
        <el-table-column label="领取时间" width="170">
          <template #default="{ row }">{{ row.used_at || '-' }}</template>
        </el-table-column>
        <el-table-column label="创建人" width="110">
          <template #default="{ row }">{{ row.created_by || '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="170" />
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openQrCodeDialog(row)">二维码</el-button>
            <el-button link type="primary" @click="copyGiftLink(row.code)">复制链接</el-button>
            <el-button
              v-if="row.status === 'unused'"
              link
              type="danger"
              :loading="disablingId === row.id"
              @click="handleDisable(row)"
            >
              作废
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-model:current-page="pagination.page"
        v-model:page-size="pagination.pageSize"
        :total="pagination.total"
        :page-sizes="[10, 20, 50, 100]"
        layout="total, sizes, prev, pager, next, jumper"
        @size-change="handleSizeChange"
        @current-change="fetchList"
        class="pagination"
      />
    </el-card>

    <el-dialog v-model="generateDialogVisible" title="生成礼品兑换码" width="600px" destroy-on-close>
      <el-form ref="generateFormRef" :model="generateForm" :rules="generateRules" label-width="90px">
        <el-form-item label="券模板" prop="template_id">
          <el-select
            v-model="generateForm.template_id"
            placeholder="请选择券模板"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="template in couponTemplates"
              :key="template.id"
              :label="template.name"
              :value="template.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="生成数量" prop="count">
          <el-input-number v-model="generateForm.count" :min="1" :max="100" :precision="0" style="width: 100%" />
          <div class="form-tip">单次可生成 1-100 个兑换码</div>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="generateForm.remark" placeholder="如：送张三" maxlength="200" show-word-limit />
        </el-form-item>
      </el-form>

      <div v-if="generatedCodes.length" class="generated-result">
        <el-alert
          :title="`成功生成 ${generatedCodes.length} 个兑换码`"
          type="success"
          :closable="false"
          show-icon
        />
        <el-table :data="generatedCodes" max-height="280" stripe class="generated-table">
          <el-table-column prop="id" label="ID" width="90" />
          <el-table-column label="兑换码">
            <template #default="{ row }">
              <span class="gift-code">{{ row.code }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <template #footer>
        <el-button @click="generateDialogVisible = false">关闭</el-button>
        <el-button type="primary" :loading="generating" @click="handleGenerate">
          {{ generatedCodes.length ? '继续生成' : '生成' }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="qrCodeDialogVisible" title="兑换码二维码" width="420px" destroy-on-close>
      <div class="qrcode-content">
        <div class="qrcode-code">{{ currentGiftCode?.code }}</div>
        <el-form label-width="80px">
          <el-form-item label="小程序版本">
            <el-radio-group v-model="envVersion" @change="fetchQrCode">
              <el-radio-button value="release">正式版</el-radio-button>
              <el-radio-button value="trial">体验版</el-radio-button>
              <el-radio-button value="develop">开发版</el-radio-button>
            </el-radio-group>
          </el-form-item>
        </el-form>
        <div v-loading="qrCodeLoading" class="qrcode-image-wrapper">
          <img v-if="qrCodeBase64" :src="qrCodeBase64" alt="礼品兑换码小程序二维码" class="qrcode-image" />
          <el-empty v-else-if="!qrCodeLoading" description="暂无二维码" :image-size="80" />
        </div>
      </div>
      <template #footer>
        <el-button @click="qrCodeDialogVisible = false">关闭</el-button>
        <el-button type="primary" :disabled="!qrCodeBase64" @click="downloadQrCode">下载图片</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import {
  disableGiftCode,
  generateGiftCodes,
  getCouponTemplates,
  getGiftCodeList,
  getGiftCodeQrCode,
  type GeneratedGiftCode,
  type GiftCodeEnvVersion,
  type GiftCodeItem,
  type GiftCodeStatus
} from '@/api/coupon'

interface CouponTemplateOption {
  id: number
  name: string
}

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

const statusMap: Record<GiftCodeStatus, { label: string; type: TagType }> = {
  unused: { label: '未使用', type: 'primary' },
  used: { label: '已使用', type: 'success' },
  disabled: { label: '已作废', type: 'info' }
}

const loading = ref(false)
const tableData = ref<GiftCodeItem[]>([])
const couponTemplates = ref<CouponTemplateOption[]>([])
const searchForm = reactive<{
  templateId: number | undefined
  status: GiftCodeStatus | undefined
}>({
  templateId: undefined,
  status: undefined
})
const pagination = reactive({ page: 1, pageSize: 10, total: 0 })

const generateDialogVisible = ref(false)
const generateFormRef = ref<FormInstance>()
const generating = ref(false)
const generatedCodes = ref<GeneratedGiftCode[]>([])
const generateForm = reactive({
  template_id: undefined as number | undefined,
  count: 1,
  remark: ''
})
const generateRules = {
  template_id: [{ required: true, message: '请选择券模板', trigger: 'change' }],
  count: [{ required: true, message: '请输入生成数量', trigger: 'blur' }]
}

const qrCodeDialogVisible = ref(false)
const qrCodeLoading = ref(false)
const qrCodeBase64 = ref('')
const currentGiftCode = ref<GiftCodeItem | null>(null)
const envVersion = ref<GiftCodeEnvVersion>('release')
const disablingId = ref<number | null>(null)

const fetchCouponTemplates = async () => {
  const res = await getCouponTemplates({ page: 1, page_size: 1000 })
  couponTemplates.value = (res.data.list || []) as CouponTemplateOption[]
}

const fetchList = async () => {
  loading.value = true
  try {
    const res = await getGiftCodeList({
      template_id: searchForm.templateId,
      status: searchForm.status,
      page: pagination.page,
      page_size: pagination.pageSize
    })
    tableData.value = (res.data.items || []) as GiftCodeItem[]
    pagination.total = res.data.total || 0
  } finally {
    loading.value = false
  }
}

const handleSearch = () => {
  pagination.page = 1
  fetchList()
}

const resetSearch = () => {
  searchForm.templateId = undefined
  searchForm.status = undefined
  pagination.page = 1
  fetchList()
}

const handleSizeChange = () => {
  pagination.page = 1
  fetchList()
}

const openGenerateDialog = () => {
  Object.assign(generateForm, { template_id: undefined, count: 1, remark: '' })
  generatedCodes.value = []
  generateDialogVisible.value = true
}

const handleGenerate = async () => {
  await generateFormRef.value?.validate()
  if (!generateForm.template_id) return

  generating.value = true
  try {
    const remark = generateForm.remark.trim()
    const res = await generateGiftCodes({
      template_id: generateForm.template_id,
      count: generateForm.count,
      ...(remark ? { remark } : {})
    })
    generatedCodes.value = (res.data.generated || []) as GeneratedGiftCode[]
    ElMessage.success(`成功生成 ${generatedCodes.value.length} 个兑换码`)
    fetchList()
  } finally {
    generating.value = false
  }
}

const openQrCodeDialog = (row: GiftCodeItem) => {
  currentGiftCode.value = row
  envVersion.value = 'release'
  qrCodeBase64.value = ''
  qrCodeDialogVisible.value = true
  fetchQrCode()
}

const fetchQrCode = async () => {
  if (!currentGiftCode.value) return
  qrCodeLoading.value = true
  qrCodeBase64.value = ''
  try {
    const res = await getGiftCodeQrCode(currentGiftCode.value.id, envVersion.value)
    qrCodeBase64.value = res.data.base64 || ''
  } finally {
    qrCodeLoading.value = false
  }
}

const downloadQrCode = () => {
  if (!qrCodeBase64.value || !currentGiftCode.value) return
  const link = document.createElement('a')
  link.href = qrCodeBase64.value
  link.download = `gift-${currentGiftCode.value.code}.png`
  document.body.appendChild(link)
  link.click()
  link.remove()
}

const copyText = async (text: string) => {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text)
    return
  }

  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  const copied = document.execCommand('copy')
  textarea.remove()
  if (!copied) throw new Error('复制失败')
}

const copyGiftLink = async (code: string) => {
  try {
    await copyText(`小程序路径：/pages/campaign/gift?code=${code}`)
    ElMessage.success('小程序路径已复制')
  } catch {
    ElMessage.error('复制失败，请手动复制')
  }
}

const handleDisable = async (row: GiftCodeItem) => {
  try {
    await ElMessageBox.confirm(`确定要作废兑换码「${row.code}」吗？作废后不可恢复。`, '作废确认', {
      confirmButtonText: '确定作废',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }

  disablingId.value = row.id
  try {
    await disableGiftCode(row.id)
    ElMessage.success('兑换码已作废')
    fetchList()
  } finally {
    disablingId.value = null
  }
}

onMounted(() => {
  fetchList()
  fetchCouponTemplates()
})
</script>

<style scoped>
.page-container {
  padding: 20px;
}

.search-card {
  margin-bottom: 16px;
}

.search-form {
  display: flex;
  flex-wrap: wrap;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.gift-code,
.qrcode-code {
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
}

.gift-code {
  letter-spacing: 0.5px;
}

.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.form-tip {
  width: 100%;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}

.generated-result {
  margin-top: 20px;
}

.generated-table {
  margin-top: 12px;
}

.qrcode-content {
  text-align: center;
}

.qrcode-code {
  margin-bottom: 20px;
  color: #303133;
  font-size: 16px;
  font-weight: 600;
  word-break: break-all;
}

.qrcode-image-wrapper {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 260px;
}

.qrcode-image {
  display: block;
  width: 260px;
  max-width: 100%;
  height: auto;
}

@media (max-width: 768px) {
  .page-container {
    padding: 12px;
  }

  .pagination {
    justify-content: flex-start;
    overflow-x: auto;
  }
}
</style>
