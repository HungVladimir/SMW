<template>
  <div
    class="contact-item-card"
    :class="{
      favorite: contact.isFavorite && !isReadonly,
      'readonly-card': isReadonly,
      'group-selectable': groupSelectionMode,
      'group-selected': groupSelectionMode && selected,
    }"
    @click="handleCardClick"
  >
    <!-- Checkbox khi ở tab Gọi nhóm -->
    <div
      v-if="groupSelectionMode"
      class="group-select-checkbox-wrap"
      @click.stop="emit('select', contact)"
    >
      <div
        class="custom-check-box"
        :class="{
          checked: selected,
          disabled: isSelf || !canInvite,
        }"
      >
        <UiIcon v-if="selected" name="selection-check" class="check-svg" />
      </div>
    </div>
    <!-- Đánh dấu liên hệ yêu thích khi đang duyệt danh bạ (ẩn ở chế độ chỉ đọc quản trị). -->
    <button
      v-else-if="!isReadonly"
      type="button"
      class="btn-star"
      :class="{ active: contact.isFavorite }"
      :title="contact.isFavorite ? t('contactUi.removeFavorite') : t('contactUi.addFavorite')"
      :aria-label="contact.isFavorite ? t('contactUi.removeFavorite') : t('contactUi.addFavorite')"
      @click.stop="emit('favorite', contact)"
    >
      <UiIcon :name="contact.isFavorite ? 'favorite' : 'favorite-outline'" />
    </button>

    <!-- Ảnh đại diện thật theo idKnox hoặc chữ cái mặc định. -->
    <div class="avatar-wrap">
      <UserAvatar class="contact-avatar" :name="displayName" :email="contact.email" size="org" />
    </div>

    <!-- Chấm màu hiển thị trạng thái ngay trước tên nhân viên. -->
    <div class="contact-meta">
      <div class="meta-row-top">
        <div class="name-status-group">
          <ContactPresenceDot :status="contact.status" :connectivity-only="isReadonly" />
          <strong class="contact-name" :title="displayName">
            {{ displayName }}
            <span v-if="isSelf" class="self-badge">({{ t('callUi.you') }})</span>
            <span
              v-if="
                contact.isMobileApp &&
                contact.status !== 'offline' &&
                contact.status !== 'unavailable'
              "
              class="mobile-phone-badge"
              :title="t('contactUi.mobileOnline')"
            >
              <UiIcon name="mobile" class="phone-svg-icon" width="13" height="13" />
            </span>
          </strong>
        </div>
        <span v-if="isReadonly" class="status-text-badge" :class="statusClass">
          {{ statusText }}
        </span>
      </div>
      <div class="meta-row-sub">
        <span class="ext-badge">{{
          t('callUi.extension', { extension: contact.number || '---' })
        }}</span>
        <span v-if="contact.dept" class="dept-text" :title="contact.dept"
          >• {{ contact.dept }}</span
        >
      </div>
      <div v-if="isReadonly && (contact.email || contact.employeeId)" class="meta-row-details">
        <span v-if="contact.email" class="contact-detail-item" :title="contact.email">
          {{ contact.email }}
        </span>
        <span v-if="contact.employeeId" class="contact-detail-item employee-id-tag">
          {{ t('contactUi.employeeId', { id: contact.employeeId }) }}
        </span>
      </div>
    </div>

    <!-- Khi chọn thành viên, ưu tiên hiển thị trạng thái lựa chọn. -->
    <div v-if="groupSelectionMode && selected" class="group-select-indicator">
      <span class="badge-group-selected">
        <UiIcon name="check-text" /> {{ t('contactUi.selected') }}
      </span>
    </div>

    <slot name="admin-actions" />

    <!-- Gọi trực tiếp từ thẻ liên hệ (ẩn ở chế độ chỉ đọc quản trị). -->
    <div v-if="!groupSelectionMode && !isReadonly" class="contact-actions">
      <button
        type="button"
        class="btn-action-icon call"
        :class="callStatus ? `is-${callStatus}` : undefined"
        :title="
          !contact.number || !contact.number.trim()
            ? t('contactUi.noExtension')
            : busy
              ? t('contactUi.callInProgress')
              : callStatus
                ? t(`logic.presence.${callStatus}`)
                : t('contactUi.callExtension', { extension: contact.number })
        "
        :aria-label="t('contactUi.callName', { name: displayName })"
        :disabled="busy || !contact.number || !contact.number.trim()"
        @click.stop="emit('call', contact)"
      >
        <UiIcon name="phone-outline" class="action-svg" width="15" height="15" stroke-width="2" />
      </button>
    </div>
  </div>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import { computed } from 'vue'
import UiIcon from '@/components/common/UiIcon.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import ContactPresenceDot from './ContactPresenceDot.vue'
import { directoryContactName } from '@/utils/contactMapper.js'

/** Một liên hệ: chỉ hiển thị và phát hành động, không sở hữu danh sách hoặc gọi API. */
const props = defineProps({
  contact: { type: Object, required: true },
  groupSelectionMode: Boolean,
  readonlyMode: Boolean,
  selected: Boolean,
  isSelf: Boolean,
  canInvite: Boolean,
  busy: Boolean,
})
const emit = defineEmits(['select', 'call', 'favorite', 'remember'])

const onlineStates = new Set(['online', 'busy', 'ringing', 'dnd', 'away'])

/** Giữ tên do danh bạ cung cấp và dịch nhãn dự phòng khi bản ghi không có tên. */
const displayName = computed(() => directoryContactName(props.contact))

/** Bật chế độ tra cứu chỉ đọc khi thẻ được hiển thị trong màn hình quản trị. */
const isReadonly = computed(function getReadonlyState() {
  return Boolean(props.readonlyMode)
})

/** Chuẩn hóa lớp màu cho nhãn trạng thái khi thẻ hiển thị ở chế độ tra cứu chỉ đọc. */
const statusClass = computed(function getStatusClass() {
  if (onlineStates.has(props.contact?.status)) return 'is-online'
  if (props.contact?.status === 'offline' || props.contact?.status === 'unavailable') {
    return 'is-offline'
  }
  return 'is-unknown'
})

/** Lấy nhãn chữ cho trạng thái hiện diện ở chế độ tra cứu chỉ đọc. */
const statusText = computed(function getStatusText() {
  const status = props.contact.status
  if (onlineStates.has(status)) return t(`logic.presence.${status}`)
  if (status === 'offline' || status === 'unavailable') return t('logic.presence.offline')
  return t('logic.presence.unknown')
})

/** Tô icon gọi theo trạng thái của người nhận. Service vẫn kiểm tra trạng thái mới khi bấm. */
const callStatus = computed(function getCallStatus() {
  const status = props.contact.status
  return status === 'ringing' || status === 'busy' ? status : ''
})

/** Chặn sự kiện ghi gần đây hoặc chọn nhóm khi thẻ đang ở chế độ chỉ đọc quản trị. */
function handleCardClick() {
  if (isReadonly.value) return
  if (props.groupSelectionMode) emit('select', props.contact)
  else emit('remember', props.contact)
}
</script>

<style scoped>
.contact-item-card {
  display: flex;
  min-width: 0;
  align-items: center;
  background: #ffffff;
  border: 1px solid #f1f5f9;
  border-radius: 8px;
  padding: 10px 14px;
  gap: 12px;
  transition: all 0.15s ease;
}

.contact-item-card:hover {
  background: #f8fafc;
  border-color: #e2e8f0;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.04);
}

.contact-item-card.readonly-card {
  cursor: default;
}

.btn-star {
  background: none;
  border: none;
  font-size: 1.1rem;
  cursor: pointer;
  color: #cbd5e1;
  transition:
    transform 0.15s,
    color 0.15s;
  padding: 4px;
  min-width: 32px;
  min-height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
  flex-shrink: 0;
}

.btn-star:hover {
  transform: scale(1.2);
  color: #f59e0b;
}

.btn-star.active {
  color: #f59e0b;
}

.avatar-wrap {
  position: relative;
  flex-shrink: 0;
}

.contact-avatar {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  color: white;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 0.85rem;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
}

.contact-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.meta-row-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.name-status-group {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.contact-name {
  font-size: 0.92rem;
  color: #1e293b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.status-text-badge {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 600;
  background: #f1f5f9;
  color: #475569;
}

.status-text-badge.is-online {
  background: #dcfce7;
  color: #166534;
}

.status-text-badge.is-offline {
  background: #f1f5f9;
  color: #64748b;
}

.self-badge {
  display: inline-block;
  font-size: 0.7rem;
  font-weight: 600;
  color: #059669;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  border-radius: 4px;
  padding: 0 4px;
  margin-left: 4px;
  vertical-align: middle;
}

.mobile-phone-badge {
  display: inline-flex;
  align-items: center;
  vertical-align: middle;
  margin-left: 5px;
  color: #10b981;
}

:deep(.phone-svg-icon) {
  display: inline-block;
  vertical-align: middle;
}

.meta-row-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.74rem;
  color: #64748b;
}

.meta-row-details {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  font-size: 0.75rem;
  color: #475569;
}

.contact-detail-item {
  min-width: 0;
  overflow-wrap: anywhere;
}

.employee-id-tag {
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #334155;
  font-weight: 600;
}

.ext-badge {
  background: #e0f2fe;
  color: #0284c7;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  white-space: nowrap;
}

.dept-text {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.contact-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
  margin-left: 6px;
}

.btn-action-icon {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: white;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.92rem;
  transition: all 0.15s;
  position: relative;
}

.btn-action-icon :deep(.action-svg) {
  width: 15px;
  height: 15px;
  flex-shrink: 0;
  transition:
    transform 0.15s ease,
    color 0.15s ease;
}

.btn-action-icon:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.08);
}

.btn-action-icon:hover:not(:disabled) :deep(.action-svg) {
  transform: scale(1.12);
}

.btn-action-icon.call {
  color: #10b981;
}

.btn-action-icon.call:hover:not(:disabled):not(.is-ringing):not(.is-busy) {
  background: #ecfdf5;
  border-color: #10b981;
  color: #059669;
}

.btn-action-icon.call.is-ringing {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: #2563eb;
}

.btn-action-icon.call.is-busy {
  background: #fef2f2;
  border-color: #fecaca;
  color: #dc2626;
}

.btn-action-icon:disabled {
  opacity: 0.35;
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}

.btn-action-icon:disabled * {
  pointer-events: none;
}

.group-select-checkbox-wrap {
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.custom-check-box {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  border: 2px solid #cbd5e1;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s ease;
}

.custom-check-box.checked {
  background: #2563eb;
  border-color: #2563eb;
  box-shadow: 0 1px 3px rgba(37, 99, 235, 0.35);
}

.custom-check-box.disabled {
  opacity: 0.4;
  cursor: not-allowed;
  background: #f1f5f9;
}

:deep(.check-svg) {
  width: 13px;
  height: 13px;
  stroke: #ffffff;
}

.contact-item-card.group-selectable {
  cursor: pointer;
  user-select: none;
}

.contact-item-card.group-selected {
  background: #f8faff;
  border: 1.5px solid #93c5fd !important;
  box-shadow: 0 2px 6px rgba(59, 130, 246, 0.08);
}

.group-select-indicator {
  margin-left: auto;
  flex-shrink: 0;
  display: flex;
  align-items: center;
}

.badge-group-selected {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 12px;
  font-size: 0.74rem;
  font-weight: 700;
  background: #dbeafe;
  color: #1d4ed8;
  border: 1px solid #bfdbfe;
}
</style>
