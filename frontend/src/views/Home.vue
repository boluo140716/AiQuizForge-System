<template>
  <div class="home-container">
    <!-- 侧边栏：笔记本 -->
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-mark">QF</span>
        <div class="brand-copy">
          <p class="brand-name">QuizForge</p>
        </div>
      </div>
      <p class="rail-label">笔记本</p>
      <el-button class="rail-add" type="primary" @click="showAddDialog">
        + 新建笔记本
      </el-button>
      <el-menu
        :default-active="String(store.currentNotebookId)"
        @select="handleSelect"
      >
        <el-menu-item index="">
          <span>全部笔记</span>
        </el-menu-item>
        <el-menu-item
          v-for="nb in validNotebooks"
          :key="nb.id"
          :index="String(nb.id)"
        >
          <span>{{ nb.name }}</span>
          <el-tag size="small" round>{{ nb.note_count }}</el-tag>
          <el-button
            size="small"
            type="danger"
            circle
            :icon="Delete"
            @click.stop="handleDelete(nb.id)"
            style="margin-left: auto"
          />
        </el-menu-item>
      </el-menu>
      <p v-if="validNotebooks.length === 0" class="rail-empty">
        暂无笔记本，请创建一个
      </p>
      <p class="rail-label rail-label-spaced">学习</p>
      <nav class="rail-nav">
        <router-link
          v-for="item in studyNavItems"
          :key="item.to"
          :to="item.to"
          class="rail-nav-item"
          :class="{ active: route.path === item.to }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
      </nav>
    </aside>

    <!-- 主内容区 -->
    <main class="main-content qf-canvas">
      <div class="workspace-bar">
        <div class="workspace-meta">
          <span class="workspace-dot"></span>
          <span class="workspace-text">学习工作空间</span>
        </div>
        <el-dropdown trigger="click" @command="handleCommand">
          <div class="user-info">
            <el-avatar :size="36" :src="userAvatar" class="user-avatar">
              {{ userInitial }}
            </el-avatar>
            <span class="username">{{ userDisplayName }}</span>
            <el-icon class="dropdown-arrow"><ArrowDown /></el-icon>
          </div>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="profile">
                <el-icon><User /></el-icon>
                个人主页
              </el-dropdown-item>
              <el-dropdown-item command="import">
                <el-icon><UploadFilled /></el-icon>
                导入 Markdown
              </el-dropdown-item>
              <el-dropdown-item command="export">
                <el-icon><Download /></el-icon>
                导出题目 CSV
              </el-dropdown-item>
              <el-dropdown-item divided command="logout">
                <el-icon><SwitchButton /></el-icon>
                退出登录
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>

      <router-view />
    </main>

    <!-- 导入 Markdown 的隐藏文件选择框 -->
    <input
      ref="importInput"
      type="file"
      accept=".md,.markdown,.txt"
      multiple
      class="hidden-input"
      @change="handleImport"
    />

    <!-- 新建笔记本对话框 -->
    <el-dialog v-model="dialogVisible" title="新建笔记本" width="420px" @closed="newNotebookName = ''">
      <el-input
        v-model="newNotebookName"
        placeholder="请输入笔记本名称"
        maxlength="60"
        show-word-limit
        clearable
        @keyup.enter="handleAdd"
      />
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleAdd">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useNotebookStore } from '@/stores/notebook'
import { Delete, User, ArrowDown, SwitchButton, List, Warning, TrendCharts, UploadFilled, Download } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getCurrentUser, importNotes, exportQuestions } from '@/api'
import axios from 'axios'

const store = useNotebookStore()
const router = useRouter()
const route = useRoute()

const dialogVisible = ref(false)
const newNotebookName = ref('')
const creating = ref(false)
const userName = ref('用户')
const userDisplayName = ref('')
const userEmail = ref('')
const userAvatar = ref('')

// 计算用户首字母（无头像时回退）
const userInitial = computed(() => {
  return userDisplayName.value?.charAt(0)?.toUpperCase() || 'U'
})

// 只渲染有效笔记本
const validNotebooks = computed(() =>
  store.notebooks.filter(n => n && n.id)
)

// 学习闭环的固定入口；导入/导出与自适应练习分别放在头像菜单和笔记列表工具栏
const studyNavItems = [
  { to: '/learning', label: '学习分析', icon: TrendCharts },
  { to: '/wrong-questions', label: '错题本', icon: Warning },
  { to: '/quiz-history', label: '答题历史', icon: List },
  { to: '/trash', label: '回收站', icon: Delete },
]

const importInput = ref(null)
const importing = ref(false)

const triggerImport = () => importInput.value?.click()

const handleImport = async (event) => {
  const files = Array.from(event.target.files || [])
  if (!files.length) return

  importing.value = true
  try {
    const formData = new FormData()
    files.forEach(file => formData.append('files', file))
    if (store.currentNotebookId) formData.append('notebook_id', store.currentNotebookId)
    const res = await importNotes(formData)
    ElMessage.success(`已导入 ${res.data.created} 篇笔记`)
    store.bumpNotesRevision()
  } catch (err) {
    ElMessage.error(err.response?.data?.detail || '导入失败')
  } finally {
    importing.value = false
    event.target.value = ''
  }
}

const handleExport = async () => {
  try {
    const res = await exportQuestions()
    const url = URL.createObjectURL(new Blob([res.data]))
    const link = document.createElement('a')
    link.href = url
    link.download = 'quizforge_questions.csv'
    link.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error('导出失败')
  }
}

onMounted(async () => {
  await store.fetchNotebooks()
  await fetchUserInfo()
})

// 获取用户信息
const fetchUserInfo = async () => {
  try {
    const res = await getCurrentUser()
    userName.value = res.data.username
    userDisplayName.value = res.data.display_name || res.data.username
    userEmail.value = res.data.email || ''
    userAvatar.value = res.data.avatar || ''
  } catch (e) {
    console.error('获取用户信息失败', e)
  }
}

const showAddDialog = () => {
  newNotebookName.value = ''
  dialogVisible.value = true
}

// 从后端校验错误里取出第一条可读提示（DRF 字段错误形如 {name: ["..."]}）
const errorMessageOf = (e) => {
  const data = e?.response?.data
  if (!data) return '创建失败，请检查网络后重试'
  if (typeof data === 'string') return data
  if (data.detail) return data.detail
  const first = Object.values(data)[0]
  if (Array.isArray(first) && first.length) return String(first[0])
  if (typeof first === 'string') return first
  return '创建失败，请稍后重试'
}

const handleAdd = async () => {
  const name = newNotebookName.value.trim()
  if (!name) {
    ElMessage.warning('请输入笔记本名称')
    return
  }
  if (creating.value) return
  // 先做本地重名校验，省一次请求，也避免"点了没反应"的错觉
  if (store.notebooks.some(n => n.name === name)) {
    ElMessage.warning('你已经有同名笔记本了，请换一个名字')
    return
  }
  creating.value = true
  try {
    await store.addNotebook(name)
    dialogVisible.value = false
    await store.fetchNotebooks()
    ElMessage.success('笔记本已创建')
  } catch (e) {
    // 显示后端的具体原因（如重名），而不是笼统的"稍后重试"
    ElMessage.error(errorMessageOf(e))
  } finally {
    creating.value = false
  }
}

const handleSelect = (id) => {
  if (id === '') {
    store.setCurrentNotebook(null)
    router.push('/notes')
  } else {
    store.setCurrentNotebook(Number(id))
    router.push(`/notes?notebook=${id}`)
  }
}

const handleDelete = async (id) => {
  const nb = store.notebooks.find(n => n.id === id)
  const wasCurrent = store.currentNotebookId === id || route.query.notebook === String(id)
  try {
    await ElMessageBox.confirm(
      `删除笔记本「${nb?.name || ''}」将把其中 ${nb?.note_count ?? 0} 篇笔记一并移入回收站，之后可以恢复。`,
      '删除笔记本',
      { confirmButtonText: '移入回收站', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await store.removeNotebook(id)
    ElMessage.success('已移入回收站，可在「回收站」恢复')
    if (wasCurrent) {
      router.push('/notes')
    }
  } catch {
    ElMessage.error('删除失败')
  }
}

// 用户菜单操作（学习闭环入口已统一放在侧边栏）
const handleCommand = async (cmd) => {
  if (cmd === 'profile') {
    router.push('/profile')
  } else if (cmd === 'import') {
    triggerImport()
  } else if (cmd === 'export') {
    await handleExport()
  } else if (cmd === 'logout') {
    try {
      await ElMessageBox.confirm('确定要退出登录吗？', '退出登录', {
        confirmButtonText: '确定', cancelButtonText: '取消', type: 'info'
      })
      localStorage.removeItem('access_token')
      localStorage.removeItem('refresh_token')
      delete axios.defaults.headers.common['Authorization']
      router.push('/login')
    } catch (e) {
      // 用户取消退出
    }
  }
}
</script>

<style scoped>
.home-container {
  display: flex;
  height: 100vh;
  background: #ffffff;
}

.sidebar {
  width: 280px;
  height: 100vh;
  padding: 20px 16px;
  overflow-y: auto;
  background: #ffffff;
  border-right: 1px solid #e0e0e0;
  box-shadow: 2px 0 8px rgba(0, 0, 0, 0.04);
}

.sidebar h3 {
  color: #1d1d1f;
  font-size: 20px;
  font-weight: 600;
  margin: 0 0 20px;
}

:deep(.el-dropdown-menu) {
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
}

:deep(.el-dropdown-menu__item) {
  color: #1d1d1f;
}

:deep(.el-dropdown-menu__item:hover) {
  background: rgba(0, 0, 0, 0.06);
  color: #1d1d1f;
}

.header-right {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 20px;
}

.header-right .user-info {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 16px;
  background: #1d1d1f;
  border-radius: 24px;
  cursor: pointer;
  transition: all 0.3s ease;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.header-right .user-info:hover {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.header-right .user-avatar {
  background: rgba(255, 255, 255, 0.3);
  color: #fff;
  font-weight: 600;
}

.header-right .username {
  font-size: 14px;
  color: #fff;
  font-weight: 500;
}

.header-right .dropdown-arrow {
  color: rgba(255, 255, 255, 0.9);
  font-size: 12px;
}

.sidebar :deep(.el-button) {
  background: #1d1d1f;
  border: none;
  color: #fff;
  font-weight: 500;
  border-radius: 16px;
  transition: all 0.3s ease;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.sidebar :deep(.el-button:hover) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.sidebar :deep(.el-menu) {
  background: transparent;
  border: none;
}

.sidebar :deep(.el-menu-item) {
  color: #86868b;
  border-radius: 16px;
  margin-bottom: 10px;
  transition: all 0.3s ease;
  padding: 14px 16px;
  background: #f5f5f7;
  display: flex;
  align-items: center;
  gap: 8px;
}

.sidebar :deep(.el-menu-item:hover),
.sidebar :deep(.el-menu-item.is-active) {
  background: #1d1d1f;
  color: #fff;
  transform: translateX(4px);
}

.sidebar :deep(.el-menu-item.is-active .el-tag) {
  background: rgba(255, 255, 255, 0.3);
  border-color: rgba(255, 255, 255, 0.4);
  color: #fff;
}

.sidebar :deep(.el-tag) {
  background: rgba(0, 0, 0, 0.06);
  border-color: rgba(0, 0, 0, 0.1);
  color: #86868b;
  font-weight: 500;
}

.sidebar :deep(.el-button.is-circle) {
  background: #fff;
  border: 1px solid #e0e0e0;
  color: #86868b;
  width: 34px;
  height: 34px;
  padding: 0;
  transition: all 0.3s ease;
}

.sidebar :deep(.el-menu-item:hover .el-button.is-circle),
.sidebar :deep(.el-menu-item.is-active .el-button.is-circle) {
  background: rgba(255, 255, 255, 0.3);
  border-color: rgba(255, 255, 255, 0.4);
  color: #fff;
}

.sidebar :deep(.el-button.is-circle:hover) {
  background: #fef2f2;
  border-color: #feb2b2;
  color: #f56565;
  transform: scale(1.1);
}

.sidebar :deep(.el-menu-item:hover .el-button.is-circle:hover),
.sidebar :deep(.el-menu-item.is-active .el-button.is-circle:hover) {
  background: rgba(245, 101, 101, 0.8);
  border-color: rgba(245, 101, 101, 0.8);
  color: #fff;
}

.sidebar p {
  color: #86868b;
}

.main-content {
  flex: 1;
  padding: 24px;
  overflow-y: auto;
  position: relative;
}

:deep(.el-dialog) {
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.12);
}

:deep(.el-input__wrapper) {
  border-radius: 8px;
  background: #fff;
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .home-container {
    flex-direction: column;
    height: auto;
    min-height: 100vh;
  }

  .sidebar {
    width: 100%;
    height: auto;
    max-height: 25vh;
    overflow-y: auto;
    padding: 16px;
    border-right: none;
    border-bottom: 1px solid #e0e0e0;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.04);
  }

  .sidebar h3 {
    font-size: 18px;
    margin-bottom: 12px;
  }

  .main-content {
    overflow-y: visible;
    padding: 16px;
  }

  .header-right {
    margin-bottom: 16px;
  }

  :deep(.el-dialog) {
    width: 92vw !important;
    max-width: 500px !important;
  }
}
</style>

<style scoped>
/* ===== Index-card study desk ===== */
.home-container {
  display: flex;
  height: 100vh;
  background: var(--qf-paper);
}

.sidebar {
  width: 256px;
  height: 100vh;
  padding: 22px 18px;
  overflow-y: auto;
  background: #f7f9f6;
  border-right: 1px solid var(--qf-line);
  box-shadow: none;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 18px;
  margin-bottom: 18px;
  border-bottom: 1px solid var(--qf-line);
}

.brand-mark {
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  background: var(--qf-ink);
  color: var(--qf-paper);
  font-family: var(--qf-mono);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.brand-name {
  margin: 0;
  font-size: 15px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--qf-ink);
}

.brand-sub {
  margin: 2px 0 0;
  font-family: var(--qf-mono);
  font-size: 9px;
  letter-spacing: 0.22em;
  color: var(--qf-muted);
}

.rail-label {
  margin: 0 0 10px;
  font-family: var(--qf-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.14em;
  color: var(--qf-muted);
}

.rail-add {
  width: 100%;
  margin-bottom: 12px;
  justify-content: flex-start;
}

.sidebar :deep(.el-menu) {
  background: transparent;
  border: none;
}

.sidebar :deep(.el-menu-item) {
  height: 42px;
  line-height: 42px;
  margin-bottom: 2px;
  padding: 0 10px !important;
  border-left: 2px solid transparent;
  border-radius: 0;
  color: var(--qf-ink-soft);
  font-size: 13px;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.sidebar :deep(.el-menu-item:hover) {
  background: var(--qf-primary-soft);
  color: var(--qf-primary);
}

.sidebar :deep(.el-menu-item.is-active) {
  background: var(--qf-primary-soft);
  border-left-color: var(--qf-primary);
  color: var(--qf-primary);
  font-weight: 700;
}

.sidebar :deep(.el-menu-item .el-tag) {
  margin-left: auto;
  margin-right: 6px;
}

.sidebar :deep(.el-button.is-circle) {
  width: 22px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  opacity: 0;
  transition: opacity 0.15s ease;
}

.sidebar :deep(.el-menu-item:hover .el-button.is-circle) {
  opacity: 1;
}

.rail-empty {
  margin: 14px 0 0;
  font-size: 12px;
  color: var(--qf-muted);
}

.rail-label-spaced {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--qf-line);
}

.rail-nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rail-nav-item {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 10px;
  border-left: 2px solid transparent;
  color: var(--qf-ink-soft);
  font-size: 13px;
  text-decoration: none;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.rail-nav-item:hover,
.rail-nav-item.active {
  background: var(--qf-primary-soft);
  color: var(--qf-primary);
}

.rail-nav-item.active {
  border-left-color: var(--qf-primary);
  font-weight: 700;
}

.hidden-input {
  display: none;
}

.main-content {
  flex: 1;
  min-width: 0;
  padding: 0 40px 48px;
  overflow-y: auto;
  position: relative;
}

.workspace-bar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 62px;
  margin: 0 -40px 28px;
  padding: 0 40px;
  border-bottom: 1px solid var(--qf-line);
  background: rgba(238, 241, 236, 0.92);
  backdrop-filter: blur(6px);
}

.workspace-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.workspace-dot {
  width: 7px;
  height: 7px;
  display: inline-block;
  background: var(--qf-accent);
}

.workspace-text {
  font-family: var(--qf-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--qf-muted);
}

.user-info {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 5px 10px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.user-info:hover {
  border-color: var(--qf-line);
  background: var(--qf-surface);
}

.user-avatar {
  background: var(--qf-primary);
  color: #fff;
  font-weight: 700;
}

.username {
  font-size: 13px;
  font-weight: 600;
  color: var(--qf-ink);
}

.dropdown-arrow {
  color: var(--qf-muted);
  font-size: 11px;
}

@media (max-width: 768px) {
  .home-container {
    flex-direction: column;
    height: auto;
    min-height: 100vh;
  }

  .sidebar {
    width: 100%;
    height: auto;
    max-height: 30vh;
    padding: 16px;
    border-right: none;
    border-bottom: 1px solid var(--qf-line);
  }

  .main-content {
    padding: 0 16px 32px;
  }

  .workspace-bar {
    height: 54px;
    margin: 0 -16px 20px;
    padding: 0 16px;
  }
}
</style>
