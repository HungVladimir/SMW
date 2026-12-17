<template>
  <div v-if="isOpen" class="add-participant-overlay" @click.self="closeAddParticipantModal">
    <div class="add-participant-card">
      <div class="add-participant-header">
        <div class="add-participant-title">
          <UiIcon name="user-plus" stroke="#2563eb" width="20" height="20" />
          <span>{{ t('inviteUi.title') }}</span>
        </div>
        <button
          class="btn-close-modal"
          @click="closeAddParticipantModal"
          :title="t('common.close')"
        >
          <UiIcon name="close-text" />
        </button>
      </div>

      <div class="add-participant-search">
        <input
          v-model="addParticipantSearch"
          type="text"
          :placeholder="t('inviteUi.search')"
          class="add-search-input"
        />
      </div>

      <div
        v-if="selectedContacts.size"
        class="add-participant-selected"
        :aria-label="t('inviteUi.selectedPeople')"
      >
        <button
          v-for="[identity, contact] in selectedContacts"
          :key="identity"
          type="button"
          class="add-selected-chip"
          @click="toggleContact(contact)"
        >
          <span class="add-selected-chip-name">{{ directoryContactName(contact) }}</span>
          <UiIcon name="remove" class="add-selected-chip-remove" />
        </button>
      </div>
      <div class="add-participant-list">
        <h3 v-if="showingFavorites" class="add-favorites-title">
          <UiIcon name="star" aria-hidden="true" />
          {{ t('directoryUi.favorites') }}
        </h3>
        <p v-if="results.notice.value" class="add-participant-notice" role="status">
          {{ results.notice.value }}
        </p>
        <div
          v-if="results.loading.value && !availableAddParticipants.length"
          class="add-participant-empty"
          role="status"
        >
          <p>
            <LoadingIndicator>{{
              showingFavorites ? t('directoryUi.loading') : t('inviteUi.loading')
            }}</LoadingIndicator>
          </p>
        </div>
        <div v-else-if="results.error.value" class="add-participant-empty" role="alert">
          <p>{{ results.error.value }}</p>
          <button type="button" class="btn-add-retry" @click="results.refresh">
            {{ t('common.retry') }}
          </button>
        </div>
        <div v-else-if="searchHint" class="add-participant-empty">
          <p>{{ searchHint }}</p>
        </div>
        <div v-else-if="availableAddParticipants.length === 0" class="add-participant-empty">
          <p>{{ showingFavorites ? t('inviteUi.favoriteEmpty') : t('inviteUi.empty') }}</p>
        </div>
        <div
          v-for="c in availableAddParticipants"
          :key="c.uuid || c.number"
          class="add-participant-item"
          :class="{ selected: isSelected(c) }"
          @click="toggleContact(c)"
        >
          <div class="add-item-checkbox">
            <input
              type="checkbox"
              :checked="isSelected(c)"
              :disabled="!canToggleContact(c)"
              :aria-label="directoryContactName(c)"
              @click.stop="toggleContact(c)"
            />
            <UiIcon name="selection-check" class="add-item-checkmark" />
          </div>
          <UserAvatar
            class="add-item-avatar"
            :name="directoryContactName(c)"
            :email="c.email"
            size="org"
          />
          <div class="add-item-info">
            <div class="add-item-name">{{ directoryContactName(c) }}</div>
            <div class="add-item-sub">
              <span class="add-item-ext">{{ t('callUi.extension', { extension: c.number }) }}</span>
              <span v-if="c.dept" class="add-item-dept">• {{ c.dept }}</span>
            </div>
          </div>
          <ContactPresenceDot :status="c.status" />
        </div>
      </div>

      <div class="add-participant-footer">
        <button class="btn-add-cancel" @click="closeAddParticipantModal">
          {{ t('common.cancel') }}
        </button>
        <button
          class="btn-add-confirm"
          :disabled="selectedContacts.size === 0 || submitting"
          :aria-busy="submitting"
          @click="confirmAddParticipants"
        >
          <LoadingIndicator v-if="submitting">{{
            t('inviteUi.confirm', { count: selectedContacts.size })
          }}</LoadingIndicator>
          <span v-else>{{ t('inviteUi.confirm', { count: selectedContacts.size }) }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { t } from '@/i18n/index.js'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import { ref, computed, watch } from 'vue'
import { useDirectoryResults } from '@/composables/useDirectoryResults.js'
import {
  DEFAULT_DIRECTORY_EXTENSION_DIGITS,
  directorySearchHint,
  resolveExtensionDigits,
} from '@/utils/directorySearch.js'
import { directoryContactName } from '@/utils/contactMapper.js'
import ContactPresenceDot from '@/components/contacts/ContactPresenceDot.vue'

/** Chỉ giữ lựa chọn tạm khi modal mở; gửi danh sách liên hệ đã chọn cho view xử lý. */
const props = defineProps({
  isOpen: Boolean,
  submitting: Boolean,
  contacts: { type: Array, default: () => [] },
  call: { type: Object, default: null },
  group: { type: Object, required: true },
  myExtension: { type: String, default: '' },
  extensionDigits: { type: Number, default: DEFAULT_DIRECTORY_EXTENSION_DIGITS },
  canInviteContact: { type: Function, required: true },
  loadContacts: { type: Function, required: true },
  refreshPresence: { type: Function, default: null },
})
const emit = defineEmits(['close', 'confirm'])
const addParticipantSearch = ref('')
const MIN_INVITE_EXTENSION_SEARCH_DIGITS = 3

const selectedContacts = ref(new Map())

/** Bỏ khoảng trắng trước khi quyết định hiển thị Yêu thích hay tìm trong danh bạ. */
const searchTerm = computed(() => addParticipantSearch.value.trim())

/** Mặc định mở danh sách Yêu thích khi người dùng chưa nhập gì. */
const showingFavorites = computed(() => !searchTerm.value)

/** Chuỗi toàn chữ số tìm riêng trong máy lẻ. Từ khóa còn lại vẫn tìm theo tên nhân viên. */
function resolveAddParticipantSearchField() {
  return /^\d+$/.test(searchTerm.value) ? 'extension_contains' : 'name'
}

/** Chọn tìm theo số hoặc tên dựa trên nội dung người dùng nhập. */
const searchField = computed(resolveAddParticipantSearchField)

/** Chỉ tra khi có ít nhất ba chữ số, giới hạn trên theo độ dài máy lẻ của site hiện tại. */
function computeAddParticipantSearchHint() {
  const field = searchField.value
  const term = searchTerm.value
  if (field !== 'extension_contains') return directorySearchHint(field, term, props.extensionDigits)
  const min = MIN_INVITE_EXTENSION_SEARCH_DIGITS
  const max = resolveExtensionDigits(props.extensionDigits)
  return term.length >= min && term.length <= max ? '' : t('inviteUi.extensionLength', { min, max })
}

/** Gợi ý nhập thêm số hoặc rút gọn về đúng độ dài khi từ khóa chưa thể tìm. */
const searchHint = computed(computeAddParticipantSearchHint)

/** Khi mở modal, tải Yêu thích trước. Có từ khóa hợp lệ thì chuyển sang tìm toàn bộ danh bạ. */
function getQuery() {
  if (!props.isOpen || searchHint.value) return null
  const callId = props.call?.callId
  if (showingFavorites.value) return { tab: 'favorites', callId }
  return { field: searchField.value, term: searchTerm.value, callId }
}

/** Nhờ View tải trang qua ContactService. */
function requestResults(query) {
  return props.loadContacts(query)
}
const results = useDirectoryResults(getQuery, requestResults)

/** Lấy trạng thái cho đúng trang modal, không quét cả danh bạ khi người dùng mở modal. */
function refreshModalPresence(page, previousPage, onCleanup) {
  if (!props.isOpen || !props.refreshPresence || !page[0].length) return
  const controller = new AbortController()
  /** Hủy request presence khi kết quả hoặc trạng thái mở modal thay đổi. */
  function abortPresenceRefresh() {
    controller.abort()
  }
  onCleanup(abortPresenceRefresh)
  props.refreshPresence(page[0], true, controller.signal)
}
watch([results.contacts, () => props.isOpen], refreshModalPresence)

/** Chuẩn hóa số máy lẻ thành chuỗi gọn không khoảng trắng thừa. */
function normalizeExtensionText(value) {
  return String(value || '').trim()
}

/** Lọc cả Yêu thích lẫn kết quả tìm kiếm để không hiện chính mình hoặc người đã có trong cuộc gọi. */
function computeAvailableAddParticipants() {
  const myExt = normalizeExtensionText(props.myExtension)
  const activeExt = normalizeExtensionText(props.call?.number)
  const isGroup = Boolean(props.call?.isGroupCall)
  const rawParticipants =
    props.call?.groupParticipantExtensions || props.group.groupParticipantExtensions || []
  const inCallExts = new Set(rawParticipants.map(normalizeExtensionText))
  // Trong cuộc gọi 1-1 mới loại trực tiếp activeExt; trong gọi nhóm chỉ loại các máy lẻ thực sự còn trong danh sách nhóm.
  if (!isGroup && activeExt) inCallExts.add(activeExt)
  if (myExt) inCallExts.add(myExt)

  /** Kiểm tra liên hệ có máy lẻ hợp lệ và chưa nằm trong danh sách người đang tham gia cuộc gọi. */
  function isInvitableCandidate(contact) {
    const ext = normalizeExtensionText(contact.number)
    return Boolean(ext && !inCallExts.has(ext))
  }

  return results.contacts.value.filter(isInvitableCandidate)
}

/** Danh sách ứng viên mời sau khi loại chính mình và các thành viên đã có trong cuộc gọi. */
const availableAddParticipants = computed(computeAvailableAddParticipants)

/** Dùng UUID làm khóa để người mới dùng cùng một số không thừa hưởng lựa chọn cũ. */
function identityOf(contact) {
  return contact.uuid || String(contact.number).trim()
}

/** Kiểm tra đúng liên hệ đã chọn, kể cả khi ở trang khác. */
function isSelected(contact) {
  return selectedContacts.value.has(identityOf(contact))
}

/** Giữ ảnh chụp UUID và số của người đã chọn độc lập với trang đang xem. */
function toggleContact(contact) {
  if (!canToggleContact(contact)) return
  const identity = identityOf(contact)
  if (isSelected(contact)) selectedContacts.value.delete(identity)
  else selectedContacts.value.set(identity, { ...contact })
}

/** Khóa thêm đích không khả dụng nhưng vẫn cho bỏ chọn khi trạng thái vừa thay đổi. */
function canToggleContact(contact) {
  return isSelected(contact) || props.canInviteContact(contact)
}

/** Kiểm tra liên hệ đã chọn vẫn còn khả dụng theo dữ liệu trang hiện tại trước khi xác nhận. */
function isSelectedContactAvailable(contact) {
  const identity = identityOf(contact)
  const latest = results.contacts.value.find((item) => identityOf(item) === identity)
  return props.canInviteContact(latest || contact)
}

// Đồng bộ vòng đời mở/đóng modal: reset lựa chọn tạm hoặc dọn tài nguyên không còn dùng.
/** Xóa bộ chọn khi modal đóng/mở hoặc cuộc gọi đổi. */
function resetSelection() {
  addParticipantSearch.value = ''
  selectedContacts.value.clear()
}
watch([() => props.isOpen, () => props.call?.callId], resetSelection)
/** Đóng modal mời người; lựa chọn tạm thuộc component và được reset theo vòng đời mở/đóng. */
const closeAddParticipantModal = () => emit('close')
/** Loại lựa chọn vừa mất khả dụng rồi phát danh sách liên hệ hợp lệ cho View; chưa tự gọi SDK/API. */
const confirmAddParticipants = () => {
  const validContacts = [...selectedContacts.value.values()].filter(isSelectedContactAvailable)
  if (validContacts.length) emit('confirm', validContacts)
}
</script>

<style>
/* CSS chỉ áp dụng trong .calls-view để giữ nguyên layout khi tách component. */
.calls-view .add-participant-overlay {
  position: fixed;
  inset: 0;
  background-color: rgba(15, 23, 42, 0.6);
  backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  animation: calls-view-fadeInModal 0.2s ease;
}

.calls-view .add-participant-card {
  width: 90%;
  max-width: 440px;
  max-height: 80vh;
  background: #ffffff;
  border-radius: 20px;
  box-shadow: 0 20px 40px -10px rgba(0, 0, 0, 0.25);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  animation: calls-view-scaleUpModal 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.calls-view .add-participant-header {
  padding: 18px 20px 14px 20px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid #e2e8f0;
}

.calls-view .add-participant-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 1.05rem;
  font-weight: 700;
  color: #0f172a;
}

.calls-view .btn-close-modal {
  background: none;
  border: none;
  color: #64748b;
  font-size: 1.2rem;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 8px;
}
.calls-view .btn-close-modal:hover {
  background: #f1f5f9;
  color: #0f172a;
}

.calls-view .add-participant-search {
  padding: 12px 20px;
  border-bottom: 1px solid #f1f5f9;
}

.calls-view .add-search-input {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  font-size: 0.85rem;
  outline: none;
  box-sizing: border-box;
}
.calls-view .add-search-input:focus {
  border-color: #3b82f6;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
}

.calls-view .add-participant-selected {
  padding: 10px 20px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  background: #f8fafc;
  border-bottom: 1px solid #f1f5f9;
  max-height: 92px;
  overflow-y: auto;
}

.calls-view .add-selected-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 0.8rem;
  font-weight: 600;
  line-height: 1.2;
  cursor: pointer;
  transition: all 0.15s ease;
}
.calls-view .add-selected-chip:hover {
  background: #dbeafe;
  border-color: #93c5fd;
  color: #1e40af;
}
.calls-view .add-selected-chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.calls-view .add-selected-chip-remove {
  display: inline-flex;
  align-items: center;
  font-size: 0.9rem;
  opacity: 0.8;
}

.calls-view .add-participant-notice {
  margin: 4px 4px 6px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #eff6ff;
  color: #1e40af;
  font-size: 0.8rem;
  line-height: 1.4;
}

.calls-view .add-participant-list {
  padding: 8px 12px;
  overflow-y: auto;
  max-height: 320px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.calls-view .add-favorites-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 4px 8px;
  color: #475569;
  font-size: 0.85rem;
  font-weight: 600;
}

.calls-view .add-favorites-title svg {
  width: 14px;
  height: 14px;
  color: #a16207;
}

.calls-view .add-participant-empty {
  padding: 24px 12px;
  text-align: center;
  color: #64748b;
  font-size: 0.88rem;
}

.calls-view .btn-add-retry {
  margin-top: 10px;
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}
.calls-view .btn-add-retry:hover {
  background: #dbeafe;
}

.calls-view .add-participant-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
  user-select: none;
}
.calls-view .add-participant-item:hover {
  background: #f8fafc;
}
.calls-view .add-participant-item.selected {
  background: #eff6ff;
}

.calls-view .add-item-checkbox {
  display: grid;
  flex: 0 0 20px;
  place-items: center;
  position: relative;
}

.calls-view .add-item-checkbox input {
  appearance: none;
  width: 20px;
  height: 20px;
  margin: 0;
  border: 2px solid #cbd5e1;
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
}

.calls-view .add-item-checkbox input:checked {
  border-color: #2563eb;
  background: #2563eb;
  box-shadow: 0 1px 3px rgb(37 99 235 / 35%);
}

.calls-view .add-item-checkbox input:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.calls-view .add-item-checkbox input:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.calls-view .add-item-checkmark {
  position: absolute;
  width: 13px;
  height: 13px;
  color: #fff;
  visibility: hidden;
  pointer-events: none;
}

.calls-view .add-item-checkbox input:checked + .add-item-checkmark {
  visibility: visible;
}

.calls-view .add-item-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-size: 0.82rem;
  font-weight: 700;
  flex-shrink: 0;
}

.calls-view .add-item-info {
  flex: 1;
  min-width: 0;
}

.calls-view .add-item-name {
  font-size: 0.88rem;
  font-weight: 600;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.calls-view .add-item-sub {
  font-size: 0.76rem;
  color: #64748b;
  display: flex;
  align-items: center;
  gap: 4px;
}

.calls-view .add-participant-footer {
  padding: 14px 20px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}

.calls-view .btn-add-cancel {
  padding: 8px 16px;
  border-radius: 10px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #475569;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
}
.calls-view .btn-add-cancel:hover {
  background: #f1f5f9;
}

.calls-view .btn-add-confirm {
  padding: 8px 18px;
  border-radius: 10px;
  border: none;
  background: #2563eb;
  color: #ffffff;
  font-size: 0.85rem;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.15s ease;
}
.calls-view .btn-add-confirm:hover:not(:disabled) {
  background: #1d4ed8;
}
.calls-view .btn-add-confirm:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
