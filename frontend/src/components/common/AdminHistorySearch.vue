<template>
  <form class="admin-history-search" role="search" @submit.prevent="submitSearch">
    <SearchInput
      v-model="draft"
      class="admin-history-search-input"
      :maxlength="160"
      :label="t('admin.historySearchPlaceholder')"
      @clear="submitSearch"
    />
    <button type="submit">{{ t('admin.search') }}</button>
  </form>
</template>

<script setup>
import { ref } from 'vue'
import SearchInput from '@/components/common/SearchInput.vue'
import { useDebouncedSearch } from '@/composables/useDebouncedSearch.js'
import { t } from '@/i18n/index.js'

/** Khôi phục từ khóa đã áp dụng khi quay lại tab lịch sử. */
const props = defineProps({ keyword: { type: String, default: '' } })
const emit = defineEmits(['search'])
const draft = ref(props.keyword)

/** Yêu cầu View đọc lại lịch sử khi từ khóa khác với bộ lọc đang áp dụng. */
function applySearch(keyword) {
  if (keyword !== props.keyword) emit('search', keyword)
}

const { submitSearch } = useDebouncedSearch(draft, applySearch)
</script>

<style scoped>
.admin-history-search {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}

.admin-history-search-input {
  --search-input-height: 38px;
  --search-input-radius: 8px;
  flex: 1 1 220px;
  min-width: min(100%, 220px);
  max-width: 440px;
}

.admin-history-search > button {
  min-height: 38px;
  padding: 7px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font: inherit;
  background: #1d4ed8;
  color: #fff;
  cursor: pointer;
}
</style>
