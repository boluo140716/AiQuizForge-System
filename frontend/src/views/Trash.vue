<template>
  <div class="trash-page">
    <div class="trash-head">
      <p class="qf-eyebrow">记录 / 回收站</p>
      <h2 class="qf-title">回收站</h2>
      <p class="trash-hint">
        删除的笔记与笔记本会保留在这里，可以随时恢复；彻底删除后无法找回。
      </p>
      <p class="trash-warning">
        彻底删除笔记本将级联删除其笔记、测验、答题记录、错题与掌握度数据，操作不可撤销。
      </p>
    </div>

    <div class="trash-toolbar">
      <el-input
        v-model="keyword"
        placeholder="搜索笔记本或笔记标题"
        clearable
        class="trash-search"
        @keyup.enter="load"
        @clear="load"
      />
      <el-button @click="load">搜索</el-button>
    </div>

    <el-card class="trash-card">
      <template #header>
        <div class="trash-card-header">
          <span>笔记本</span>
          <div class="trash-header-right">
            <span class="trash-count">{{ notebooks.length }} 个</span>
            <el-button
              size="small"
              :disabled="!nbSelection.length"
              @click="batchAction('notebooks', 'restore')"
            >批量恢复</el-button>
            <el-button
              size="small"
              type="danger"
              plain
              :disabled="!nbSelection.length"
              @click="batchAction('notebooks', 'purge')"
            >批量彻底删除</el-button>
          </div>
        </div>
      </template>
      <el-table v-if="notebooks.length" :data="notebooks" @selection-change="rows => nbSelection = rows">
        <el-table-column type="selection" width="46" />
        <el-table-column prop="name" label="名称" />
        <el-table-column label="含笔记" width="170">
          <template #default="{ row }">
            <span>{{ row.note_count }} 篇随本恢复</span>
            <div v-if="row.detached_note_count" class="detached-hint">
              另有 {{ row.detached_note_count }} 篇此前单独删除，需单独恢复
            </div>
          </template>
        </el-table-column>
        <el-table-column label="删除时间" width="200">
          <template #default="{ row }">{{ formatTime(row.deleted_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{ row }">
            <el-button size="small" @click="restore('notebooks', row)">恢复</el-button>
            <el-button size="small" type="danger" plain @click="purge('notebooks', row)">彻底删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="回收站里没有笔记本" :image-size="70" />
    </el-card>

    <el-card class="trash-card">
      <template #header>
        <div class="trash-card-header">
          <span>笔记</span>
          <div class="trash-header-right">
            <span class="trash-count">{{ notes.length }} 条</span>
            <el-button
              size="small"
              :disabled="!noteSelection.length"
              @click="batchAction('notes', 'restore')"
            >批量恢复</el-button>
            <el-button
              size="small"
              type="danger"
              plain
              :disabled="!noteSelection.length"
              @click="batchAction('notes', 'purge')"
            >批量彻底删除</el-button>
          </div>
        </div>
      </template>
      <el-table v-if="notes.length" :data="notes" @selection-change="rows => noteSelection = rows">
        <el-table-column type="selection" width="46" />
        <el-table-column prop="title" label="标题" />
        <el-table-column prop="notebook_name" label="原笔记本" width="160" />
        <el-table-column label="删除时间" width="200">
          <template #default="{ row }">{{ formatTime(row.deleted_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{ row }">
            <el-button size="small" @click="restore('notes', row)">恢复</el-button>
            <el-button size="small" type="danger" plain @click="purge('notes', row)">彻底删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="回收站里没有笔记" :image-size="70" />
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getTrash, restoreTrashItem, purgeTrashItem, batchTrash } from '@/api'

const notebooks = ref([])
const notes = ref([])
const nbSelection = ref([])
const noteSelection = ref([])
const keyword = ref('')

const formatTime = (value) => {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('zh-CN', { hour12: false })
}

const purgeMessage = (kind, name) => kind === 'notebooks'
  ? `「${name}」及其笔记、测验、答题记录、错题与掌握度数据将一并彻底删除，无法恢复，确定继续吗？`
  : `「${name}」彻底删除后无法恢复，关联答题记录也会删除，确定继续吗？`

const load = async () => {
  try {
    const params = keyword.value.trim() ? { q: keyword.value.trim() } : {}
    const res = await getTrash(params)
    notebooks.value = res.data.notebooks || []
    notes.value = res.data.notes || []
    nbSelection.value = []
    noteSelection.value = []
  } catch (e) {
    ElMessage.error('加载回收站失败')
  }
}

const restore = async (kind, row) => {
  try {
    await restoreTrashItem(kind, row.id)
    ElMessage.success(kind === 'notebooks' ? '笔记本及其同批笔记已恢复' : '笔记已恢复')
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '恢复失败')
  }
}

const purge = async (kind, row) => {
  const name = kind === 'notebooks' ? row.name : row.title
  try {
    await ElMessageBox.confirm(purgeMessage(kind, name), '彻底删除', {
      confirmButtonText: '彻底删除', cancelButtonText: '取消', type: 'error'
    })
  } catch {
    return
  }
  try {
    await purgeTrashItem(kind, row.id)
    ElMessage.success('已彻底删除')
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

const batchAction = async (kind, action) => {
  const rows = kind === 'notebooks' ? nbSelection.value : noteSelection.value
  const ids = rows.map(r => r.id)
  if (!ids.length) return
  if (action === 'purge') {
    try {
      await ElMessageBox.confirm(
        `已选 ${ids.length} 项${kind === 'notebooks' ? '笔记本（含其笔记、测验、答题、错题与掌握度数据）' : '笔记'}，彻底删除后无法恢复，确定继续吗？`,
        '批量彻底删除',
        { confirmButtonText: '彻底删除', cancelButtonText: '取消', type: 'error' }
      )
    } catch {
      return
    }
  }
  try {
    const res = await batchTrash(kind, action, ids)
    const ok = res.data.succeeded?.length || 0
    const failed = res.data.failed || []
    if (failed.length) {
      ElMessage.warning(`成功 ${ok} 项，失败 ${failed.length} 项：${failed[0].reason}`)
    } else {
      ElMessage.success(action === 'restore' ? `已恢复 ${ok} 项` : `已彻底删除 ${ok} 项`)
    }
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '批量操作失败')
  }
}

onMounted(load)
</script>

<style scoped>
.trash-page {
  padding: 24px 0;
}

.trash-head {
  margin-bottom: 24px;
}

.trash-hint {
  color: #8a938d;
  font-size: 13px;
  margin: 6px 0 0;
}

.trash-warning {
  color: #b47929;
  font-size: 12px;
  margin: 4px 0 0;
}

.trash-toolbar {
  display: flex;
  gap: 10px;
  margin-bottom: 16px;
}

.trash-search {
  max-width: 320px;
}

.trash-card {
  margin-bottom: 20px;
  border-radius: 4px;
}

.trash-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 700;
}

.trash-header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.trash-count {
  font-family: var(--qf-mono, monospace);
  font-size: 11px;
  color: var(--qf-muted, #8a938d);
  font-weight: 500;
}

.detached-hint {
  font-size: 11px;
  color: #b47929;
  line-height: 1.4;
  margin-top: 2px;
}
</style>
