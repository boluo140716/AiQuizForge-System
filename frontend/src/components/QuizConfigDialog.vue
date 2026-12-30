<template>
  <el-dialog
    :model-value="modelValue"
    title="生成测验"
    width="460px"
    @update:model-value="close"
    @open="reset"
  >
    <el-form label-position="top">
      <el-form-item label="题目总数">
        <el-slider
          v-model="total"
          :min="1"
          :max="10"
          :step="1"
          show-stops
          :marks="{ 1: '1', 5: '5', 10: '10' }"
          @input="onTotalChange"
        />
      </el-form-item>
      <el-form-item label="题型分配（分别指定数量，合计自动等于题目总数）">
        <div class="type-rows">
          <div v-for="t in TYPES" :key="t.value" class="type-row">
            <span class="type-name">{{ t.label }}</span>
            <el-input-number
              v-model="counts[t.value]"
              :min="0"
              :max="total"
              size="small"
              controls-position="right"
              @change="onTypeChange(t.value)"
            />
          </div>
          <p class="type-sum" :class="{ bad: sum !== total }">
            合计 {{ sum }} / {{ total }} 题
          </p>
        </div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="close(false)">取消</el-button>
      <el-button type="primary" :disabled="sum !== total || total < 1" @click="submit">
        开始生成
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, reactive, computed } from 'vue'

const TYPES = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'true_false', label: '判断题' },
]

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  initialCount: { type: Number, default: 5 },
  initialCounts: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue', 'submit'])

const total = ref(5)
const counts = reactive({ single: 5, multiple: 0, true_false: 0 })
const sum = computed(() => counts.single + counts.multiple + counts.true_false)

const clampTotal = (v) => Math.min(10, Math.max(1, Math.round(Number(v) || 5)))

// 总数变化时：多选/判断超出新总数则依次削减，剩余名额全给单选
const fitToTotal = (target) => {
  if (counts.multiple + counts.true_false > target) {
    const over = counts.multiple + counts.true_false - target
    const cutTf = Math.min(counts.true_false, over)
    counts.true_false -= cutTf
    counts.multiple = Math.max(0, counts.multiple - (over - cutTf))
  }
  counts.single = target - counts.multiple - counts.true_false
}

const reset = () => {
  const target = clampTotal(props.initialCount)
  const init = props.initialCounts || {}
  const s = Math.max(0, Number(init.single) || 0)
  const m = Math.max(0, Number(init.multiple) || 0)
  const tf = Math.max(0, Number(init.true_false) || 0)
  total.value = target
  if (s + m + tf === target) {
    counts.single = s
    counts.multiple = m
    counts.true_false = tf
  } else {
    counts.single = 0
    counts.multiple = 0
    counts.true_false = 0
    fitToTotal(target)
  }
}

const onTotalChange = (val) => {
  total.value = clampTotal(val)
  fitToTotal(total.value)
}

// 手动改某个题型数量时，自动用单选补足（或让出）差额，保证合计恒等于总数
const onTypeChange = (type) => {
  if (type === 'single') {
    const room = Math.max(0, total.value - counts.multiple - counts.true_false)
    counts.single = Math.min(Math.max(0, counts.single), room)
    return
  }
  const other = type === 'multiple' ? counts.true_false : counts.multiple
  const maxVal = Math.max(0, total.value - other)
  if (counts[type] > maxVal) counts[type] = maxVal
  counts.single = total.value - other - counts[type]
}

const close = (visible) => emit('update:modelValue', !!visible)

const submit = () => {
  if (sum.value !== total.value || total.value < 1) return
  emit('submit', {
    count: total.value,
    typeCounts: { ...counts },
  })
}
</script>

<style scoped>
.type-rows {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.type-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.type-name {
  font-size: 14px;
  color: #1d1d1f;
}

.type-sum {
  margin: 2px 0 0;
  font-size: 12px;
  color: #14584a;
}

.type-sum.bad {
  color: #f56c6c;
}
</style>
