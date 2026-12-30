<template>
  <div class="profile-page">
    <!-- 顶部导航 -->
    <div class="page-header">
      <div class="header-left">
        <p class="qf-eyebrow">账户 / 个人主页</p>
        <h2 class="qf-title">个人主页</h2>
      </div>
      <el-button text class="back-btn" @click="$router.back()">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </el-button>
    </div>

    <!-- 用户信息卡片 -->
    <el-card class="profile-card" v-loading="loading">
      <div class="user-header">
        <div class="avatar-upload-wrapper" @click="triggerUpload" title="点击更换头像">
          <el-avatar :size="80" :src="avatarUrl" class="user-avatar" v-loading="avatarUploading">
            {{ avatarFallback }}
          </el-avatar>
          <div class="avatar-overlay">
            <el-icon><Camera /></el-icon>
          </div>
          <input
            ref="fileInputRef"
            type="file"
            accept="image/jpeg,image/png"
            style="display: none"
            @change="handleAvatarChange"
          />
        </div>
        <div class="user-info">
          <div class="username-row" @click.stop>
            <template v-if="editingName">
              <el-input
                v-model="nameEditValue"
                ref="nameInputRef"
                maxlength="50"
                :disabled="nameSaving"
                class="name-edit-input"
                @keyup.enter="saveDisplayName"
                @blur="saveDisplayName"
                @keyup.escape="cancelEditName"
              />
            </template>
            <h1 v-else class="username" @click="startEditName" title="点击修改昵称">
              {{ profile?.display_name || profile?.username }}
            </h1>
          </div>
          <p class="email">
            {{ profile?.email || '未设置邮箱' }}
            <el-tag v-if="profile?.email_verified" size="small" type="success" effect="plain">已验证</el-tag>
          </p>
          <p class="join-date">
            加入于 {{ formatDate(profile?.date_joined) }}
            <span v-if="profile?.last_login"> · 最近登录 {{ formatDate(profile.last_login) }}</span>
            <span> · 活跃会话 {{ profile?.active_sessions || 0 }}</span>
          </p>
          <div class="user-actions">
            <el-button
              v-if="profile?.avatar"
              size="small"
              class="pwd-entry-btn"
              :disabled="avatarUploading"
              @click="handleRemoveAvatar"
            >
              <el-icon><Delete /></el-icon>
              移除头像
            </el-button>
            <el-button size="small" class="pwd-entry-btn" @click="openPasswordDialog">
              <el-icon><Lock /></el-icon>
              修改密码
            </el-button>
            <el-button size="small" class="pwd-entry-btn" @click="openEmailDialog">
              <el-icon><Message /></el-icon>
              更换邮箱
            </el-button>
            <el-button size="small" class="pwd-entry-btn danger-btn" @click="handleLogoutAll">
              <el-icon><SwitchButton /></el-icon>
              登出所有设备
            </el-button>
          </div>
        </div>
      </div>
    </el-card>

    <!-- 统计卡片 -->
    <el-row :gutter="20" class="stats-row">
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card clickable" @click="$router.push('/notes')">
          <div class="stat-icon notes-icon">
            <el-icon><Document /></el-icon>
          </div>
          <div class="stat-content">
            <div class="stat-value">{{ profile?.total_notes || 0 }}</div>
            <div class="stat-label">总笔记数</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card clickable" @click="$router.push('/quiz-history')">
          <div class="stat-icon quiz-icon">
            <el-icon><List /></el-icon>
          </div>
          <div class="stat-content">
            <div class="stat-value">{{ profile?.total_quizzes || 0 }}</div>
            <div class="stat-label">总测验数</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card clickable" @click="$router.push('/wrong-questions')">
          <div class="stat-icon wrong-icon">
            <el-icon><Warning /></el-icon>
          </div>
          <div class="stat-content">
            <div class="stat-value">{{ profile?.total_wrong_questions || 0 }}</div>
            <div class="stat-label">错题数量</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-icon rate-icon">
            <el-icon><TrendCharts /></el-icon>
          </div>
          <div class="stat-content">
            <div class="stat-value">{{ ((profile?.avg_correct_rate || 0) * 100).toFixed(1) }}%</div>
            <div class="stat-label">平均正确率</div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 学习概览：全部取自学习分析总览接口，不展示估算百分比 -->
    <el-card class="progress-card" v-loading="overviewLoading">
      <h3>学习概览</h3>
      <div class="progress-item">
        <span class="progress-label">正式测验平均正确率</span>
        <el-progress
          :percentage="overviewPct"
          :stroke-width="10"
          :color="'#1d1d1f'"
        />
        <p class="progress-hint">按答对题数 / 总题数统计，不含临时练习卷</p>
      </div>
      <div class="progress-item">
        <span class="progress-label">已掌握知识点 {{ overview?.mastered_kps || 0 }} / {{ overview?.total_kps || 0 }}</span>
        <el-progress
          :percentage="masteryPct"
          :stroke-width="10"
          :color="'#86868b'"
        />
        <p class="progress-hint">掌握度 ≥ 0.8 且作答 ≥ 5 次计为已掌握</p>
      </div>
      <div class="progress-item progress-facts">
        <span class="progress-label">待处理</span>
        <div class="fact-row">
          <span class="fact-item clickable" @click="$router.push('/learning')">
            待复习到期 <b>{{ overview?.due_count || 0 }}</b> 项
          </span>
          <span class="fact-item clickable" @click="$router.push('/wrong-questions')">
            错题待攻克 <b>{{ profile?.total_wrong_questions || 0 }}</b> 题
          </span>
        </div>
      </div>
    </el-card>

    <!-- 修改密码弹窗：由头像旁「修改密码」入口触发 -->
    <el-dialog v-model="pwdDialogVisible" title="修改密码" width="440px" @closed="resetPwdForm">
      <el-form class="pwd-form" label-position="top" @submit.prevent>
        <el-form-item label="原密码">
          <el-input
            v-model="pwdForm.old_password"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入当前密码"
          />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input
            v-model="pwdForm.new_password"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="请输入新密码（至少 8 位）"
          />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input
            v-model="pwdForm.new_password2"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="请再次输入新密码"
          />
        </el-form-item>
      </el-form>
      <ul v-if="pwdForm.new_password" class="pwd-rules">
        <li :class="{ ok: passwordRules.length }">至少 8 位</li>
        <li :class="{ ok: passwordRules.notPersonal }">不含用户名或邮箱前缀</li>
        <li :class="{ ok: passwordRules.notCommon }">不是常见弱密码</li>
        <li :class="{ ok: passwordRules.notNumeric }">不能全为数字</li>
      </ul>
      <el-alert v-if="pwdErrors.length" :closable="false" type="error" show-icon class="form-errors">
        <template #default>
          <div v-for="(msg, idx) in pwdErrors" :key="idx">{{ msg }}</div>
        </template>
      </el-alert>
      <template #footer>
        <el-button @click="pwdDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="pwdSaving" @click="handleChangePassword">
          保存新密码
        </el-button>
      </template>
    </el-dialog>

    <!-- 更换邮箱弹窗 -->
    <el-dialog v-model="emailDialogVisible" title="更换邮箱" width="440px" @closed="resetEmailForm">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="当前邮箱">
          <el-input :model-value="profile?.email" disabled />
        </el-form-item>
        <el-form-item label="新邮箱">
          <div class="code-row">
            <el-input v-model="emailForm.email" placeholder="请输入新邮箱" />
            <el-button
              :disabled="emailCodeSending || emailCodeCountdown > 0 || !emailForm.email"
              :loading="emailCodeSending"
              @click="handleSendEmailCode"
            >
              {{ emailCodeCountdown > 0 ? `${emailCodeCountdown}s 后重发` : '获取验证码' }}
            </el-button>
          </div>
        </el-form-item>
        <el-form-item label="邮箱验证码">
          <el-input v-model="emailForm.email_code" maxlength="6" placeholder="请输入 6 位验证码" />
        </el-form-item>
        <el-form-item label="当前密码">
          <el-input
            v-model="emailForm.password"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入当前密码确认身份"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="emailDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="emailSaving" @click="handleChangeEmail">
          保存新邮箱
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, nextTick, reactive } from 'vue'
import { ArrowLeft, Document, List, Warning, TrendCharts, Camera, Lock, Delete, Message, SwitchButton } from '@element-plus/icons-vue'
import { getUserProfile, getLearningOverview, updateProfile, clearAvatar, changePassword, changeEmail, logoutAll, sendEmailCode } from '@/api'
import { useUserStore } from '@/stores/user'
import { clearAccessToken } from '@/auth'
import { ElMessage, ElMessageBox } from 'element-plus'

const userStore = useUserStore()

const loading = ref(false)
const profile = ref(null)
const fileInputRef = ref(null)
const avatarUploading = ref(false)

const avatarUrl = computed(() => profile.value?.avatar || '')
const avatarFallback = computed(() => profile.value?.username?.charAt(0)?.toUpperCase() || 'U')

// 后端按 UTC 序列化，按本地时区显示日期，避免 00:00—08:00 注册时差一天
const formatDate = (value) => {
  if (!value) return '未知'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value).slice(0, 10)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric', month: '2-digit', day: '2-digit'
  }).format(d).replace(/\//g, '-')
}

const overview = ref(null)
const overviewLoading = ref(false)

const overviewPct = computed(() =>
  Number((overview.value?.avg_correct_rate_pct || 0).toFixed(1))
)
const masteryPct = computed(() => {
  const total = overview.value?.total_kps || 0
  return total ? Math.round((overview.value?.mastered_kps || 0) / total * 100) : 0
})

const fetchOverview = async () => {
  overviewLoading.value = true
  try {
    const res = await getLearningOverview()
    overview.value = res.data
  } catch (e) {
    overview.value = null
  } finally {
    overviewLoading.value = false
  }
}

const fetchProfile = async () => {
  loading.value = true
  try {
    const res = await getUserProfile()
    profile.value = res.data
    userStore.setProfile(res.data)
    await fetchOverview()
  } catch (e) {
    ElMessage.error('获取个人资料失败')
  } finally {
    loading.value = false
  }
}

const editingName = ref(false)
const nameEditValue = ref('')
const nameInputRef = ref(null)
const nameSaving = ref(false)

const startEditName = () => {
  nameEditValue.value = profile.value?.display_name || profile.value?.username || ''
  editingName.value = true
  nextTick(() => nameInputRef.value?.focus())
}

const saveDisplayName = async () => {
  if (!editingName.value) return
  const val = nameEditValue.value.trim()
  editingName.value = false
  if (!val) return
  if (val === (profile.value?.display_name || profile.value?.username)) return

  nameSaving.value = true
  try {
    const formData = new FormData()
    formData.append('display_name', val)
    const res = await updateProfile(formData)
    profile.value = { ...profile.value, display_name: res.data.display_name, avatar: res.data.avatar }
    userStore.setProfile(res.data)
    ElMessage.success('昵称已更新')
  } catch (e) {
    ElMessage.error(e.response?.data?.display_name?.[0] || '修改失败')
  } finally {
    nameSaving.value = false
  }
}

const cancelEditName = () => {
  editingName.value = false
}

const triggerUpload = () => {
  if (avatarUploading.value) return
  fileInputRef.value?.click()
}

const handleRemoveAvatar = async () => {
  avatarUploading.value = true
  try {
    const res = await clearAvatar()
    profile.value = { ...profile.value, avatar: res.data.avatar }
    userStore.setProfile(res.data)
    ElMessage.success('头像已移除')
  } catch (e) {
    ElMessage.error('移除头像失败')
  } finally {
    avatarUploading.value = false
  }
}

const handleAvatarChange = async (e) => {
  const file = e.target.files?.[0]
  if (!file) return

  const ext = file.name.split('.').pop().toLowerCase()
  if (!['jpg', 'jpeg', 'png'].includes(ext)) {
    ElMessage.error('仅支持 JPG/PNG 格式图片')
    return
  }
  if (file.size > 2 * 1024 * 1024) {
    ElMessage.error('头像文件不能超过 2MB')
    return
  }

  avatarUploading.value = true
  try {
    const formData = new FormData()
    formData.append('avatar', file)
    const res = await updateProfile(formData)
    profile.value = { ...profile.value, avatar: res.data.avatar, display_name: res.data.display_name }
    userStore.setProfile(res.data)
    ElMessage.success('头像已更新')
  } catch (err) {
    const detail = err.response?.data?.avatar?.[0] || err.response?.data?.detail || '上传失败'
    ElMessage.error(typeof detail === 'string' ? detail : '上传失败')
  } finally {
    avatarUploading.value = false
    e.target.value = ''
  }
}

const COMMON_PASSWORDS = ['password', '12345678', 'qwerty123', 'admin123', 'iloveyou', 'abc12345', '11111111', 'testpass123']
const pwdForm = reactive({
  old_password: '',
  new_password: '',
  new_password2: ''
})
const pwdDialogVisible = ref(false)
const pwdSaving = ref(false)
const pwdErrors = ref([])

const passwordRules = computed(() => {
  const pwd = pwdForm.new_password || ''
  const lower = pwd.toLowerCase()
  const username = (profile.value?.username || '').toLowerCase()
  const emailPrefix = (profile.value?.email || '').split('@')[0].toLowerCase()
  return {
    length: pwd.length >= 8,
    notPersonal: (!username || !lower.includes(username)) && (!emailPrefix || !lower.includes(emailPrefix)),
    notCommon: !COMMON_PASSWORDS.some(p => lower.includes(p)),
    notNumeric: !/^\d+$/.test(pwd)
  }
})

const resetPwdForm = () => {
  pwdForm.old_password = ''
  pwdForm.new_password = ''
  pwdForm.new_password2 = ''
  pwdErrors.value = []
}

const openPasswordDialog = () => {
  resetPwdForm()
  pwdDialogVisible.value = true
}

const handleChangePassword = async () => {
  pwdErrors.value = []
  if (!pwdForm.old_password || !pwdForm.new_password) {
    ElMessage.warning('请填写原密码和新密码')
    return
  }
  if (pwdForm.new_password.length < 8) {
    ElMessage.warning('新密码至少需要 8 位')
    return
  }
  if (pwdForm.new_password !== pwdForm.new_password2) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  pwdSaving.value = true
  try {
    await changePassword({
      old_password: pwdForm.old_password,
      new_password: pwdForm.new_password,
      new_password2: pwdForm.new_password2
    })
    clearAccessToken()
    userStore.clear()
    await ElMessageBox.alert('密码已修改，请使用新密码重新登录', '修改成功', {
      confirmButtonText: '去登录',
      type: 'success',
      showClose: false
    }).catch(() => {})
    window.location.replace('/login')
  } catch (e) {
    const detail = e.response?.data?.detail || '修改密码失败'
    pwdErrors.value = String(detail).split('；').filter(Boolean)
  } finally {
    pwdSaving.value = false
  }
}

const emailForm = reactive({ email: '', email_code: '', password: '' })
const emailDialogVisible = ref(false)
const emailSaving = ref(false)
const emailCodeSending = ref(false)
const emailCodeCountdown = ref(0)
let countdownTimer = null

const resetEmailForm = () => {
  emailForm.email = ''
  emailForm.email_code = ''
  emailForm.password = ''
  emailCodeCountdown.value = 0
  if (countdownTimer) {
    clearInterval(countdownTimer)
    countdownTimer = null
  }
}

const openEmailDialog = () => {
  resetEmailForm()
  emailDialogVisible.value = true
}

const handleSendEmailCode = async () => {
  emailCodeSending.value = true
  try {
    await sendEmailCode({ purpose: 'change_email', email: emailForm.email.trim() })
    ElMessage.success('验证码已发送，10 分钟内有效')
    emailCodeCountdown.value = 60
    countdownTimer = setInterval(() => {
      emailCodeCountdown.value -= 1
      if (emailCodeCountdown.value <= 0) {
        clearInterval(countdownTimer)
        countdownTimer = null
      }
    }, 1000)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '验证码发送失败')
  } finally {
    emailCodeSending.value = false
  }
}

const handleChangeEmail = async () => {
  if (!emailForm.email || !emailForm.email_code || !emailForm.password) {
    ElMessage.warning('请填写新邮箱、验证码和当前密码')
    return
  }
  emailSaving.value = true
  try {
    const res = await changeEmail({
      email: emailForm.email.trim(),
      email_code: emailForm.email_code.trim(),
      password: emailForm.password
    })
    profile.value = { ...profile.value, email: res.data.email }
    userStore.setProfile(res.data)
    emailDialogVisible.value = false
    ElMessage.success('邮箱已更新')
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '更换邮箱失败')
  } finally {
    emailSaving.value = false
  }
}

const handleLogoutAll = async () => {
  try {
    await ElMessageBox.confirm('将登出所有已登录设备（含当前浏览器），需要用密码重新登录。', '登出所有设备', {
      confirmButtonText: '确定登出',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await logoutAll()
  } catch {
    // 令牌已失效也按登出处理
  }
  clearAccessToken()
  userStore.clear()
  window.location.replace('/login?expired=1')
}

onMounted(fetchProfile)
</script>

<style scoped>
.profile-page {
  padding: 0;
  min-height: auto;
  background: transparent;
}

.user-actions {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pwd-entry-btn {
  border-color: var(--qf-border, #dcdfe6);
  color: var(--qf-ink, #1d1d1f);
}

.pwd-entry-btn:hover {
  border-color: var(--qf-primary);
  color: var(--qf-primary);
}

.danger-btn:hover {
  border-color: #f56c6c;
  color: #f56c6c;
}

.pwd-form {
  max-width: 100%;
}

.pwd-rules {
  margin: -6px 0 0;
  padding: 0 0 0 18px;
  font-size: 12px;
  color: var(--qf-muted);
}

.pwd-rules li.ok {
  color: #2e7d52;
}

.form-errors {
  margin-top: 12px;
}

.code-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

.code-row .el-button {
  flex-shrink: 0;
}

.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 26px;
}

.page-header h2 {
  margin: 0;
  font-size: clamp(26px, 3vw, 38px);
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1.08;
  color: var(--qf-ink);
}

.header-left {
  min-width: 0;
}

.back-btn {
  margin-bottom: 4px;
}

.profile-card {
  position: relative;
  margin-bottom: 24px;
  border-radius: 3px !important;
}

.user-header {
  display: flex;
  align-items: center;
  gap: 24px;
}

.user-avatar {
  background: var(--qf-primary);
  color: #fff;
  font-size: 32px;
  font-weight: 600;
}

.avatar-upload-wrapper {
  position: relative;
  cursor: pointer;
  display: inline-block;
  border-radius: 50%;
  flex-shrink: 0;
  line-height: 0;
  transition: transform 0.3s ease;
}

.avatar-upload-wrapper:hover {
  transform: scale(1.06);
}

.avatar-upload-wrapper:hover .avatar-overlay {
  opacity: 1;
}

.avatar-upload-wrapper :deep(.el-avatar) {
  transition: filter 0.3s ease;
}

.avatar-upload-wrapper:hover :deep(.el-avatar) {
  filter: brightness(0.85);
}

.avatar-overlay {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  opacity: 0;
  transition: opacity 0.3s ease;
  pointer-events: none;
}

.avatar-overlay .el-icon {
  font-size: 22px;
  color: #fff;
}

.user-info .username {
  margin: 0 0 8px;
  font-size: 24px;
  font-weight: 600;
  color: #1d1d1f;
  cursor: pointer;
  transition: color 0.2s;
}

.user-info .username:hover {
  color: #86868b;
}

.username-row {
  display: inline-flex;
  align-items: center;
}

.name-edit-input {
  max-width: 240px;
  margin-bottom: 8px;
}

.user-info .email {
  margin: 0 0 4px;
  font-size: 14px;
  color: #86868b;
}

.user-info .join-date {
  margin: 0;
  font-family: var(--qf-mono);
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--qf-muted);
}

.stats-row {
  margin-bottom: 24px;
}

.stat-card {
  position: relative;
  border-radius: 3px !important;
}

.stat-card :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 18px 16px;
  text-align: center;
}

.stat-card.clickable {
  cursor: pointer;
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}

.stat-card.clickable:hover {
  transform: translate(-2px, -2px);
  box-shadow: 4px 4px 0 rgba(22, 33, 28, 0.12);
}

.stat-icon {
  width: 52px;
  height: 52px;
  border-radius: 3px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
}

.notes-icon {
  background: #1d1d1f;
  color: #fff;
}

.quiz-icon {
  background: #86868b;
  color: #fff;
}

.wrong-icon {
  background: #f56c6c;
  color: #fff;
}

.rate-icon {
  background: #1d1d1f;
  color: #fff;
}

.stat-value {
  font-family: var(--qf-mono);
  font-size: 28px;
  font-weight: 700;
  color: var(--qf-ink);
}

.stat-label {
  font-family: var(--qf-mono);
  font-size: 11px;
  letter-spacing: 0.06em;
  color: var(--qf-muted);
}

.progress-card {
  position: relative;
  border-radius: 3px !important;
}

.profile-card::before,
.stat-card::before,
.progress-card::before {
  content: "";
  position: absolute;
  top: 0;
  left: 18px;
  width: 48px;
  height: 4px;
  background: var(--qf-accent);
  z-index: 1;
}

.progress-card h3 {
  margin: 0 0 20px;
  font-size: 18px;
  font-weight: 600;
  color: #1d1d1f;
}

.progress-item {
  margin-bottom: 20px;
}

.progress-item:last-child {
  margin-bottom: 0;
}

.progress-label {
  display: block;
  margin-bottom: 8px;
  font-family: var(--qf-mono);
  font-size: 11px;
  letter-spacing: 0.06em;
  color: var(--qf-muted);
}

.progress-hint {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--qf-muted);
}

.fact-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.fact-item {
  padding: 8px 14px;
  border: 1px solid var(--qf-border, #dcdfe6);
  border-radius: 3px;
  font-size: 13px;
  color: var(--qf-ink, #1d1d1f);
}

.fact-item.clickable {
  cursor: pointer;
  transition: border-color 0.16s ease, color 0.16s ease;
}

.fact-item.clickable:hover {
  border-color: var(--qf-primary);
  color: var(--qf-primary);
}

.fact-item b {
  font-family: var(--qf-mono);
  font-size: 15px;
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .profile-page {
    padding: 12px;
  }

  .page-header {
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 16px;
  }

  .page-header h2 {
    font-size: 20px;
  }

  .user-header {
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 16px;
  }

  .user-avatar {
    width: 64px;
    height: 64px;
    font-size: 26px;
  }

  .user-info .username {
    font-size: 20px;
  }

  .stats-row {
    margin-bottom: 16px;
  }

  .stats-row :deep(.el-row) {
    margin-left: 0 !important;
    margin-right: 0 !important;
  }

  .stats-row :deep(.el-col) {
    flex: 0 0 100% !important;
    max-width: 100% !important;
    margin-bottom: 12px;
    padding-left: 0 !important;
    padding-right: 0 !important;
  }

  .stat-value {
    font-size: 24px;
  }

  .stat-icon {
    width: 48px;
    height: 48px;
    font-size: 20px;
    border-radius: 3px;
  }

  .stat-card.clickable:hover {
    transform: translate(-2px, -2px);
  }

  .progress-card {
    padding: 16px;
  }

  .progress-card h3 {
    font-size: 16px;
  }

  .progress-label {
    font-size: 13px;
  }

  .avatar-upload-wrapper:hover {
    transform: none;
  }
}
</style>
