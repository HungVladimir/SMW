<template>
  <details
    ref="menu"
    class="language-selector"
    :class="{ 'language-selector--compact': compact, 'language-selector--dark': dark }"
    @keydown.esc.stop.prevent="closeAndFocus"
    @focusout="closeWhenFocusLeaves"
  >
    <summary
      ref="trigger"
      class="language-selector__trigger"
      :aria-label="`${t('common.language')}: ${t(`common.languageNames.${language}`)}`"
    >
      <span>{{ compact ? language.toUpperCase() : t(`common.languageNames.${language}`) }}</span>
      <span class="language-selector__chevron" aria-hidden="true"></span>
    </summary>
    <ul class="language-selector__menu" :aria-label="t('common.language')">
      <li v-for="code in supportedLanguages" :key="code">
        <button
          type="button"
          class="language-selector__option"
          :aria-pressed="code === language"
          :lang="code"
          @click="selectLanguage(code)"
        >
          {{ t(`common.languageNames.${code}`) }}
          <UiIcon v-if="code === language" name="check" aria-hidden="true" />
        </button>
      </li>
    </ul>
  </details>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import '@/assets/shell-theme.css'
import UiIcon from '@/components/common/UiIcon.vue'
import { language, setLanguage, supportedLanguages, t } from '@/i18n/index.js'

defineProps({ compact: Boolean, dark: Boolean })

const menu = ref(null)
const trigger = ref(null)

/** Đóng menu và trả focus về nút khi chọn ngôn ngữ hoặc bấm Escape. */
function closeAndFocus() {
  if (!menu.value?.open) return
  menu.value.open = false
  trigger.value?.focus()
}

/** Đổi ngôn ngữ trong trang và lưu lựa chọn cho lần truy cập sau. */
function selectLanguage(code) {
  setLanguage(code)
  closeAndFocus()
}

/** Đóng menu khi người dùng chuyển focus hoặc bấm ra khỏi bộ chọn. */
function closeWhenFocusLeaves(event) {
  const target = event.type === 'focusout' ? event.relatedTarget : event.target
  if (target && menu.value?.open && !menu.value.contains(target)) menu.value.open = false
}

/** Theo dõi thao tác bấm ngoài menu trong thời gian component còn tồn tại. */
function listenForOutsideClick() {
  document.addEventListener('pointerdown', closeWhenFocusLeaves)
}

/** Gỡ listener khi rời màn hình để menu đã hủy không còn xử lý thao tác. */
function stopListeningForOutsideClick() {
  document.removeEventListener('pointerdown', closeWhenFocusLeaves)
}

onMounted(listenForOutsideClick)
onUnmounted(stopListeningForOutsideClick)
</script>

<style scoped>
.language-selector {
  --language-text: #1e3a5f;
  --language-trigger-bg: #f8fafc;
  --language-menu-bg: #fff;
  --language-border: #cbd5e1;
  --language-hover-bg: #eff6ff;
  --language-selected-bg: #dbeafe;
  --language-selected-text: #1d4ed8;
  --language-focus: #2563eb;
  position: relative;
  flex: none;
  color: var(--language-text);
  font-size: 0.875rem;
}

.language-selector--dark {
  --language-text: var(--shell-text);
  --language-trigger-bg: var(--shell-control-bg);
  --language-menu-bg: var(--shell-control-bg);
  --language-border: var(--shell-control-border);
  --language-hover-bg: var(--shell-control-hover-bg);
  --language-selected-bg: var(--shell-control-hover-bg);
  --language-selected-text: var(--shell-control-selected-text);
  --language-focus: var(--shell-accent);
}

.language-selector__trigger {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 36px;
  padding: 0 10px;
  border: 1px solid var(--language-border);
  border-radius: 9px;
  background: var(--language-trigger-bg);
  font-weight: 650;
  cursor: pointer;
  list-style: none;
}

.language-selector__trigger::-webkit-details-marker {
  display: none;
}

.language-selector--compact .language-selector__trigger {
  min-width: 46px;
  font-size: 0.8rem;
}

.language-selector__chevron {
  width: 6px;
  height: 6px;
  border-right: 1.5px solid currentColor;
  border-bottom: 1.5px solid currentColor;
  transform: translateY(-2px) rotate(45deg);
}

.language-selector__menu {
  position: absolute;
  z-index: 20;
  inset-inline-end: 0;
  top: calc(100% + 6px);
  min-width: 132px;
  margin: 0;
  padding: 4px;
  border: 1px solid var(--language-border);
  border-radius: 10px;
  background: var(--language-menu-bg);
  box-shadow: 0 8px 22px #0f172a29;
  list-style: none;
}

.language-selector__option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-height: 36px;
  padding: 5px 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: start;
  white-space: nowrap;
  cursor: pointer;
}

.language-selector__option:hover,
.language-selector__trigger:hover {
  background: var(--language-hover-bg);
}

.language-selector[open] .language-selector__trigger,
.language-selector__option[aria-pressed='true'] {
  background: var(--language-selected-bg);
  color: var(--language-selected-text);
  font-weight: 650;
}

.language-selector[open] .language-selector__trigger {
  border-color: var(--language-focus);
}

.language-selector__trigger:focus-visible,
.language-selector__option:focus-visible {
  outline: 2px solid var(--language-focus);
  outline-offset: 1px;
}

@media (max-width: 500px) {
  .language-selector--compact .language-selector__trigger {
    gap: 6px;
    min-height: 32px;
    padding-inline: 7px;
  }
}
</style>
