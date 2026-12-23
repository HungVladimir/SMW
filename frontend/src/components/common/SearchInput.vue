<template>
  <div class="search-input">
    <UiIcon name="search-outline" />
    <input
      :id="inputId"
      ref="input"
      v-model="keyword"
      type="search"
      inputmode="search"
      :aria-label="label"
      :placeholder="placeholder ?? label"
      :maxlength="maxlength"
      :disabled="disabled"
      @keydown.esc="clearWithEscape"
    />
    <button
      v-if="keyword && !disabled"
      type="button"
      class="search-input-clear"
      :aria-label="t('common.clearSearch')"
      :title="t('common.clearSearch')"
      @click="clearSearch"
    >
      <UiIcon name="close" width="16" height="16" />
    </button>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import UiIcon from '@/components/common/UiIcon.vue'
import { t } from '@/i18n/index.js'

defineProps({
  inputId: { type: String, default: undefined },
  label: { type: String, required: true },
  placeholder: { type: String, default: undefined },
  maxlength: { type: Number, default: undefined },
  disabled: Boolean,
})
const keyword = defineModel({ type: String, required: true })
const emit = defineEmits(['clear'])
const input = ref(null)

/** Xóa từ khóa và trả focus về ô nhập khi nút X biến mất. */
function clearSearch() {
  keyword.value = ''
  emit('clear')
  input.value?.focus()
}

/** Cho Escape xóa từ khóa. Khi ô trống, giữ hành vi bàn phím của khung bên ngoài. */
function clearWithEscape(event) {
  if (!keyword.value || event.isComposing) return
  event.preventDefault()
  event.stopPropagation()
  clearSearch()
}
</script>

<style scoped>
.search-input {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: var(--search-input-height, 40px);
  padding: 0 12px;
  border: 1px solid #cbd5e1;
  border-radius: var(--search-input-radius, 20px);
  background: #fff;
}

.search-input:focus-within {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px #dbeafe;
}

.search-input > svg {
  flex: none;
}

.search-input input {
  flex: 1;
  min-width: 0;
  padding: 8px 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: var(--search-input-font-size, 0.88rem);
}

.search-input input::-webkit-search-cancel-button {
  display: none;
}

.search-input-clear {
  display: inline-grid;
  flex: 0 0 28px;
  place-items: center;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #b91c1c;
  cursor: pointer;
}

.search-input-clear:hover {
  background: #fee2e2;
  color: #991b1b;
}

.search-input-clear:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}
</style>
