<template>
  <transition name="call-pop">
    <div v-if="isOpen" class="incoming-call-overlay">
      <div class="incoming-call-card">
        <!-- 1. Header tinh tế dạng badge nổi -->
        <div class="card-header">
          <div class="incoming-badge">
            <UiIcon name="phone-outline" class="incoming-badge-icon" />
            <span>{{
              t(
                callData?.isGroupInvitation || callData?.isGroupCall
                  ? 'incomingUi.groupTitle'
                  : 'incomingUi.title',
              )
            }}</span>
          </div>
        </div>

        <!-- 2. Avatar vòng tròn lớn với hiệu ứng sóng Radar Pulse -->
        <div class="avatar-wrapper">
          <div class="pulse-ring"></div>
          <div class="pulse-ring delay"></div>
          <div class="avatar-circle" :style="{ backgroundColor: avatarBg }">
            <UserAvatar
              :name="callerName"
              :email="callerEmail"
              :fallback-text="initials"
              size="org"
              transparent-fallback
            />
          </div>
        </div>

        <!-- 3. Thông tin người gọi đến -->
        <div class="caller-profile">
          <h1 class="caller-name">{{ callerName }}</h1>
          <div class="caller-info-pill">
            <span class="pill-ext">{{ t('callUi.extension', { extension: callerExt }) }}</span>
            <span v-if="callerDept" class="pill-divider">•</span>
            <span v-if="callerDept" class="pill-dept">{{ callerDept }}</span>
          </div>
        </div>

        <ul
          v-if="groupPreview.length"
          class="incoming-group-preview"
          :aria-label="t('incomingUi.groupPreview')"
        >
          <li
            v-for="member in rosterPreview.visibleMembers"
            :key="member.extension"
            class="incoming-group-member"
          >
            <UserAvatar
              class="incoming-member-avatar"
              :name="member.name"
              :email="member.email"
              size="org"
            />
            <span class="incoming-member-name" :title="member.name">{{ member.name }}</span>
          </li>
          <li v-if="rosterPreview.hiddenMemberCount" class="incoming-group-member">
            <button
              type="button"
              class="incoming-members-more"
              aria-haspopup="dialog"
              :aria-label="t('callUi.showMoreMembers', { count: rosterPreview.hiddenMemberCount })"
              @click="openMemberList"
            >
              {{ '+' + rosterPreview.hiddenMemberCount }}
            </button>
          </li>
        </ul>

        <p v-if="callData?.microphoneIssue" class="incoming-microphone-error" role="alert">
          {{ t(callData.microphoneIssue) }}
        </p>

        <!-- 4. Cặp nút tròn nổi chuẩn UX (Từ chối & Nghe máy) -->
        <div class="action-footer">
          <!-- Nút Từ chối -->
          <div class="action-btn-item">
            <button
              class="btn-circle btn-reject"
              :title="t('incomingUi.rejectTitle')"
              @click="handleReject"
            >
              <UiIcon name="reject" class="action-svg" />
            </button>
            <span class="action-text text-reject">{{ t('incomingUi.reject') }}</span>
          </div>

          <!-- Nút Nghe máy -->
          <div class="action-btn-item">
            <button
              class="btn-circle btn-accept"
              :title="t('incomingUi.answer')"
              :disabled="callData?.checkingMicrophone"
              :aria-busy="Boolean(callData?.checkingMicrophone)"
              @click="handleAccept"
            >
              <div class="btn-pulse-wave"></div>
              <LoadingIndicator v-if="callData?.checkingMicrophone" class="action-svg" />
              <UiIcon v-else name="phone-outline" class="action-svg" />
            </button>
            <span class="action-text text-accept">{{ t('incomingUi.answer') }}</span>
          </div>
        </div>

        <dialog
          ref="memberDialog"
          class="incoming-member-dialog"
          :aria-label="t('incomingUi.groupPreview')"
          @close="clearMemberList"
        >
          <header class="incoming-member-dialog-header">
            <h2>{{ t('incomingUi.groupPreview') }}</h2>
            <button type="button" :aria-label="t('common.close')" @click="closeMemberList">
              <UiIcon name="close" />
            </button>
          </header>
          <ul v-if="memberListOpen" class="incoming-member-list">
            <li v-for="member in groupPreview" :key="member.extension">
              <UserAvatar
                class="incoming-member-avatar"
                :name="member.name"
                :email="member.email"
                size="org"
              />
              <span>{{ member.name }}</span>
            </li>
          </ul>
        </dialog>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import { computed, ref, watch, onUnmounted } from 'vue'
import { callToneService } from '@/services/audio/audioService.js'
import { getAvatarInitials, getAvatarColor } from '@/utils/avatar.js'
import { getCallRosterPreview, INCOMING_RING_TIMEOUT_MS } from '@/utils/callPolicy.js'

const props = defineProps({
  isOpen: {
    type: Boolean,
    default: false,
  },
  callData: {
    type: Object,
    default: () => ({}),
  },
  groupPreview: { type: Array, default: () => [] },
})

const emit = defineEmits(['accept', 'reject', 'timeout'])

const memberDialog = ref(null)
const memberListOpen = ref(false)

/** Tính bốn ô xem trước của đồng nghiệp. Avatar lớn của người gọi nằm ngoài hàng này. */
const rosterPreview = computed(() => getCallRosterPreview(props.groupPreview))

/** Mở danh sách lời mời, dùng dialog native để hỗ trợ bàn phím và đóng bằng Escape. */
function openMemberList() {
  if (!memberDialog.value || memberDialog.value.open) return
  memberListOpen.value = true
  memberDialog.value.showModal()
}

/** Dỡ danh sách khi đóng để chỉ tải avatar ngoài phần xem trước khi cần. */
function clearMemberList() {
  memberListOpen.value = false
}

/** Đóng danh sách khi người nhận muốn quay về màn nghe hoặc cuộc gọi kết thúc. */
function closeMemberList() {
  if (memberDialog.value?.open) memberDialog.value.close()
  clearMemberList()
}

/** Trích tên hiển thị người gọi đến, fallback sang số máy lẻ khi thiếu tên. */
function resolveCallerName() {
  const ext = props.callData?.extension || props.callData?.number
  return (
    props.callData?.name ||
    props.callData?.remote_name ||
    (ext ? t('callUi.extension', { extension: ext }) : t('incomingUi.unknownCaller'))
  )
}

/** Lấy tên người gọi đến phản ứng theo dữ liệu phiên gọi hiện tại. */
const callerName = computed(resolveCallerName)

/** Đọc máy lẻ thực tế của cuộc gọi đến; thiếu dữ liệu thì để trống thay vì tự điền số mẫu. */
const callerExt = computed(() => props.callData?.extension || props.callData?.number || '')

/** Hiển thị phòng ban thật khi hồ sơ người gọi đã có dữ liệu. */
const callerDept = computed(function resolveCallerDepartment() {
  return String(props.callData?.dept || '').trim()
})

/** Email người gọi đến dùng để lấy ảnh đại diện nếu có trong danh bạ. */
const callerEmail = computed(() => props.callData?.peerEmail || props.callData?.email || '')

/** Tính chữ viết tắt cho avatar của người gọi đến bằng helper dùng chung. */
const initials = computed(() => getAvatarInitials(callerName.value))

/** Tính màu avatar ổn định của người gọi đến từ tên hiển thị bằng helper dùng chung. */
const avatarBg = computed(() => getAvatarColor(callerName.value))

let ringTimer = null
let hasActiveRingtone = false

/** Dọn hẹn giờ timeout và chỉ dừng chuông đến khi modal thực sự đang phát chuông để tránh cắt âm báo cúp máy. */
function clearIncomingRingState() {
  clearTimeout(ringTimer)
  ringTimer = null
  if (hasActiveRingtone) {
    hasActiveRingtone = false
    callToneService.stopIncomingRingtone()
  }
}

/** Phát yêu cầu nghe máy, giữ chuông và hẹn giờ cho tới khi service xác nhận có thể trả lời. */
function handleAccept() {
  emit('accept', props.callData)
}

/** Phát yêu cầu từ chối lên App/service và dừng chuông đến; âm báo cúp máy do CallService phát một lần. */
function handleReject() {
  clearIncomingRingState()
  closeMemberList()
  emit('reject', props.callData)
}

/** Báo cuộc gọi đến hết thời gian chờ để App/service ghi nhận missed, dọn nhánh và phát âm báo một lần. */
function handleTimeout() {
  clearIncomingRingState()
  closeMemberList()
  emit('timeout', props.callData)
}

/** Bật hoặc tắt chuông báo cuộc gọi đến và đặt hẹn giờ nhỡ 30 giây khi modal mở. */
function handleIncomingModalVisibility(isModalOpen) {
  clearTimeout(ringTimer)
  ringTimer = null
  if (isModalOpen) {
    hasActiveRingtone = true
    callToneService.startIncomingRingtone()
    // Tự động chuyển thành cuộc gọi nhỡ nếu đổ chuông quá 30 giây.
    ringTimer = setTimeout(handleTimeout, INCOMING_RING_TIMEOUT_MS)
  } else {
    clearIncomingRingState()
    closeMemberList()
  }
}

watch(() => props.isOpen, handleIncomingModalVisibility, { immediate: true })
watch(() => props.callData, closeMemberList)

/** Thu hồi bộ đếm đổ chuông và dừng chuông nếu modal bị unmount trong lúc đang đổ chuông. */
function cleanupIncomingModalOnUnmount() {
  clearIncomingRingState()
  closeMemberList()
}

onUnmounted(cleanupIncomingModalOnUnmount)
</script>

<style scoped>
.incoming-call-overlay {
  position: fixed;
  inset: 0;
  background-color: rgba(15, 23, 42, 0.65);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  z-index: 9999;
}

.incoming-call-card {
  width: 100%;
  max-width: 376px;
  max-height: calc(100dvh - 24px);
  overflow-y: auto;
  background: #ffffff;
  border-radius: 28px;
  padding: 28px 24px 32px 24px;
  box-shadow: 0 25px 60px -15px rgba(0, 0, 0, 0.35);
  display: flex;
  flex-direction: column;
  align-items: center;
  animation: cardIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
  box-sizing: border-box;
}

@keyframes cardIn {
  from {
    transform: scale(0.92) translateY(24px);
    opacity: 0;
  }
  to {
    transform: scale(1) translateY(0);
    opacity: 1;
  }
}

/* 1. Card Header */
.card-header {
  width: 100%;
  display: flex;
  justify-content: center;
  margin-bottom: 20px;
}

.incoming-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 0.76rem;
  font-weight: 700;
  letter-spacing: 0.8px;
  padding: 5px 14px;
  border-radius: 20px;
}

.incoming-badge-icon {
  width: 14px;
  height: 14px;
  animation: badgeShake 1.2s ease-in-out infinite;
}

@keyframes badgeShake {
  0%,
  100% {
    transform: rotate(0deg);
  }
  20% {
    transform: rotate(-15deg);
  }
  40% {
    transform: rotate(15deg);
  }
  60% {
    transform: rotate(-10deg);
  }
  80% {
    transform: rotate(10deg);
  }
}

/* 2. Avatar Wrapper với Radar Pulse */
.avatar-wrapper {
  position: relative;
  width: 120px;
  height: 120px;
  flex-shrink: 0;
  margin: 0 auto 18px auto;
  display: flex;
  align-items: center;
  justify-content: center;
}

.avatar-circle {
  width: 90px;
  height: 90px;
  border-radius: 50%;
  border: 3px solid #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-size: 2rem;
  font-weight: 800;
  letter-spacing: 1px;
  z-index: 2;
  box-shadow: 0 10px 25px -5px rgba(37, 99, 235, 0.4);
}

.pulse-ring {
  position: absolute;
  width: 100%;
  height: 100%;
  border-radius: 50%;
  border: 2px solid #3b82f6;
  animation: pulseEffect 2s cubic-bezier(0.215, 0.61, 0.355, 1) infinite;
  opacity: 0;
  z-index: 1;
}

.pulse-ring.delay {
  animation-delay: 1s;
}

@keyframes pulseEffect {
  0% {
    transform: scale(0.75);
    opacity: 0.8;
  }
  100% {
    transform: scale(1.35);
    opacity: 0;
  }
}

/* 3. Thông tin người gọi */
.caller-profile {
  text-align: center;
  width: 100%;
  margin-bottom: 28px;
}

.incoming-group-preview {
  display: flex;
  flex-shrink: 0;
  justify-content: center;
  gap: 6px;
  width: 100%;
  margin: -12px 0 24px;
  padding: 2px 2px 8px;
  list-style: none;
}

.incoming-group-member {
  display: grid;
  flex: 0 0 calc((100% - 18px) / 4);
  align-content: start;
  justify-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 0.75rem;
}

.incoming-group-member .incoming-member-avatar,
.incoming-members-more {
  width: min(44px, 100%);
  height: auto;
  aspect-ratio: 1;
}

.incoming-members-more,
.incoming-member-dialog-header button {
  display: inline-grid;
  place-items: center;
  padding: 0;
  border: 1px solid #93baf0;
  border-radius: 50%;
  background: #eaf3ff;
  color: #1d4ed8;
  font: inherit;
  font-weight: 700;
  cursor: pointer;
}

.incoming-members-more:hover,
.incoming-member-dialog-header button:hover {
  background: #dbeafe;
}

.incoming-members-more:focus-visible,
.incoming-member-dialog-header button:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.incoming-member-avatar {
  width: 44px;
  height: 44px;
  color: #fff;
  font-size: 0.8rem;
  font-weight: 700;
}

.incoming-member-name {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
  line-height: 1.25;
  text-align: center;
}

.incoming-member-dialog {
  box-sizing: border-box;
  width: min(340px, calc(100% - 32px));
  max-height: min(440px, calc(100dvh - 32px));
  margin: auto;
  padding: 16px;
  overflow: auto;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  background: #fff;
  color: #1e293b;
  box-shadow: 0 16px 48px rgb(15 23 42 / 30%);
}

.incoming-member-dialog::backdrop {
  background: rgb(15 23 42 / 45%);
}

.incoming-member-dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.incoming-member-dialog-header h2 {
  margin: 0;
  font-size: 1rem;
}

.incoming-member-dialog-header button {
  flex: 0 0 32px;
  height: 32px;
}

.incoming-member-list {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.incoming-member-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  overflow-wrap: anywhere;
}

.incoming-member-list .incoming-member-avatar {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
}

.caller-name {
  font-size: 1.35rem;
  font-weight: 800;
  color: #0f172a;
  margin: 0 0 8px 0;
  line-height: 1.3;
}

.caller-info-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #f1f5f9;
  padding: 4px 12px;
  border-radius: 14px;
  font-size: 0.8rem;
  color: #475569;
  font-weight: 600;
  margin-bottom: 6px;
}

.pill-divider {
  color: #94a3b8;
}

/* 4. Chân Card: Cặp nút tròn nổi */
.incoming-microphone-error {
  width: 100%;
  margin: 4px 0 12px;
  padding: 9px 12px;
  border-radius: 10px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 0.85rem;
  line-height: 1.45;
  text-align: center;
}

.action-footer {
  width: 100%;
  display: flex;
  flex-shrink: 0;
  justify-content: space-around;
  align-items: center;
  padding: 0 10px;
}

.action-btn-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.btn-circle {
  width: 62px;
  height: 62px;
  border-radius: 50%;
  border: none;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
  box-shadow: 0 8px 20px -4px rgba(0, 0, 0, 0.2);
}

.btn-circle:hover {
  transform: scale(1.08);
}

.btn-circle:active {
  transform: scale(0.96);
}

.btn-reject {
  background: linear-gradient(135deg, #ef4444, #dc2626);
  color: #ffffff;
  box-shadow: 0 8px 20px -4px rgba(239, 68, 68, 0.45);
}

.btn-reject:hover {
  background: linear-gradient(135deg, #dc2626, #b91c1c);
  box-shadow: 0 10px 24px -4px rgba(220, 38, 38, 0.6);
}

.btn-accept {
  background: linear-gradient(135deg, #10b981, #059669);
  color: #ffffff;
  box-shadow: 0 8px 20px -4px rgba(16, 185, 129, 0.45);
}

.btn-accept:disabled {
  opacity: 0.65;
  cursor: wait;
}

.btn-accept:hover:not(:disabled) {
  background: linear-gradient(135deg, #059669, #047857);
  box-shadow: 0 10px 24px -4px rgba(5, 150, 105, 0.6);
}

.btn-pulse-wave {
  position: absolute;
  inset: -6px;
  border-radius: 50%;
  border: 2px solid #10b981;
  animation: answerPulse 1.6s ease-out infinite;
  pointer-events: none;
}

@keyframes answerPulse {
  0% {
    transform: scale(0.9);
    opacity: 0.9;
  }
  100% {
    transform: scale(1.3);
    opacity: 0;
  }
}

.action-svg {
  width: 26px;
  height: 26px;
  z-index: 2;
}

.action-text {
  font-size: 0.82rem;
  font-weight: 700;
  letter-spacing: 0.3px;
}

.text-reject {
  color: #ef4444;
}

.text-accept {
  color: #059669;
}

/* Transition Modal */
.call-pop-enter-active,
.call-pop-leave-active {
  transition:
    opacity 0.25s ease,
    transform 0.25s ease;
}

.call-pop-enter-from,
.call-pop-leave-to {
  opacity: 0;
}
</style>
