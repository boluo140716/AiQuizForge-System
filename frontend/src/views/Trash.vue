<template>
  <div class="trash-page">
    <div class="trash-head">
      <p class="qf-eyebrow">记录 / 回收站</p>
      <h2 class="qf-title">回收站</h2>
      <p class="trash-hint">
        删除的笔记与笔记本会保留在这里，可以随时恢复；彻底删除后无法找回。
      </p>
    </div>

    <el-card class="trash-card">
      <template #header>
        <div class="trash-card-header">
          <span>笔记本</span>
          <span class="trash-count">{{ notebooks.length }} 个</span>
        </div>
      </template>
      <el-table v-if="notebooks.length" :data="notebooks">
        <el-table-column prop="name" label="名称" />
        <el-table-column prop="note_count" label="含笔记" width="100" />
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
          <span class="trash-count">{{ notes.length }} 条</span>
        </div>
      </template>
      <el-table v-if="notes.length" :data="notes">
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
import { getTrash, restoreTrashItem, purgeTrashItem } from '@/api'

const notebooks = ref([])
const notes = ref([])

const formatTime = (value) => {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('zh-CN', { hour12: false })
}

const load = async () => {
  try {
    const res = await getTrash()
    notebooks.value = res.data.notebooks || []
    notes.value = res.data.notes || []
  } catch (e) {
    ElMessage.error('加载回收站失败')
  }
}

const restore = async (kind, row) => {
  try {
    await restoreTrashItem(kind, row.id)
    ElMessage.success(kind === 'notebooks' ? '笔记本及其笔记已恢复' : '笔记已恢复')
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '恢复失败')
  }
}

const purge = async (kind, row) => {
  const name = kind === 'notebooks' ? row.name : row.title
  try {
    await ElMessageBox.confirm(
      `「${name}」彻底删除后无法恢复，确定继续吗？`,
      '彻底删除',
      { confirmButtonText: '彻底删除', cancelButtonText: '取消', type: 'error' }
    )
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

.trash-count {
  font-family: var(--qf-mono, monospace);
  font-size: 11px;
  color: var(--qf-muted, #8a938d);
  font-weight: 500;
}
</style>
