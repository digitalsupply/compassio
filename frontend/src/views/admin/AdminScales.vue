<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { scalesApi } from '@/api/services'
import type { ScaleDefOut } from '@/types'

const scales = ref<ScaleDefOut[]>([])
const loading = ref(false)
const syncing = ref(false)
const uploading = ref<Record<string, boolean>>({})

// 角色/学段标签：管理员在题目库页直接看出每个量表面向谁。
const AUDIENCE_LABELS: Record<string, string> = {
  primary_g4: '小学四年级',
  junior: '初中',
  senior: '高中',
  college: '大学',
  teacher: '教师'
}

function audienceText(audience: string[] | undefined): string {
  if (!audience || !audience.length) return '—'
  return audience.map((a) => AUDIENCE_LABELS[a] || a).join(' / ')
}

function roleText(audience: string[] | undefined): string {
  if (!audience) return '—'
  if (audience.includes('teacher')) return '教师'
  return '学生'
}

async function load() {
  loading.value = true
  try {
    const res = await scalesApi.list()
    scales.value = res.data
  } finally {
    loading.value = false
  }
}

async function onFileChange(e: Event, scale_id: string) {
  const target = e.target as HTMLInputElement
  if (!target.files || !target.files[0]) return
  const file = target.files[0]
  uploading.value[scale_id] = true
  try {
    const res = await scalesApi.reload(scale_id, file)
    ElMessage.success(`${res.data.scale_id} 已更新至 ${res.data.version}`)
    await load()
  } catch (err: any) {
    ElMessage.error(err.response?.data?.detail || '替换失败')
  } finally {
    uploading.value[scale_id] = false
    target.value = ''
  }
}

onMounted(load)

async function syncScales() {
  syncing.value = true
  try {
    const res = await scalesApi.sync()
    if (res.data.added.length) {
      ElMessage.success(`已补充 ${res.data.added.length} 套内置量表：${res.data.added.join('、')}`)
    } else {
      ElMessage.info(`内置量表已全部同步（共 ${res.data.total} 套）`)
    }
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '同步失败')
  } finally {
    syncing.value = false
  }
}
</script>

<template>
  <div class="page">
    <h2 class="page-title">题目库管理</h2>
    <el-card shadow="never" v-loading="loading">
      <div class="toolbar">
        <span class="toolbar-hint">
          学生端只显示数据库里已装载的量表；发布新镜像或恢复数据库后，可点此补齐内置量表。
        </span>
        <el-button type="primary" plain :loading="syncing" @click="syncScales">
          同步内置题目库
        </el-button>
      </div>
      <el-table :data="scales" border>
        <el-table-column prop="scale_id" label="量表 ID" width="120" />
        <el-table-column prop="name" label="名称" min-width="220" />
        <el-table-column label="适用角色" width="110">
          <template #default="{ row }">
            <el-tag :type="roleText(row.audience) === '教师' ? 'warning' : 'success'" size="small">
              {{ roleText(row.audience) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="适用学段" min-width="180">
          <template #default="{ row }">{{ audienceText(row.audience) }}</template>
        </el-table-column>
        <el-table-column prop="version" label="版本" width="100" />
        <el-table-column prop="item_count" label="题目数" width="90" />
        <el-table-column prop="loaded_at" label="加载时间" width="180">
          <template #default="{ row }">
            {{ new Date(row.loaded_at).toLocaleString('zh-CN') }}
          </template>
        </el-table-column>
        <el-table-column label="替换上传" width="180">
          <template #default="{ row }">
            <input
              type="file"
              accept=".json"
              @change="onFileChange($event, row.scale_id)"
              :disabled="uploading[row.scale_id]"
            />
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="scales.length === 0" description="暂无题目库" />
    </el-card>
  </div>
</template>

<style scoped>
.page {
  max-width: 1000px;
  margin: 0 auto;
}
.page-title {
  margin-bottom: 20px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.toolbar-hint {
  color: #6b7280;
  font-size: 13px;
  line-height: 1.5;
}
</style>
