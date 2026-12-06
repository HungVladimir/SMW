<template>
  <span
    class="contact-presence-dot"
    :class="presenceClass"
    :title="label"
    :role="label ? 'img' : undefined"
    :aria-label="label"
    :aria-hidden="label ? undefined : 'true'"
  ></span>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import { computed } from 'vue'

const props = defineProps({ status: String, connectivityOnly: Boolean })
const onlineStates = new Set(['online', 'busy', 'ringing', 'dnd', 'away'])

/** Phân biệt đổ chuông và đang gọi trên Web. Thẻ Admin chỉ biểu thị có kết nối hay không. */
const presenceClass = computed(function getPresenceClass() {
  if (!props.connectivityOnly) {
    if (props.status === 'ringing') return 'is-ringing'
    if (props.status === 'busy') return 'is-busy'
  }
  return onlineStates.has(props.status) ? 'is-online' : ''
})

/** Mô tả chấm bằng chữ để biết trạng thái dù không phân biệt được màu. */
const label = computed(function getPresenceLabel() {
  if (presenceClass.value === 'is-ringing') return t('logic.presence.ringing')
  if (presenceClass.value === 'is-busy') return t('logic.presence.busy')
  if (presenceClass.value === 'is-online') return t('presenceUi.online')
  if (props.status === 'offline' || props.status === 'unavailable') return t('presenceUi.offline')
  return undefined
})
</script>

<style scoped>
.contact-presence-dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  flex-shrink: 0;
  border-radius: 50%;
  background: #94a3b8;
}

.contact-presence-dot.is-online {
  background: #22c55e;
}

/* Chấm xanh dương kèm hiệu ứng tỏa vòng sáng xanh lá khi liên hệ đang đổ chuông (khớp bản gốc). */
.contact-presence-dot.is-ringing {
  background: #3b82f6;
  animation: contact-presence-pulse-ring 1s infinite;
}

@keyframes contact-presence-pulse-ring {
  0% {
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.4);
  }
  70% {
    box-shadow: 0 0 0 12px rgba(16, 185, 129, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0);
  }
}

.contact-presence-dot.is-busy {
  background: #ef4444;
}
</style>
