<template>
  <form class="admin-history-search" role="search" @submit.prevent="submitSearch">
    <input
      v-model="draft"
      type="text"
      inputmode="search"
      enterkeyhint="search"
      maxlength="160"
      :aria-label="t('admin.historySearchPlaceholder')"
      :placeholder="t('admin.historySearchPlaceholder')"
    />
    <button type="submit">{{ t('admin.search') }}</button>
    <button v-if="draft || keyword" class="secondary" type="button" @click="clearSearch">
      {{ t('admin.historyClearSearch') }}
    </button>
  </form>
</template>

<script setup>
import { ref } from 'vue'
import { t } from '@/i18n/index.js'

/** Khôi phục từ khóa đã áp dụng khi quay lại tab lịch sử. */
const props = defineProps({ keyword: { type: String, default: '' } })
const emit = defineEmits(['search'])
const draft = ref(props.keyword)

/** Chuẩn hóa từ khóa khi bấm Tìm kiếm hoặc nhấn Enter. */
function submitSearch() {
  draft.value = draft.value.trim()
  emit('search', draft.value)
}

/** Xóa từ khóa để View hiển thị lại lịch sử đầy đủ từ trang đầu. */
function clearSearch() {
  draft.value = ''
  emit('search', '')
}
</script>

<style scoped>
.admin-history-search {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}

.admin-history-search input,
.admin-history-search button {
  min-height: 38px;
  padding: 7px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font: inherit;
}

.admin-history-search input {
  flex: 1 1 220px;
  min-width: min(100%, 220px);
  max-width: 440px;
}

.admin-history-search button {
  background: #1d4ed8;
  color: #fff;
  cursor: pointer;
}

.admin-history-search .secondary {
  background: #fff;
  color: #334155;
}
</style>
