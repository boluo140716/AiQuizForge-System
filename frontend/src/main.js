import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import './styles/theme.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import router from './router'
import axios from 'axios'
import { clearAccessToken, getAccessToken, refreshAccessToken } from './auth'

// 请求拦截器：附加内存中的 access token
axios.interceptors.request.use(config => {
  const token = getAccessToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
}, error => Promise.reject(error))

// 响应拦截器：401 时静默刷新 token
let isRefreshing = false
let failedQueue = []

const processQueue = (error, token = null) => {
  failedQueue.forEach(prom => {
    if (error) {
      prom.reject(error)
    } else {
      prom.resolve(token)
    }
  })
  failedQueue = []
}

// 这些接口的 401 属于业务失败（密码错误、验证码错误等），不能触发刷新/跳转
const isAuthPublicUrl = (url = '') =>
  url.includes('/auth/token/refresh/') ||
  url.includes('/auth/login/') ||
  url.includes('/auth/register/') ||
  url.includes('/auth/email-code/') ||
  url.includes('/auth/password-reset/')

// 令牌彻底失效：清空内存令牌并整页回登录页（顺带清空 Pinia 中的旧用户数据）
const redirectToLogin = () => {
  clearAccessToken()
  if (window.location.pathname !== '/login') {
    window.location.replace('/login?expired=1')
  }
}

axios.interceptors.response.use(
  response => response,
  async error => {
    const originalRequest = error.config || {}
    const status = error.response?.status

    if (status === 401 && !isAuthPublicUrl(originalRequest.url) && !originalRequest._retry) {
      if (isRefreshing) {
        // 已有刷新在途：排队，等新令牌后重放
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject })
        }).then(token => {
          originalRequest.headers = originalRequest.headers || {}
          originalRequest.headers.Authorization = `Bearer ${token}`
          return axios(originalRequest)
        })
      }

      originalRequest._retry = true
      isRefreshing = true

      try {
        const newAccess = await refreshAccessToken()
        originalRequest.headers = originalRequest.headers || {}
        originalRequest.headers.Authorization = `Bearer ${newAccess}`
        processQueue(null, newAccess)
        return axios(originalRequest)
      } catch (refreshError) {
        processQueue(refreshError, null)
        redirectToLogin()
        return Promise.reject(refreshError)
      } finally {
        isRefreshing = false
      }
    }

    return Promise.reject(error)
  }
)

const app = createApp(App)

// 注册所有图标
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.use(createPinia())
app.use(router)
app.use(ElementPlus, { size: 'default' })
app.mount('#app')
