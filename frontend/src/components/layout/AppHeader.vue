<template>
  <header class="app-header">
    <div class="header-left">
      <div class="brand-logo" @click="goHome">
        <img src="/app-icon.webp" :alt="t('brand.name')" class="brand-icon-img" />
        <span>{{ t('brand.name') }}</span>
      </div>
      <span
        v-if="siteBadgeLabel"
        class="site-badge"
        :title="t('headerUi.siteConnected', { site: siteBadgeLabel })"
      >
        {{ siteBadgeLabel }}
      </span>
      <div
        class="sip-status-badge"
        :class="{ online: isSipOnline, offline: !isSipOnline }"
        :title="
          isSipOnline
            ? t('headerUi.pbxOnline', { extension: userExtension })
            : t('headerUi.pbxOffline')
        "
      >
        <span class="sip-dot"></span>
        <span class="sip-status-text">{{
          isSipOnline
            ? t('headerUi.sipOnline', { extension: userExtension })
            : t('presenceUi.offline')
        }}</span>
      </div>
    </div>

    <!-- User Profile & Status Dropdown -->
    <div class="header-right">
      <select
        v-model="presenceState"
        class="status-select"
        :aria-label="t('headerUi.presence')"
        @change="updatePresence"
      >
        <option value="available">
          {{ iconGlyphs['status-available'] }} {{ t('headerUi.available') }}
        </option>
        <option value="away">{{ iconGlyphs['status-away'] }} {{ t('headerUi.away') }}</option>
      </select>

      <div class="user-profile">
        <UserAvatar class="avatar-sm" :name="userName" :email="userSessionState.email" size="org" />
        <div class="user-info">
          <span class="user-name">{{ userDisplayName }}</span>
        </div>
      </div>

      <LanguageSelector compact dark />

      <!-- Nút Cài đặt hệ thống -->
      <button
        class="btn-settings-header"
        :title="t('settingsUi.title')"
        @click="$emit('open-settings')"
      >
        <UiIcon name="settings" /> <span class="header-btn-text">{{ t('settingsUi.title') }}</span>
      </button>

      <!-- Nút Đăng xuất thu hồi phiên và quay lại chọn site -->
      <button
        type="button"
        class="btn-logout-header"
        :title="t('headerUi.logoutTitle')"
        :disabled="loggingOut"
        @click="$emit('logout')"
      >
        <LoadingIndicator v-if="loggingOut" class="header-btn-icon" />
        <UiIcon v-else name="logout-outline" class="header-btn-icon" />
        <span class="header-btn-text">{{
          loggingOut ? t('headerUi.signingOut') : t('common.signOut')
        }}</span>
      </button>
    </div>
  </header>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import UiIcon, { iconGlyphs } from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { ref, computed, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import '@/assets/shell-theme.css'
import { authService } from '@/services/index.js'
import { callState } from '@/state/callState.js'
import { userSessionState } from '@/state/sessionState.js'
import UserAvatar from '@/components/common/UserAvatar.vue'
import LanguageSelector from '@/components/common/LanguageSelector.vue'

const router = useRouter()
defineProps({
  loggingOut: { type: Boolean, default: false },
})
defineEmits(['open-settings', 'logout'])

const presenceState = ref('available')
let confirmedPresence = presenceState.value
let presenceRequestVersion = 0
let isHeaderUnmounted = false

/** Trích tên hiển thị của tài khoản đang đăng nhập từ userSessionState (SSOT) hoặc AuthService. */
function resolveUserName() {
  return (
    userSessionState.displayName ||
    authService.getCurrentDisplayName?.() ||
    localStorage.getItem('smartcall_username') ||
    t('headerUi.administrator')
  )
}

/** Lấy tên hiển thị của tài khoản đang đăng nhập đồng bộ từ userSessionState (SSOT). */
const userName = computed(resolveUserName)

/** Trích số máy lẻ của phiên hiện tại từ userSessionState hoặc AuthService. */
function resolveUserExtension() {
  return (
    userSessionState.extension ||
    authService.getCurrentExtension?.() ||
    localStorage.getItem('smartcall_extension') ||
    ''
  )
}

/** Đọc máy lẻ người đang đăng nhập để hiển thị trên Header. */
const userExtension = computed(resolveUserExtension)

/** Đọc phòng ban hiện tại để bổ sung thông tin người dùng trên Header. */
const userDepartment = computed(
  () => userSessionState.department || localStorage.getItem('smartcall_department') || '',
)

/** Ghép tên hiển thị và phòng ban thành nhãn đầy đủ trên thanh Header. */
function formatUserDisplayName() {
  if (userDepartment.value) {
    return `${userName.value} : ${userDepartment.value}`
  }
  return userName.value
}

/** Ghép thông tin tên/phòng ban thành nhãn người dùng trong Header. */
const userDisplayName = computed(formatUserDisplayName)

/** Lấy nhãn site đang kết nối từ userSessionState hoặc localStorage để hiển thị badge trên thanh tiêu đề. */
function resolveSiteBadgeLabel() {
  try {
    return (
      userSessionState.siteLabel ||
      localStorage.getItem('smartcall_site_label') ||
      userSessionState.siteKey ||
      localStorage.getItem('smartcall_site_key') ||
      ''
    )
  } catch {
    /* Bỏ qua nếu trình duyệt hạn chế đọc localStorage. */
    return userSessionState.siteLabel || userSessionState.siteKey || ''
  }
}

/** Nhãn site hiện hành hiển thị cạnh thương hiệu trên Header khi đã đăng nhập. */
const siteBadgeLabel = computed(resolveSiteBadgeLabel)

/** Chỉ báo trực tuyến khi SDK đã đăng ký SIP, không suy trạng thái thoại từ việc có token. */
const isSipOnline = computed(() => callState.isRegistered)

/** Điều hướng từ Header về màn hình chính đang được ứng dụng sử dụng. */
const goHome = () => {
  router.push('/calls')
}

/** Đánh dấu Header đã unmount để phản hồi cập nhật presence đến muộn không sửa state hoặc bật toast. */
function markHeaderUnmounted() {
  isHeaderUnmounted = true
}

onUnmounted(markHeaderUnmounted)

/** Gửi lựa chọn trạng thái hiện diện qua AuthService; chỉ báo thành công khi server xác nhận và hoàn tác khi lỗi. */
const updatePresence = async () => {
  const requestedPresence = presenceState.value
  const previousPresence = confirmedPresence
  const requestVersion = ++presenceRequestVersion
  let succeeded = false
  try {
    succeeded = Boolean(await authService.updatePresence(requestedPresence))
  } catch {
    succeeded = false
  }
  // Không cập nhật UI hoặc hiển thị toast từ phản hồi đến muộn sau khi unmount hoặc đã đổi lựa chọn mới hơn.
  if (isHeaderUnmounted || requestVersion !== presenceRequestVersion) return
  if (succeeded) {
    confirmedPresence = requestedPresence
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          type: 'success',
          message: t('headerUi.presenceUpdated', { status: t(`headerUi.${requestedPresence}`) }),
        },
      }),
    )
    return
  }
  presenceState.value = previousPresence
  window.dispatchEvent(
    new CustomEvent('app-toast', {
      detail: {
        type: 'error',
        message: t('headerUi.presenceUpdateFailed'),
      },
    }),
  )
}
</script>

<style scoped>
.app-header {
  background-color: var(--shell-header-bg);
  color: var(--shell-text);
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  border-bottom: 1px solid var(--shell-divider);
  flex-shrink: 0;
  z-index: 100;
  position: relative;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 15px;
}

.brand-logo {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 700;
  font-size: 1.25rem;
  color: var(--shell-accent);
  cursor: pointer;
}

.brand-icon-img {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  object-fit: contain;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
}

.site-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(59, 130, 246, 0.18);
  border: 1px solid rgba(96, 165, 250, 0.35);
  color: #93c5fd;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  user-select: none;
}

.sip-status-badge {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.72rem;
  padding: 3px 10px;
  border-radius: 12px;
  cursor: default;
  font-weight: 500;
  transition: all 0.2s;
  user-select: none;
}

.sip-status-badge.online {
  background: rgba(34, 197, 94, 0.12);
  color: #4ade80;
  border: 1px solid rgba(34, 197, 94, 0.25);
}

.sip-status-badge.offline {
  background: rgba(148, 163, 184, 0.12);
  color: #94a3b8;
  border: 1px solid rgba(148, 163, 184, 0.25);
}

.sip-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.sip-status-badge.online .sip-dot {
  background: #22c55e;
  box-shadow: 0 0 6px rgba(34, 197, 94, 0.6);
}

.sip-status-badge.offline .sip-dot {
  background: #94a3b8;
}

/* Header Right */
.header-right {
  display: flex;
  align-items: center;
  gap: 18px;
}

.user-profile {
  display: flex;
  align-items: center;
  gap: 10px;
}

.avatar-sm {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: #3b82f6;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: bold;
  color: white;
  font-size: 0.85rem;
}

.user-info {
  display: flex;
  flex-direction: column;
  text-align: right;
}

.user-name {
  font-size: 0.88rem;
  font-weight: 600;
  color: var(--shell-text);
}

.status-select {
  background: var(--shell-control-bg);
  color: #48bb78;
  border: 1px solid var(--shell-control-border);
  border-radius: 14px;
  padding: 3px 8px;
  font-size: 0.75rem;
  font-weight: 600;
  cursor: pointer;
}

.status-select option {
  background: var(--shell-control-bg);
  color: var(--shell-text);
}

.btn-settings-header {
  background: var(--shell-control-bg);
  border: 1px solid var(--shell-control-border);
  color: var(--shell-text);
  padding: 5px 12px;
  border-radius: 6px;
  font-size: 0.8rem;
  cursor: pointer;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: all 0.2s;
}

.btn-settings-header:hover {
  background: var(--shell-control-hover-bg);
  color: white;
  border-color: var(--shell-accent);
}

.status-select:focus-visible,
.btn-settings-header:focus-visible {
  outline: 2px solid var(--shell-accent);
  outline-offset: 2px;
}

.btn-logout-header {
  background: transparent;
  border: 1px solid #f87171;
  color: #fecaca;
  padding: 5px 12px;
  border-radius: 6px;
  font-size: 0.8rem;
  cursor: pointer;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
  transition: all 0.2s;
}

.btn-logout-header:hover:not(:disabled) {
  background: #dc2626;
  border-color: #dc2626;
  color: white;
}

.btn-logout-header:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.header-btn-icon {
  width: 15px;
  height: 15px;
  display: block;
  flex-shrink: 0;
}

@media (max-width: 768px) {
  .app-header {
    height: 50px;
    padding: 0 10px;
  }

  .header-left {
    min-width: 0;
    gap: 8px;
  }

  .site-badge {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .header-left .sip-status-badge .sip-status-text {
    display: none;
  }

  .header-right {
    gap: 8px;
  }

  .user-info {
    display: none;
  }

  .status-select {
    font-size: 0.72rem;
    padding: 2px 4px;
    max-width: 90px;
  }

  .header-btn-text {
    display: none;
  }

  .btn-settings-header,
  .btn-logout-header {
    padding: 5px 8px;
    font-size: 0.9rem;
  }
}

@media (max-width: 500px) {
  .app-header {
    padding-inline: 6px;
  }

  .brand-logo span {
    display: none;
  }

  .header-left,
  .header-right {
    gap: 4px;
  }

  .sip-status-badge {
    padding-inline: 4px;
  }

  .avatar-sm {
    width: 26px;
    height: 26px;
  }

  .status-select {
    max-width: 62px;
  }

  .btn-settings-header,
  .btn-logout-header {
    padding-inline: 5px;
  }
}
</style>
