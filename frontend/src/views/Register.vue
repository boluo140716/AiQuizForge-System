<template>
  <div class="register-container">
    <div class="register-bg"></div>
    <el-card class="register-card">
      <div class="card-header">
        <p class="qf-eyebrow">账户 / 注册</p>
        <h2>注册 QuizForge</h2>
        <p class="subtitle">开启你的智能学习之旅</p>
      </div>
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @keyup.enter="handleRegister"
      >
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="form.username"
            placeholder="请输入用户名"
            :prefix-icon="User"
            clearable
            autofocus
          />
        </el-form-item>
        <el-form-item label="邮箱" prop="email">
          <el-input
            v-model="form.email"
            placeholder="请输入邮箱（用于验证和找回密码）"
            :prefix-icon="Message"
            clearable
          />
        </el-form-item>
        <el-form-item label="邮箱验证码" prop="email_code">
          <div class="code-row">
            <el-input
              v-model="form.email_code"
              placeholder="6 位验证码"
              maxlength="6"
              :prefix-icon="Message"
              clearable
            />
            <el-button
              class="code-btn"
              :disabled="sendingCode || countdown > 0"
              :loading="sendingCode"
              @click="handleSendCode"
            >
              {{ countdown > 0 ? `${countdown}s 后重发` : '发送验证码' }}
            </el-button>
          </div>
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入密码（至少8位）"
            :prefix-icon="Lock"
            clearable
          />
        </el-form-item>
        <el-form-item label="确认密码" prop="password2">
          <el-input
            v-model="form.password2"
            type="password"
            show-password
            placeholder="请再次输入密码"
            :prefix-icon="Lock"
            clearable
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            @click="handleRegister"
            :loading="loading"
            :disabled="loading"
            class="register-btn"
          >
            {{ loading ? '注册中...' : '立即注册' }}
          </el-button>
        </el-form-item>
      </el-form>
      <div class="footer-tip">
        已有账号？<router-link to="/login">立即登录</router-link>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { reactive, ref, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { User, Message, Lock } from '@element-plus/icons-vue'

const router = useRouter()
const formRef = ref(null)
const loading = ref(false)
const sendingCode = ref(false)
const countdown = ref(0)
let countdownTimer = null

const form = reactive({
  username: '',
  email: '',
  email_code: '',
  password: '',
  password2: ''
})

const stopCountdown = () => {
  if (countdownTimer) {
    clearInterval(countdownTimer)
    countdownTimer = null
  }
}

const startCountdown = (seconds = 60) => {
  stopCountdown()
  countdown.value = seconds
  countdownTimer = setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0) {
      countdown.value = 0
      stopCountdown()
    }
  }, 1000)
}

onUnmounted(stopCountdown)

const handleSendCode = async () => {
  const email = form.email.trim()
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    ElMessage.warning('请先输入正确的邮箱')
    return
  }
  sendingCode.value = true
  try {
    const res = await axios.post('/api/v1/auth/email-code/', {
      purpose: 'register',
      email
    })
    ElMessage.success(res.data?.detail || '验证码已发送')
    startCountdown(60)
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '验证码发送失败，请稍后重试')
  } finally {
    sendingCode.value = false
  }
}

// 自定义校验：确认密码
const validatePassword2 = (rule, value, callback) => {
  if (value === '') {
    callback(new Error('请再次输入密码'))
  } else if (value !== form.password) {
    callback(new Error('两次输入的密码不一致'))
  } else {
    callback()
  }
}

const rules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { min: 3, max: 20, message: '用户名长度在 3-20 个字符', trigger: 'blur' }
  ],
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '请输入正确的邮箱格式', trigger: 'blur' }
  ],
  email_code: [
    { required: true, message: '请输入邮箱验证码', trigger: 'blur' },
    { len: 6, message: '验证码为 6 位数字', trigger: 'blur' }
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, message: '密码至少需要 8 位', trigger: 'blur' }
  ],
  password2: [
    { validator: validatePassword2, trigger: 'blur' }
  ]
}

const handleRegister = async () => {
  if (!formRef.value) return

  await formRef.value.validate(async (valid) => {
    if (!valid) return

    loading.value = true
    try {
      const payload = {
        username: form.username,
        email: form.email.trim(),
        email_code: form.email_code.trim(),
        password: form.password,
        password2: form.password2
      }

      await axios.post('/api/v1/auth/register/', payload)
      ElMessage.success('注册成功，请登录')
      router.push('/login')
    } catch (error) {
      const data = error.response?.data
      if (data?.detail) {
        ElMessage.error(data.detail)
      } else if (data) {
        // 处理后端返回的字段错误
        const messages = []
        for (const key in data) {
          const fieldName = {
            username: '用户名',
            password: '密码',
            email: '邮箱',
            email_code: '邮箱验证码'
          }[key] || key
          const fieldErrors = [].concat(data[key])
          messages.push(`${fieldName}: ${fieldErrors.join(', ')}`)
        }
        ElMessage.error(messages.join('；'))
      } else {
        ElMessage.error('注册失败，请稍后重试')
      }
    } finally {
      loading.value = false
    }
  })
}
</script>

<style scoped>
.register-container {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 100vh;
  position: relative;
  overflow: hidden;
}

.register-bg {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: #f5f5f7;
  z-index: 0;
}

.register-card {
  position: relative;
  z-index: 1;
  width: 400px;
  padding: 10px;
  border-radius: 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
  background: #ffffff;
}

.card-header {
  text-align: center;
  margin-bottom: 30px;
}

.card-header h2 {
  margin: 0 0 8px;
  font-size: 28px;
  font-weight: 600;
  color: #1d1d1f;
}

.subtitle {
  margin: 0;
  font-size: 14px;
  color: #86868b;
}

.register-btn {
  width: 100%;
  height: 44px;
  font-size: 16px;
  font-weight: 500;
  border-radius: 8px;
  background: #1d1d1f !important;
  border: none !important;
  transition: all 0.3s ease;
}

.register-btn:hover:not(:disabled) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.15);
}

.register-btn:disabled {
  opacity: 0.7;
}

.footer-tip {
  margin-top: 20px;
  text-align: center;
  font-size: 14px;
  color: #86868b;
}

.footer-tip a {
  color: #1d1d1f;
  text-decoration: none;
  font-weight: 500;
  margin-left: 4px;
}

.footer-tip a:hover {
  text-decoration: underline;
}

:deep(.el-form-item__label) {
  font-weight: 500;
  color: #1d1d1f;
}

:deep(.el-input__wrapper) {
  border-radius: 8px;
  padding: 4px 12px;
}

:deep(.el-input__wrapper:focus-within) {
  box-shadow: 0 0 0 2px rgba(0, 0, 0, 0.1);
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .register-container {
    padding: 16px;
  }

  .register-card {
    width: 100%;
    max-width: 400px;
  }

  .card-header h2 {
    font-size: 22px;
  }

  .card-header {
    margin-bottom: 20px;
  }
}
</style>

<style scoped>
/* ===== study desk auth ===== */
.register-container {
  background: transparent;
}

.register-bg {
  background-color: var(--qf-paper);
  background-image:
    linear-gradient(var(--qf-grid) 1px, transparent 1px),
    linear-gradient(90deg, var(--qf-grid) 1px, transparent 1px);
  background-size: 24px 24px;
}

.register-card {
  position: relative;
  padding: 30px 32px;
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  box-shadow: none;
  background: var(--qf-surface);
}

.register-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 24px;
  width: 56px;
  height: 4px;
  background: var(--qf-accent);
}

.card-header h2 {
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.subtitle {
  color: var(--qf-muted);
}

.register-btn {
  border-radius: 3px;
  background: var(--qf-primary) !important;
  border-color: var(--qf-primary) !important;
}

.register-btn:hover:not(:disabled) {
  transform: none;
  box-shadow: none;
}

.footer-tip a {
  color: var(--qf-primary);
  font-weight: 700;
}

:deep(.el-form-item__label) {
  font-family: var(--qf-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--qf-muted);
}

:deep(.el-input__wrapper) {
  border-radius: 3px;
  padding: 4px 12px;
  box-shadow: 0 0 0 1px var(--qf-line) inset;
}

.code-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

.code-row .el-input {
  flex: 1;
}

.code-btn {
  flex-shrink: 0;
  min-width: 112px;
}
</style>