<template>
  <nav
    v-if="history?.pages > 1"
    class="admin-history-pager"
    :aria-label="t('admin.historyPagination')"
  >
    <button
      type="button"
      :disabled="loading || history.page === 1"
      @click="$emit('change-page', history.page - 1)"
    >
      {{ t('admin.historyPrevious') }}
    </button>
    <span aria-live="polite">
      {{ t('admin.historyPage', { page: history.page, pages: history.pages }) }}
    </span>
    <button
      type="button"
      :disabled="loading || history.page === history.pages"
      @click="$emit('change-page', history.page + 1)"
    >
      {{ t('admin.historyNext') }}
    </button>
  </nav>
</template>

<script setup>
import { t } from '@/i18n/index.js'

/** Nhận số trang hiện tại từ AdminView và phát yêu cầu đổi trang khi bấm nút. */
defineProps({
  history: { type: Object, default: null },
  loading: Boolean,
})
defineEmits(['change-page'])
</script>

<style scoped>
.admin-history-pager {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-top: 16px;
  color: #475569;
  font-size: 0.875rem;
}

.admin-history-pager button {
  padding: 7px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #334155;
  cursor: pointer;
  font: inherit;
}

.admin-history-pager button:hover:not(:disabled) {
  background: #eff6ff;
  border-color: #93c5fd;
}

.admin-history-pager button:disabled {
  opacity: 0.5;
  cursor: default;
}
</style>
