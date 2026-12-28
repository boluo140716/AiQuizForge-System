import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import './styles/theme.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import router from './router'
import axios from 'axios'

// 请求拦截器：自动附加 token
axios.interceptors.request.use(config => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
}, error => Promise.reject(error))

// 响应拦截器：401 时尝试静默刷新 token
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

const isRefreshUrl = (url = '') => url.includes('/auth/token/refresh/')

// 令牌彻底失效：清空本地令牌并回到登录页（带上过期标记，登录页提示一次）
const redirectToLogin = () => {
  localStorage.removeItem('access_token')
  localStorage.removeItem('refresh_token')
  delete axios.defaults.headers.common['Authorization']
  if (router.currentRoute.value.path !== '/login') {
    router.replace({ path: '/login', query: { expired: '1' } }).catch(() => {
      window.location.href = '/login?expired=1'
    })
  }
}

axios.interceptors.response.use(
  response => response,
  async error => {
    const originalRequest = error.config || {}
    const status = error.response?.status

    // 刷新令牌接口自身 401 时不能再进刷新流程，否则会排队等待自己而死锁
    if (status === 401 && !isRefreshUrl(originalRequest.url) && !originalRequest._retry) {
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

      const refreshToken = localStorage.getItem('refresh_token')
      if (!refreshToken) {
        isRefreshing = false
        processQueue(error, null)
        redirectToLogin()
        return Promise.reject(error)
      }

      try {
        const res = await axios.post('/api/v1/auth/token/refresh/', {
          refresh: refreshToken
        })
        const newAccess = res.data.access
        localStorage.setItem('access_token', newAccess)
        if (res.data.refresh) {
          localStorage.setItem('refresh_token', res.data.refresh)
        }
        axios.defaults.headers.common['Authorization'] = `Bearer ${newAccess}`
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
