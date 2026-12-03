<template>
  <select
    class="language-selector"
    :class="{ 'language-selector--compact': compact }"
    :value="language"
    :aria-label="t('common.language')"
    :title="t('common.language')"
    @change="selectLanguage"
  >
    <option v-for="code in supportedLanguages" :key="code" :value="code" :lang="code">
      {{ t(`common.languageNames.${code}`) }}
    </option>
  </select>
</template>

<script setup>
import { language, setLanguage, supportedLanguages, t } from '@/i18n/index.js'

defineProps({ compact: Boolean })

/** Đổi ngôn ngữ từ lựa chọn của người dùng và giữ lựa chọn cho lần truy cập sau. */
function selectLanguage(event) {
  setLanguage(event.target.value)
}
</script>

<style scoped>
.language-selector {
  min-height: 36px;
  max-width: 100%;
  padding: 5px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  color: #1e293b;
  background: #fff;
  font: inherit;
  font-size: 0.875rem;
}
.language-selector--compact {
  font-size: 0.8rem;
}
</style>
