<template>
  <div role="status" aria-live="polite" aria-atomic="true">
    <Transition name="slide-fade">
      <div v-if="message" class="toast-notification" :class="type">
        <UiIcon v-if="type === 'success'" name="check" />
        <span>{{ message }}</span>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import UiIcon from './UiIcon.vue'
import { logger } from '@/services/common/loggerService.js'

const message = ref('')
const type = ref('info')
let timer

/** Ẩn toast sau khi hết thời gian hiển thị, giữ nguyên bố cục của màn bên dưới. */
function clearToastMessage() {
  message.value = ''
}

/** Hiển thị thông báo mới nhất trong 4 giây và ghi các lỗi/cảnh báo ra Console trình duyệt. */
function handleToastEvent(event) {
  if (!event.detail?.message) return
  const toastMessage = event.detail.message
  const toastType = event.detail.type || 'info'
  message.value = toastMessage
  type.value = toastType
  if (toastType === 'error') {
    logger.error('UI', toastMessage)
  } else if (toastType === 'warning') {
    logger.warn('UI', toastMessage)
  }
  clearTimeout(timer)
  timer = setTimeout(clearToastMessage, 4000)
}

/** Đăng ký một bộ hiển thị toast chung khi vỏ ứng dụng được dựng. */
function startListening() {
  window.addEventListener('app-toast', handleToastEvent)
}

/** Hủy listener và timer khi vỏ ứng dụng bị gỡ. */
function stopListening() {
  window.removeEventListener('app-toast', handleToastEvent)
  clearTimeout(timer)
}

onMounted(startListening)
onUnmounted(stopListening)
</script>

<style scoped>
.toast-notification {
  position: fixed;
  top: 70px;
  right: 24px;
  z-index: 9999;
  display: flex;
  align-items: center;
  gap: 10px;
  box-sizing: border-box;
  width: max-content;
  max-width: min(440px, calc(100vw - 48px));
  padding: 12px 20px;
  border-radius: 8px;
  background: #1e293b;
  color: #fff;
  box-shadow: 0 8px 24px #0003;
  font-size: 0.9rem;
  font-weight: 500;
  line-height: 1.45;
  pointer-events: none;
  overflow-wrap: anywhere;
}

.toast-notification .ui-icon {
  flex: none;
  width: 18px;
  height: 18px;
}

.toast-notification.info {
  background: #0369a1;
}

.toast-notification.success {
  background: #047857;
}

.toast-notification.warning {
  background: #92400e;
}

.toast-notification.error {
  background: #b91c1c;
}

.slide-fade-enter-active,
.slide-fade-leave-active {
  transition:
    transform 180ms ease-out,
    opacity 180ms ease-out;
}

.slide-fade-enter-from,
.slide-fade-leave-to {
  transform: translateY(-6px);
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .slide-fade-enter-active,
  .slide-fade-leave-active {
    transition: none;
  }
}
</style>
