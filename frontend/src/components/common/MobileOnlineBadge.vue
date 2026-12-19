<template>
  <span
    class="mobile-online-badge"
    role="img"
    :aria-label="t('contactUi.mobileOnline')"
    :title="t('contactUi.mobileOnline')"
  >
    <UiIcon name="mobile" width="16" height="16" stroke-width="2.75" />
  </span>
</template>

<script setup>
import UiIcon from '@/components/common/UiIcon.vue'
import { t } from '@/i18n/index.js'
</script>

<style scoped>
.mobile-online-badge {
  display: inline-grid;
  width: 22px;
  height: 22px;
  flex: none;
  place-items: center;
  vertical-align: middle;
  border: 1px solid #c5dafa;
  border-radius: 6px;
  background: #e9f1ff;
  color: #18549b;
}
</style>
