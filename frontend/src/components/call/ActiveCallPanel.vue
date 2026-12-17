<template>
  <section class="status-col" :class="{ 'is-active-call': isCalling, 'is-idle': !isCalling }">
    <div class="call-status-box inCall" :class="{ isRinging: callStatus === 'ringing' }">
      <!-- Giao diện Đầy đủ khi Đang Gọi -->
      <div class="status-full-content">
        <div class="caller-details">
          <h2 v-if="isCalling && isGroupCall" class="caller-title">{{ groupTitle }}</h2>
          <p class="duration-text" :class="{ ringingText: callStatus === 'ringing' }">
            <LoadingIndicator v-if="callStatus === 'answering'">{{
              durationText
            }}</LoadingIndicator>
            <template v-else>{{ durationText }}</template>
          </p>
          <TransitionGroup
            v-if="callMembers.length"
            tag="ul"
            name="call-roster"
            class="call-member-row"
            :class="{ 'is-pair': !isGroupCall }"
            :aria-label="t('callUi.memberList')"
          >
            <li
              v-for="member in rosterPreview.visibleMembers"
              :key="member.key"
              class="call-member"
              :class="{
                'is-ringing-peer': !isGroupCall && callStatus === 'ringing' && !member.self,
                'is-audio-active': showsAudioActivity(member),
                'is-pending-invite': member.pending,
              }"
            >
              <UserAvatar
                class="call-member-avatar"
                :name="member.name"
                :email="member.email"
                size="org"
              />
              <span class="call-member-name" :title="member.label">{{ member.label }}</span>
            </li>
            <li v-if="rosterPreview.hiddenMemberCount" key="more" class="call-member">
              <button
                type="button"
                class="call-members-more"
                aria-haspopup="dialog"
                :aria-label="
                  t('callUi.showMoreMembers', { count: rosterPreview.hiddenMemberCount })
                "
                @click="openMemberList"
              >
                {{ '+' + rosterPreview.hiddenMemberCount }}
              </button>
            </li>
          </TransitionGroup>
          <div v-if="pendingRingingMembers.length > 0" class="group-pending-summary-text">
            <UiIcon name="hourglass" class="connecting-pulse-dot" />
            {{ t('callUi.invitingMembers', { members: pendingRingingMembers.join(', ') }) }}
          </div>
        </div>

        <!-- Hàng nút điều khiển cuộc gọi (chỉ hiển thị khi đang có cuộc gọi hoạt động) -->
        <div class="controls-row">
          <!-- Nút Tắt/Bật Micro (Mute) -->
          <button
            class="control-btn"
            :class="{ active: isMuted, muted: isMuted }"
            :disabled="!isCalling"
            :title="isMuted ? t('callUi.unmute') : t('callUi.mute')"
            @click="$emit('mute')"
          >
            <UiIcon name="microphone" v-if="!isMuted" class="ctrl-svg-icon" />
            <UiIcon name="microphone-off" v-else class="ctrl-svg-icon" />
          </button>

          <!-- Nút Thêm người vào cuộc gọi (Add Member) -->
          <button
            class="control-btn btn-add-member"
            :disabled="!canAddParticipant"
            :title="t('callUi.inviteMember')"
            @click="$emit('add-participant')"
          >
            <UiIcon name="user-plus" class="ctrl-svg-icon" />
          </button>

          <!-- Nút Cúp máy (Hangup) -->
          <button
            class="control-btn btn-hangup"
            :disabled="!isCalling"
            :title="t('callUi.hangup')"
            @click="$emit('hangup')"
          >
            <UiIcon name="hangup" class="ctrl-svg-icon hangup-svg" />
          </button>
        </div>
      </div>
    </div>
    <dialog
      ref="memberDialog"
      class="call-member-dialog"
      :aria-label="t('callUi.memberList')"
      @close="clearMemberList"
    >
      <header class="call-member-dialog-header">
        <h2>{{ t('callUi.memberList') }}</h2>
        <button type="button" :aria-label="t('common.close')" @click="closeMemberList">
          <UiIcon name="close" />
        </button>
      </header>
      <ul v-if="memberListOpen" class="call-member-list">
        <li v-for="member in callMembers" :key="member.key">
          <UserAvatar
            class="call-member-avatar"
            :name="member.name"
            :email="member.email"
            size="org"
          />
          <span>{{ member.label }}</span>
        </li>
      </ul>
    </dialog>
  </section>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import { computed, onDeactivated, ref, watch } from 'vue'
import {
  getCallRosterPreview,
  isGroupCallDisplayed,
  normalizeExtension,
} from '@/utils/callPolicy.js'
import { resolveCallParticipantName } from '@/utils/contactMapper.js'

/** Khung trình bày cuộc gọi; chỉ phát lệnh lên view, không gọi SDK/API. */
const props = defineProps({
  call: { type: Object, default: null },
  group: { type: Object, required: true },
  contacts: { type: Array, required: true },
  myExtension: { type: String, default: '' },
  myName: { type: String, default: '' },
  myEmail: { type: String, default: '' },
  durationText: { type: String, default: '00:00' },
  canAddParticipant: { type: Boolean, default: false },
  ownAudioActive: Boolean,
  peerAudioActive: Boolean,
})
defineEmits(['mute', 'hangup', 'add-participant'])

const memberDialog = ref(null)
const memberListOpen = ref(false)

/** Mở danh sách đầy đủ bằng dialog native để trình duyệt quản lý Escape và tiêu điểm bàn phím. */
function openMemberList() {
  if (!memberDialog.value || memberDialog.value.open) return
  memberListOpen.value = true
  memberDialog.value.showModal()
}

/** Đóng danh sách khi người dùng bấm đóng, kết thúc cuộc gọi hoặc rời màn gọi. */
function closeMemberList() {
  if (memberDialog.value?.open) memberDialog.value.close()
  clearMemberList()
}

/** Gỡ nội dung để ảnh của các thành viên ngoài hàng chính chỉ được tải khi mở danh sách. */
function clearMemberList() {
  memberListOpen.value = false
}
/** Cho biết có cuộc gọi đang được quản lý để bật/tắt vùng đàm thoại và chặn thao tác gọi chồng. */
const isCalling = computed(() => Boolean(props.call))
/**
 * Lấy trạng thái hiện tại của cuộc gọi; dùng idle khi chưa có cuộc gọi để giao diện hiển thị đúng
 * nhánh.
 */
const callStatus = computed(() => props.call?.status || 'idle')
/** Đọc trạng thái tắt microphone của cuộc gọi để đồng bộ biểu tượng và nút điều khiển. */
const isMuted = computed(() => Boolean(props.call?.isMuted))
/** Tìm liên hệ theo máy lẻ trong dữ liệu được truyền vào component, không phát sinh request API. */
function findContact(extension, expectedUuid) {
  if (!extension) return null
  /** Khi cuộc gọi có UUID, chỉ dùng hồ sơ danh bạ của đúng người để tránh ghép ảnh cũ của máy lẻ. */
  function matchesCallMember(contact) {
    return (
      normalizeExtension(contact.number) === extension &&
      (!expectedUuid || contact.uuid === expectedUuid)
    )
  }
  return props.contacts.find(matchesCallMember)
}

/** Chọn giao diện theo cách bắt đầu cuộc gọi và kết quả ghép hội nghị. */
const isGroupCall = computed(function readGroupMode() {
  return isGroupCallDisplayed(props.call, props.group)
})

/** Chỉ hiện avatar người được mời trên màn của người bấm gọi nhóm đã lưu. */
const showsSavedGroupRoster = computed(function readSavedGroupMode() {
  return Boolean(props.call?.savedGroupName && props.group.isGroupHost)
})

/** Dùng danh sách đã xác nhận để phân biệt avatar đang chờ và số người đã vào. */
const connectedExtensions = computed(function readConnectedExtensions() {
  const connected =
    props.call?.groupConnectedExtensions || props.group.groupConnectedExtensions || []
  return new Set(connected.map(normalizeExtension))
})

/** Đọc danh sách mời còn hiệu lực, theo thứ tự ban đầu để ảnh không đổi chỗ khi nghe máy. */
const savedGroupInvitees = computed(function readSavedGroupInvitees() {
  if (!showsSavedGroupRoster.value) return []
  const participants =
    props.call.groupParticipantExtensions || props.group.groupParticipantExtensions || []
  const myExtension = normalizeExtension(props.myExtension)
  /** Bỏ chính mình vì khung nhóm đã lưu hiển thị các liên hệ mà chủ phòng gọi tới. */
  function isInvitee(extension) {
    return Boolean(extension) && extension !== myExtension
  }
  return [...new Set(participants.map(normalizeExtension))].filter(isInvitee)
})

/** Tiêu đề chỉ đếm người đã kết nối, kể cả khi avatar của người đang chờ vẫn có trên màn. */
const groupTitle = computed(function readGroupTitle() {
  const name = props.call?.savedGroupName || t('callUi.groupCall')
  let count = connectedExtensions.value.size
  if (showsSavedGroupRoster.value) {
    /** Đếm các liên hệ trong nhóm đã trả lời và được xác nhận. */
    function hasConnected(extension) {
      return connectedExtensions.value.has(extension)
    }
    count = savedGroupInvitees.value.filter(hasConnected).length
  }
  return count ? t('callUi.groupTitle', { name, count }) : name
})

/** Chỉ bật viền của đúng phía trong cuộc gọi 1–1, tắt ngay viền mic khi người dùng mute. */
function showsAudioActivity(member) {
  if (isGroupCall.value || callStatus.value !== 'connected') return false
  return member.self ? !isMuted.value && props.ownAudioActive : props.peerAudioActive
}

/** Dùng số làm nhãn dự phòng, chỉ lấy phần máy lẻ nếu SDK cung cấp cả địa chỉ kết nối. */
function formatMemberExtension(value) {
  const number = normalizeExtension(value).replace(/^sips?:/i, '')
  return /^[+*#\d -]+$/.test(number)
    ? t('callUi.extension', { extension: number })
    : t('logic.calls.recipient')
}

/** Tạo dữ liệu hiển thị cho thành viên nhóm từ máy lẻ. Thiếu hồ sơ thì dùng nhãn máy lẻ. */
function buildGroupMember(extension) {
  const contact = findContact(extension)
  const name = resolveCallParticipantName(contact)
  return {
    key: extension,
    name,
    email: contact?.email,
    label: name || formatMemberExtension(extension),
    pending: showsSavedGroupRoster.value && !connectedExtensions.value.has(extension),
  }
}

/** Hiện người được gọi trong nhóm đã lưu; các cuộc gọi khác dùng danh sách đã kết nối. */
const callMembers = computed(function buildCallMembers() {
  if (!props.call) return []
  if (showsSavedGroupRoster.value) return savedGroupInvitees.value.map(buildGroupMember)
  const myExtension = normalizeExtension(props.myExtension)
  const self = {
    key: 'self',
    self: true,
    name: props.myName || t('callUi.you'),
    email: props.myEmail,
    label: t('callUi.you'),
  }
  if (isGroupCall.value) {
    /** Nhận ra máy lẻ của mình để đặt avatar đầu hàng theo góc nhìn của từng người. */
    function isCurrentUser(extension) {
      return extension === myExtension
    }
    /** Tách các thành viên bên kia, đồng thời bỏ máy lẻ trống khỏi danh sách hiển thị. */
    function isOtherMember(extension) {
      return Boolean(extension) && !isCurrentUser(extension)
    }
    const extensions = [...connectedExtensions.value]
    const others = extensions.filter(isOtherMember).map(buildGroupMember)
    return extensions.some(isCurrentUser) ? [self, ...others] : others
  }

  const extension = normalizeExtension(props.call.number).replace(/^sips?:/i, '')
  const peer = findContact(extension, props.call.peerUuid)
  const name = resolveCallParticipantName(peer, props.call.name)
  return [
    self,
    {
      // Giữ cùng khóa máy lẻ sau khi đổi sang gọi nhóm để Vue tái sử dụng ảnh đã tải.
      key: extension || 'peer',
      name,
      email: props.call.peerEmail || props.call.email || peer?.email,
      label: name || formatMemberExtension(extension),
    },
  ]
})

/** Tính bốn ô trên màn đàm thoại. Hộp thoại xem thêm dùng toàn bộ danh sách. */
const rosterPreview = computed(() => getCallRosterPreview(callMembers.value))

/** Tìm tên của người đang được mời, dùng máy lẻ khi danh bạ chưa có tên. */
function formatPendingMember(extension) {
  return resolveCallParticipantName(findContact(extension)) || formatMemberExtension(extension)
}

/** Liệt kê lời mời chưa được xác nhận, kể cả lúc SDK chưa trả kết quả quay nhánh đầu. */
function buildPendingRingingMembers() {
  if (showsSavedGroupRoster.value) {
    /** Chỉ giữ lại avatar được mời mà chưa nằm trong danh sách đã kết nối. */
    function isPending(extension) {
      return !connectedExtensions.value.has(extension)
    }
    return savedGroupInvitees.value.filter(isPending).map(formatPendingMember)
  }
  const pending = props.call?.groupPendingExtensions || props.group.groupPendingExtensions || []
  return pending.map(formatPendingMember)
}

/** Danh sách thành viên đang đổ chuông chờ nhận cuộc gọi nhóm. */
const pendingRingingMembers = computed(buildPendingRingingMembers)

/** Không giữ dialog cũ khi cuộc gọi kết thúc hoặc được thay bằng một cuộc gọi khác. */
watch(() => props.call, closeMemberList)
onDeactivated(closeMemberList)
</script>

<style>
/* CSS chỉ áp dụng trong .calls-view để giữ nguyên layout khi tách component. */
.calls-view .seg-btn.active {
  background: white;
  color: #1e88e5;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.08);
}

.calls-view .btn-mini-control.active {
  background: #ef4444;
}
.calls-view .status-col {
  width: 0;
  min-width: 0;
  max-width: 0;
  opacity: 0;
  overflow: hidden;
  pointer-events: none;
  margin-right: 0;
  transform: scale(0.96);
  visibility: hidden;
  flex-shrink: 0;
  transition:
    width 0.45s cubic-bezier(0.16, 1, 0.3, 1),
    max-width 0.45s cubic-bezier(0.16, 1, 0.3, 1),
    min-width 0.45s cubic-bezier(0.16, 1, 0.3, 1),
    margin-right 0.45s cubic-bezier(0.16, 1, 0.3, 1),
    opacity 0.35s ease,
    transform 0.45s cubic-bezier(0.16, 1, 0.3, 1),
    visibility 0.45s ease;
}

.calls-view .status-col.is-active-call {
  width: 400px;
  min-width: 380px;
  max-width: 420px;
  opacity: 1;
  overflow: visible;
  pointer-events: auto;
  margin-right: 20px;
  transform: scale(1);
  visibility: visible;
}

.calls-view .status-col .call-status-box {
  width: 400px;
  max-width: 400px;
  min-width: 360px;
  height: 580px;
  max-height: 580px;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
}
.calls-view .call-status-box {
  background: linear-gradient(145deg, #1e293b, #0f172a);
  color: white;
  border-radius: 14px;
  padding: 32px 20px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 440px;
  border: 1px solid #334155;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.25);
  position: relative;
  overflow: hidden;
  transition: all 0.3s ease;
}

.calls-view .status-full-content {
  width: 100%;
}

.calls-view .call-member-row {
  --call-avatar-size: clamp(2rem, 12vw, 3.25rem);
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  gap: 6px;
  width: min(100%, 340px);
  margin: 0 auto 20px;
  padding: 0;
  list-style: none;
}

.calls-view .call-member-row.is-pair {
  --call-avatar-size: clamp(3.25rem, 16vw, 4.5rem);
  width: min(100%, 240px);
  gap: 16px;
}

.calls-view .call-roster-move {
  transition: transform 180ms ease-out;
}

.calls-view .call-roster-enter-active {
  transition:
    opacity 180ms ease-out,
    transform 180ms ease-out;
}

.calls-view .call-roster-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

/* Nhường ô ngay khi chuyển từ bốn avatar sang ba avatar và nút +N, hoặc ngược lại. */
.calls-view .call-roster-leave-active {
  display: none;
}

.calls-view .call-member-avatar,
.calls-view .call-members-more {
  width: var(--call-avatar-size, 2.5rem);
  height: var(--call-avatar-size, 2.5rem);
  max-width: 100%;
  border: 2px solid #475569;
  border-radius: 50%;
  font-weight: 700;
  color: #f8fafc;
}

.calls-view .call-member-row .call-member-avatar {
  transition:
    width 180ms ease-out,
    height 180ms ease-out,
    border-color 120ms ease-out,
    box-shadow 150ms ease-out;
}

@media (prefers-reduced-motion: reduce) {
  .calls-view .call-roster-move,
  .calls-view .call-roster-enter-active,
  .calls-view .call-member-row .call-member-avatar {
    transition: none;
  }
}

.calls-view .call-member-row.is-pair .call-member-avatar {
  font-size: 1.3rem;
}

.calls-view .call-member.is-ringing-peer .call-member-avatar {
  border-color: #fbbf24;
  box-shadow: 0 0 0 6px rgba(245, 158, 11, 0.25);
  animation: calls-view-pulse-ring-amber 1.5s infinite;
}

.calls-view .call-member.is-pending-invite .call-member-avatar {
  border-color: #fbbf24;
}

.calls-view .call-member.is-audio-active .call-member-avatar {
  border-color: #67e8f9;
  box-shadow: 0 0 0 4px #22d3ee42;
}

.calls-view .call-member-name {
  display: block;
  min-width: 0;
  margin-top: 6px;
  overflow: hidden;
  color: #f1f5f9;
  font-size: 0.78rem;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.calls-view .call-members-more,
.calls-view .call-member-dialog-header button {
  display: inline-grid;
  place-items: center;
  padding: 0;
  background: #1e3a5f;
  color: #dbeafe;
  cursor: pointer;
}

.calls-view .call-members-more:hover,
.calls-view .call-member-dialog-header button:hover {
  background: #284c79;
}

.calls-view .call-member-dialog {
  width: min(360px, calc(100% - 32px));
  max-height: min(480px, calc(100% - 32px));
  margin: auto;
  padding: 18px;
  overflow: auto;
  border: 1px solid #475569;
  border-radius: 16px;
  background: #1e293b;
  color: #f8fafc;
  box-shadow: 0 16px 48px #02061780;
}

.calls-view .call-member-dialog::backdrop {
  background: #02061780;
}

.calls-view .call-member-dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.calls-view .call-member-dialog-header h2 {
  margin: 0;
  font-size: 1.05rem;
}

.calls-view .call-member-dialog-header button {
  flex: 0 0 2rem;
  height: 2rem;
  border: 1px solid #475569;
  border-radius: 50%;
}

.calls-view .call-member-list {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.calls-view .call-member-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  overflow-wrap: anywhere;
}

.calls-view .call-member-list .call-member-avatar {
  flex-shrink: 0;
}

.calls-view .caller-title {
  font-size: 1.35rem;
  font-weight: 700;
  margin: 0 0 6px 0;
  color: #f8fafc;
  letter-spacing: -0.2px;
}

.calls-view .duration-text {
  font-size: 1.45rem;
  color: #34d399;
  font-weight: 700;
  font-family: monospace;
  margin: 8px 0 20px 0;
  letter-spacing: 1px;
}

.calls-view .duration-text.ringingText {
  color: #fbbf24;
  font-size: 1.05rem;
  letter-spacing: 0.5px;
  animation: calls-view-pulse-ring-amber 1.5s infinite;
}

.calls-view .controls-row {
  display: flex;
  gap: 10px;
  justify-content: center;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 6px;
}

.calls-view .control-btn {
  width: 50px;
  height: 50px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.15);
  background: rgba(255, 255, 255, 0.08);
  color: white;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
}

.calls-view .ctrl-svg-icon {
  width: 22px;
  height: 22px;
  stroke: #ffffff;
}

.calls-view .control-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.2);
  transform: translateY(-2px);
}

.calls-view .control-btn.active {
  background: #f59e0b;
  border-color: #d97706;
  box-shadow: 0 0 14px rgba(245, 158, 11, 0.45);
}

.calls-view .control-btn.muted {
  background: #ef4444;
  border-color: #dc2626;
  box-shadow: 0 0 14px rgba(239, 68, 68, 0.45);
}

.calls-view .control-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
  transform: none;
}

.calls-view .control-btn.btn-hangup {
  background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
  border-color: #b91c1c;
  width: 54px;
  height: 54px;
  box-shadow: 0 6px 16px rgba(239, 68, 68, 0.45);
}

.calls-view .control-btn.btn-hangup:hover:not(:disabled) {
  background: linear-gradient(135deg, #dc2626 0%, #b91c1c 100%);
  transform: scale(1.06);
}

.calls-view .hangup-svg {
  fill: #ffffff;
  width: 24px;
  height: 24px;
}
@media (max-width: 1199px) and (min-width: 768px) {
  .calls-view .status-col.is-active-call {
    width: 340px;
    margin-right: 0;
  }

  .calls-view .status-col.is-active-call .call-status-box {
    width: 340px;
    max-width: 340px;
    min-width: 300px;
  }
  .calls-view .status-col.is-active-call .call-status-box {
    min-height: 280px;
    padding: 24px 16px;
  }

  .calls-view .status-col.is-active-call .duration-text {
    margin: 6px 0 12px 0;
  }
}
@media (max-width: 768px) {
  .calls-view .calls-grid-layout.mobile-show-dialer .status-col {
    display: none;
  }

  .calls-view .calls-grid-layout.mobile-show-dialer .status-col.is-active-call {
    display: block;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    margin-right: 0;
    margin-bottom: 16px;
  }

  .calls-view .calls-grid-layout.mobile-show-dialer .status-col.is-active-call .call-status-box {
    width: 100%;
    max-width: 100%;
    min-width: 0;
  }

  .calls-view .calls-grid-layout.mobile-show-contacts .status-col {
    display: none;
  }

  .calls-view .call-status-box {
    min-height: 280px;
    padding: 24px 16px;
  }
}
.calls-view .custom-check-box.disabled {
  opacity: 0.4;
  cursor: not-allowed;
  background: #f1f5f9;
}

.calls-view .group-pending-summary-text {
  font-size: 0.8rem;
  color: #fbbf24;
  font-weight: 600;
  margin-top: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  animation: calls-view-pulseOpacity 1.5s infinite;
}

.calls-view .control-btn.btn-add-member {
  color: white;
}
/* Giữ nền hover trong suốt như các nút điều khiển trên nền cuộc gọi tối. */
.calls-view .control-btn.btn-add-member:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.2);
  border-color: rgba(255, 255, 255, 0.3);
}
</style>
