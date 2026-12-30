import { defineStore } from 'pinia'
import { getCurrentUser } from '@/api'

// 全局用户资料：顶栏头像/昵称与个人主页共享，修改后立即同步
export const useUserStore = defineStore('user', {
  state: () => ({
    profile: null,
    loaded: false
  }),

  getters: {
    displayName: (state) => state.profile?.display_name || state.profile?.username || '用户',
    avatar: (state) => state.profile?.avatar || '',
    initial: (state) => (state.profile?.username || 'U').charAt(0).toUpperCase()
  },

  actions: {
    async fetch() {
      const res = await getCurrentUser()
      this.setProfile(res.data)
      return res.data
    },

    setProfile(data) {
      this.profile = data || null
      this.loaded = true
    },

    clear() {
      this.profile = null
      this.loaded = false
    }
  }
})
