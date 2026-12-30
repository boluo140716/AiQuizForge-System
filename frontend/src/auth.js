import axios from 'axios'

// access token 只保存在内存中，不写入 localStorage；refresh token 由后端 httpOnly Cookie 保存
let accessToken = null
let bootstrapPromise = null

export const getAccessToken = () => accessToken

export const setAccessToken = (token) => {
  accessToken = token || null
}

export const clearAccessToken = () => {
  accessToken = null
}

// 用 httpOnly refresh cookie 换新的 access（后端同时轮换 refresh cookie）
export const refreshAccessToken = async () => {
  const res = await axios.post('/api/v1/auth/token/refresh/', {})
  if (!res.data?.access) {
    throw new Error('刷新令牌响应缺少 access')
  }
  accessToken = res.data.access
  return accessToken
}

// 应用启动 / 路由跳转前尝试用 Cookie 恢复会话；并发调用只发一次
export const ensureAuthReady = () => {
  if (accessToken) return Promise.resolve(true)
  if (!bootstrapPromise) {
    bootstrapPromise = refreshAccessToken()
      .then(() => true)
      .catch(() => false)
      .finally(() => {
        bootstrapPromise = null
      })
  }
  return bootstrapPromise
}

// 调用后端登出：吊销当前 access/refresh 并清除 Cookie
export const logout = async () => {
  try {
    await axios.post('/api/v1/auth/logout/', {})
  } catch (e) {
    // 令牌已失效也按登出处理
  }
  accessToken = null
}
