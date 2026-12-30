<template>
  <div class="reset-page">
    <div class="reset-card">
      <p class="qf-eyebrow">账户 / 找回密码</p>
      <h2>重置密码</h2>
      <p class="subtitle">通过注册邮箱验证身份</p>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @keyup.enter="handleSubmit"
      >
        <el-form-item label="注册邮箱" prop="email">
          <el-input
            v-model="form.email"
            placeholder="请输入注册时填写的邮箱"
            :prefix-icon="Message"
            clearable
            autofocus
          />
        </el-form-item>

        <el-form-item label="邮箱验证码" prop="code">
          <div class="code-row">
            <el-input
              v-model="form.code"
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

        <el-form-item label="新密码" prop="new_password">
          <el-input
            v-model="form.new_password"
            type="password"
            show-password
            placeholder="请输入新密码（至少 8 位）"
            :prefix-icon="Lock"
            clearable
          />
        </el-form-item>

        <el-form-item label="确认新密码" prop="new_password2">
          <el-input
            v-model="form.new_password2"
            type="password"
            show-password
            placeholder="请再次输入新密码"
            :prefix-icon="Lock"
            clearable
          />
        </el-form-item>

        <el-form-item>
          <el-button
            type="primary"
            class="submit-btn"
            :loading="submitting"
            :disabled="submitting"
            @click="handleSubmit"
          >
            {{ submitting ? '提交中...' : '重置密码' }}
          </el-button>
        </el-form-item>
      </el-form>

      <div class="footer-tip">
        想起密码了？<router-link to="/login">返回登录</router-link>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { Message, Lock } from '@element-plus/icons-vue'

const router = useRouter()
const formRef = ref(null)
const sendingCode = ref(false)
const submitting = ref(false)
const countdown = ref(0)
let countdownTimer = null

const form = reactive({
  email: '',
  code: '',
  new_password: '',
  new_password2: ''
})

const validatePassword2 = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请再次输入新密码'))
  } else if (value !== form.new_password) {
    callback(new Error('两次输入的新密码不一致'))
  } else {
    callback()
  }
}

const rules = {
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '请输入正确的邮箱格式', trigger: 'blur' }
  ],
  code: [
    { required: true, message: '请输入邮箱验证码', trigger: 'blur' },
    { len: 6, message: '验证码为 6 位数字', trigger: 'blur' }
  ],
  new_password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 8, message: '密码至少需要 8 位', trigger: 'blur' }
  ],
  new_password2: [{ validator: validatePassword2, trigger: 'blur' }]
}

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
    const res = await axios.post('/api/v1/auth/password-reset/request/', { email })
    ElMessage.success(res.data?.detail || '验证码已发送')
    startCountdown(60)
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '验证码发送失败，请稍后重试')
  } finally {
    sendingCode.value = false
  }
}

const handleSubmit = async () => {
  if (!formRef.value) return
  await formRef.value.validate(async (valid) => {
    if (!valid) return
    submitting.value = true
    try {
      const res = await axios.post('/api/v1/auth/password-reset/confirm/', {
        email: form.email.trim(),
        code: form.code.trim(),
        new_password: form.new_password,
        new_password2: form.new_password2
      })
      ElMessage.success(res.data?.detail || '密码已重置，请使用新密码登录')
      router.push('/login')
    } catch (error) {
      ElMessage.error(error.response?.data?.detail || '重置失败，请检查验证码后重试')
    } finally {
      submitting.value = false
    }
  })
}
</script>

<style scoped>
.reset-page {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 100vh;
  padding: 24px;
  background-color: var(--qf-paper);
  background-image:
    linear-gradient(var(--qf-grid) 1px, transparent 1px),
    linear-gradient(90deg, var(--qf-grid) 1px, transparent 1px);
  background-size: 24px 24px;
}

.reset-card {
  position: relative;
  width: min(420px, 100%);
  padding: 30px 32px;
  background: var(--qf-surface);
  border: 1px solid var(--qf-line);
  border-radius: 3px;
}

.reset-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 24px;
  width: 56px;
  height: 4px;
  background: var(--qf-accent);
}

.reset-card h2 {
  margin: 0 0 6px;
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -0.03em;
  color: var(--qf-ink);
}

.subtitle {
  margin: 0 0 24px;
  color: var(--qf-muted);
  font-size: 13px;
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

.submit-btn {
  width: 100%;
  height: 44px;
  border-radius: 3px;
  background: var(--qf-primary) !important;
  border-color: var(--qf-primary) !important;
}

.footer-tip {
  margin-top: 18px;
  text-align: center;
  font-size: 13px;
  color: var(--qf-muted);
}

.footer-tip a {
  margin-left: 4px;
  color: var(--qf-primary);
  font-weight: 700;
  text-decoration: none;
}

.footer-tip a:hover {
  text-decoration: underline;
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
</style>
