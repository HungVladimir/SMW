<template>
  <section ref="groupList" class="groups-view" tabindex="-1">
    <header class="groups-header">
      <div class="group-search" role="search" :aria-label="t('groupsUi.search')">
        <UiIcon name="search-outline" />
        <input
          ref="groupSearchInput"
          v-model="groupSearchQuery"
          type="search"
          inputmode="search"
          :aria-label="t('groupsUi.search')"
          :placeholder="t('groupsUi.search')"
          :disabled="!groups.length"
        />
        <button
          v-if="groupSearchQuery"
          type="button"
          class="group-search-clear"
          :aria-label="t('groupsUi.clearSearch')"
          :title="t('groupsUi.clearSearch')"
          @click="clearGroupSearch"
        >
          <UiIcon name="close" width="16" height="16" />
        </button>
      </div>
      <button
        class="group-button group-primary"
        type="button"
        :disabled="busy"
        @click="createGroup"
      >
        <UiIcon name="plus" /> {{ t('groupsUi.create') }}
      </button>
    </header>
    <p v-if="errorMessage && !hasDialog" class="group-message group-message-error" role="alert">
      <UiIcon name="info" /> {{ errorMessage }}
    </p>

    <p v-if="loading && !groups.length" class="group-message" role="status">
      <LoadingIndicator>{{ t('groupsUi.loading') }}</LoadingIndicator>
    </p>
    <div v-else-if="!groups.length" class="group-empty">
      <div class="group-emblem"><UiIcon name="users" /></div>
      <h2>{{ t('groupsUi.noGroups') }}</h2>
      <p>{{ t('groupsUi.noGroupsHint') }}</p>
    </div>
    <p v-else-if="!visibleGroups.length" class="group-search-empty" role="status">
      {{ t('groupsUi.noSearchResults') }}
    </p>
    <div v-else class="group-grid" :aria-busy="loading">
      <article v-for="group in visibleGroups" :key="group.id" class="group-card">
        <div class="group-card-main">
          <div class="group-emblem"><UiIcon name="users" /></div>
          <div class="group-card-copy">
            <h2>{{ group.name }}</h2>
            <p>{{ t('groupsUi.count', { count: group.members.length }) }}</p>
          </div>
        </div>
        <div class="group-actions">
          <button
            class="group-button group-call"
            type="button"
            :disabled="busy || callState.activeCall"
            @click="callGroup(group)"
          >
            <UiIcon name="phone" /> {{ t('groupsUi.call') }}
          </button>
          <button
            class="group-button group-quiet"
            type="button"
            :disabled="busy"
            @click="editGroup(group)"
          >
            <UiIcon name="edit" /> {{ t('groupsUi.edit') }}
          </button>
          <button
            class="group-button group-quiet group-delete"
            type="button"
            :disabled="busy"
            @click="requestGroupDeletion(group)"
          >
            <UiIcon name="trash" /> {{ t('groupsUi.delete') }}
          </button>
        </div>
      </article>
    </div>
    <dialog
      ref="groupDialog"
      class="group-dialog"
      :class="{ 'group-dialog--delete': groupToDelete }"
      aria-labelledby="group-dialog-title"
      @cancel.prevent="closeGroupDialog"
      @close="restoreGroupFocus"
    >
      <template v-if="hasDialog">
        <header class="group-dialog-header">
          <h2 id="group-dialog-title">{{ dialogTitle }}</h2>
          <button
            class="group-button group-quiet group-dialog-close"
            type="button"
            :disabled="busy"
            :aria-label="t('common.close')"
            @click="closeGroupDialog"
          >
            <UiIcon name="close" />
          </button>
        </header>
        <div class="group-dialog-body" :aria-busy="busy">
          <p v-if="errorMessage" class="group-message group-message-error" role="alert">
            <UiIcon name="info" /> {{ errorMessage }}
          </p>
          <section v-if="editor" class="group-editor">
            <form id="saved-group-form" class="group-form" @submit.prevent="submitGroup">
              <div class="group-form-body">
                <label class="group-name-field">
                  {{ t('groupsUi.name') }}
                  <input
                    ref="groupNameInput"
                    v-model="editor.name"
                    required
                    maxlength="100"
                    :disabled="busy"
                    :placeholder="t('groupsUi.nameExample')"
                  />
                </label>
                <div class="group-roster-heading">
                  <h2>
                    {{ t('groupsUi.selected') }} <span>{{ editor.members.length }}</span>
                  </h2>
                  <span v-if="editor.members.length < 2">{{ t('groupsUi.minimum') }}</span>
                </div>
                <p v-if="!editor.members.length" class="group-roster-empty">
                  {{ t('groupsUi.chooseFromDirectory') }}
                </p>
                <ul v-else class="group-roster">
                  <li v-for="member in editor.members" :key="member.uuid">
                    <UserAvatar
                      class="group-member-avatar"
                      :name="groupMemberName(member)"
                      :email="member.email"
                      size="org"
                    />
                    <span class="group-member-details">
                      <strong>
                        <LoadingIndicator
                          v-if="busy && member.nameKey === 'groupsUi.loadingMember'"
                        >
                          {{ groupMemberName(member) }}
                        </LoadingIndicator>
                        <template v-else>{{ groupMemberName(member) }}</template>
                      </strong>
                      <small v-if="member.number" class="group-member-meta">
                        <ContactPresenceDot :status="member.status" connectivity-only />
                        {{ t('callUi.extension', { extension: member.number }) }}
                      </small>
                    </span>
                    <button
                      class="group-button group-remove"
                      type="button"
                      :disabled="busy"
                      :aria-label="t('groupsUi.removeMember', { name: groupMemberName(member) })"
                      :title="t('groupsUi.remove')"
                      @click="toggleMember(member)"
                    >
                      <UiIcon name="close" />
                    </button>
                  </li>
                </ul>
              </div>
            </form>
            <div class="group-directory">
              <h2>{{ t('groupsUi.chooseColleagues') }}</h2>
              <DirectoryPanel
                :active="showGroupDialog"
                picker
                :busy="busy"
                :my-extension="myExtension"
                :selected-ids="selectedIds"
                :load-contacts="loadContacts"
                :refresh-presence="refreshPresence"
                @toggle-member="toggleMember"
              />
            </div>
          </section>
          <p v-else-if="groupToDelete" class="group-delete-text">
            {{ t('groupsUi.confirmDelete', { name: groupToDelete.name }) }}
          </p>
        </div>
        <footer class="group-actions group-form-actions">
          <button
            ref="cancelGroupButton"
            class="group-button group-quiet"
            type="button"
            :disabled="busy"
            @click="closeGroupDialog"
          >
            {{ t('common.cancel') }}
          </button>
          <button
            v-if="editor"
            class="group-button group-primary"
            type="submit"
            form="saved-group-form"
            :disabled="busy || !editor.name.trim() || editor.members.length < 2"
          >
            <LoadingIndicator v-if="busy" />
            <UiIcon v-else name="check" /> {{ t('groupsUi.save') }}
          </button>
          <button
            v-else
            class="group-button group-danger"
            type="button"
            :disabled="busy"
            @click="confirmGroupDeletion"
          >
            <LoadingIndicator v-if="busy" />
            <UiIcon v-else name="trash" /> {{ t('groupsUi.delete') }}
          </button>
        </footer>
      </template>
    </dialog>
  </section>
</template>
<script setup>
import { t, translateError } from '@/i18n/index.js'
import {
  computed,
  nextTick,
  onActivated,
  onDeactivated,
  onMounted,
  onUnmounted,
  ref,
  watch,
} from 'vue'
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import ContactPresenceDot from '@/components/contacts/ContactPresenceDot.vue'
import DirectoryPanel from '@/components/contacts/DirectoryPanel.vue'
import { authService, callService, contactService, groupCallService } from '@/services/index.js'
import {
  deleteCallGroup,
  listCallGroups,
  saveCallGroup,
} from '@/services/data/callGroupsService.js'
import { captureSessionContext, isSessionContextCurrent } from '@/services/auth/sessionScope.js'
import { callState } from '@/state/callState.js'
import { directoryContactName, normalizeDirectoryText } from '@/utils/contactMapper.js'
import { logger } from '@/services/common/loggerService.js'

const emit = defineEmits(['called'])
const groups = ref([])
const groupSearchQuery = ref('')
const groupSearchInput = ref(null)
const groupList = ref(null)
const groupDialog = ref(null)
const editor = ref(null)
const groupToDelete = ref(null)
const groupNameInput = ref(null)
const cancelGroupButton = ref(null)
const active = ref(false)
const busy = ref(false)
const loading = ref(false)
const error = ref(null)

/** Lọc tên nhóm đã tải bằng quy tắc tìm kiếm không dấu của Danh bạ. */
const visibleGroups = computed(function findGroupsByName() {
  const keyword = normalizeDirectoryText(groupSearchQuery.value)
  if (!keyword) return groups.value

  /** Chỉ so tên nhóm để từ khóa trong danh bạ thành viên không làm đổi kết quả. */
  function matchesGroupName(group) {
    return normalizeDirectoryText(group.name).includes(keyword)
  }
  return groups.value.filter(matchesGroupName)
})

/** Xóa từ khóa và trả focus về ô tìm kiếm để tiếp tục nhập bằng bàn phím. */
function clearGroupSearch() {
  groupSearchQuery.value = ''
  groupSearchInput.value?.focus()
}

let version = 0
let groupsLoadVersion = 0

/** Dùng cùng một popup cho bản nháp thêm/sửa hoặc yêu cầu xác nhận xóa. */
const hasDialog = computed(function hasGroupDraft() {
  return Boolean(editor.value || groupToDelete.value)
})

/** Tạm cất popup khỏi lớp nổi khi có cuộc gọi đến để vẫn nghe hoặc từ chối được. */
const showGroupDialog = computed(function canShowGroupDialog() {
  return active.value && hasDialog.value && !callState.incomingCall
})

/** Chọn tiêu đề theo thao tác hiện tại, dùng luôn làm tên truy cập của popup. */
const dialogTitle = computed(function getGroupDialogTitle() {
  if (groupToDelete.value) return t('groupsUi.deleteTitle')
  return t(editor.value?.id ? 'groupsUi.editTitle' : 'groupsUi.create')
})

/** Dịch thông báo lỗi cho danh sách hoặc popup đang mở. */
const errorMessage = computed(function getGroupErrorMessage() {
  return error.value ? translateError(error.value.cause, error.value.key) : ''
})

/** Lấy danh sách UUID đã chọn để các lượt tìm kế tiếp đánh dấu đúng. */
const selectedIds = computed(() => editor.value?.members.map(memberId) || [])
/** Bỏ số của chính người dùng khỏi bộ chọn. */
const myExtension = computed(() => authService.getCurrentExtension())

/** Hiển thị tên thật hoặc dịch nhãn trạng thái khi chưa có thông tin thành viên. */
function groupMemberName(member) {
  if (member.nameKey === 'groupsUi.loadingMember' && !busy.value) return t('logic.common.anonymous')
  return member.nameKey ? t(member.nameKey) : directoryContactName(member)
}

/** Lấy định danh ổn định của thành viên nhóm. */
function memberId(member) {
  return member.uuid
}

/** Chỉ áp kết quả của màn hiện tại và phiên vẫn còn hiệu lực. */
function stillActive(context, viewVersion) {
  return active.value && version === viewVersion && isSessionContextCurrent(context)
}

/** Mở form tạo nhóm tại tab hiện tại, giữ danh sách nhóm phía sau. */
function createGroup() {
  if (busy.value) return
  error.value = null
  editor.value = { id: '', name: '', members: [] }
}

/** Dựng nhanh state sửa nhóm từ danh bạ đã có trong RAM trước khi bổ sung các thành viên còn thiếu. */
function buildImmediateGroupEditor(group) {
  /** Lấy bản ghi thành viên đã có trong RAM danh bạ để hiển thị ngay không chớp khung danh sách. */
  function resolveKnownMember(uuid) {
    return (
      contactService.findContactByUuid?.(uuid) || {
        uuid,
        nameKey: 'groupsUi.loadingMember',
      }
    )
  }
  return {
    id: group.id,
    name: group.name,
    members: (group.members || []).map(resolveKnownMember),
  }
}

/** Tải danh sách khi mở tab lần đầu hoặc quay lại màn gọi sau khi rời trang. */
async function loadGroups() {
  const viewVersion = version
  const context = captureSessionContext()
  const startLoadVersion = ++groupsLoadVersion
  loading.value = !groups.value.length
  error.value = null
  try {
    const items = await listCallGroups(authService.getToken())
    if (!stillActive(context, viewVersion) || groupsLoadVersion !== startLoadVersion) return
    groups.value = items
    if (!items.length) groupSearchQuery.value = ''
  } catch (failure) {
    if (stillActive(context, viewVersion) && groupsLoadVersion === startLoadVersion) {
      logger.error('API', 'Tải danh sách nhóm gọi thất bại:', failure)
      if (failure?.status === 401 || failure?.status === 403) {
        groups.value = []
        groupSearchQuery.value = ''
      }
      error.value = { cause: failure, key: 'groupsUi.loadFailed' }
    }
  } finally {
    if (stillActive(context, viewVersion) && groupsLoadVersion === startLoadVersion) {
      loading.value = false
    }
  }
}

/** Dọn popup sau khi hủy, hoàn tất ghi dữ liệu hoặc rời màn gọi. */
function clearGroupDraft() {
  editor.value = null
  groupToDelete.value = null
  error.value = null
}

/** Chặn hủy popup khi backend đang xử lý để người dùng thấy đúng kết quả ghi. */
function closeGroupDialog() {
  if (!busy.value) clearGroupDraft()
}

/** Đồng bộ lớp dialog native và ưu tiên nút Hủy khi xác nhận xóa. */
function syncGroupDialog(visible) {
  const dialog = groupDialog.value
  if (!dialog?.isConnected) return
  if (!visible) {
    if (dialog.open) dialog.close()
    return
  }
  if (!dialog.open) dialog.showModal()
  if (editor.value) groupNameInput.value?.focus()
  else cancelGroupButton.value?.focus()
}

/** Trả focus về vùng danh sách nếu nút đã biến mất sau khi thêm hoặc xóa nhóm. */
function restoreGroupFocus() {
  if (active.value && !hasDialog.value && document.activeElement === document.body) {
    groupList.value?.focus()
  }
}

/** Tránh gọi GET hai lần khi cả onMounted và onActivated chạy lúc gắn KeepAlive. */
function activateGroups() {
  if (active.value) return
  active.value = true
  void loadGroups()
}

/** Vô hiệu hóa kết quả đang chờ và tắt lớp modal khi màn gọi được cất vào KeepAlive. */
function hideGroups() {
  active.value = false
  version += 1
  loading.value = false
  busy.value = false
  clearGroupDraft()
  if (groupDialog.value?.open) groupDialog.value.close()
}

watch(showGroupDialog, syncGroupDialog, { flush: 'post' })
onMounted(activateGroups)
onActivated(activateGroups)
onDeactivated(hideGroups)
onUnmounted(hideGroups)

/** Nạp lại trạng thái thành viên của popup sau khi WebSocket nối lại. */
function refreshSelectedMembersAfterReconnect() {
  if (!showGroupDialog.value || !editor.value) return
  /** Bỏ mục giữ chỗ vì các UUID này chưa có liên hệ trong danh bạ để hiển thị trạng thái. */
  function isDirectoryMember(member) {
    return Boolean(member.number)
  }
  refreshPresence(editor.value.members.filter(isDirectoryMember), true)
}

/** Đăng ký làm mới trạng thái cho danh sách thành viên đã chọn, kể cả ngoài kết quả tìm kiếm. */
function listenForGroupPresenceReconnect() {
  window.addEventListener('smartcall-directory-reconnect', refreshSelectedMembersAfterReconnect)
}

/** Gỡ listener khi bỏ màn nhóm để popup đã đóng không tiếp tục làm mới presence. */
function stopGroupPresenceReconnect() {
  window.removeEventListener('smartcall-directory-reconnect', refreshSelectedMembersAfterReconnect)
}

onMounted(listenForGroupPresenceReconnect)
onUnmounted(stopGroupPresenceReconnect)

/** Chuyển phần tử liên hệ sang cặp [uuid, contact] để tra cứu nhanh khi mở trình sửa nhóm. */
function toContactMapEntry(contact) {
  return [contact.uuid, contact]
}

/** Tải thông tin thành viên hiện tại của nhóm và cập nhật mà không xóa nội dung người dùng đang sửa. */
async function loadGroupForEditing(group, context, viewVersion) {
  const contacts = await contactService.getSavedGroupMembers(group.members)
  if (!stillActive(context, viewVersion) || editor.value?.id !== group.id) return
  const byId = new Map(contacts.map(toContactMapEntry))
  /** Giữ cả UUID đã rời danh bạ để người dùng có thể chủ động gỡ khỏi nhóm. */
  function resolveGroupMember(uuid) {
    return byId.get(uuid) || { uuid, nameKey: 'groupsUi.missingMember' }
  }
  /** Cập nhật chi tiết thành viên từ backend cho từng UUID hiện có trong trình sửa. */
  function hydrateExistingMember(member) {
    return byId.get(member.uuid) || resolveGroupMember(member.uuid)
  }
  editor.value.members = editor.value.members.map(hydrateExistingMember)
  // Service cập nhật các liên hệ reactive theo UUID. Có thể sửa nhóm trong lúc chờ presence.
  refreshPresence(contacts)
}

/** Tra lại thành viên qua UUID và giữ mục đã rời danh bạ để người dùng có thể bỏ. */
async function editGroup(group) {
  if (busy.value) return
  editor.value = buildImmediateGroupEditor(group)
  /** Bọc tác vụ nạp dữ liệu sửa nhóm cho hàng đợi khóa thao tác. */
  function runLoadGroupForEditing(context, viewVersion) {
    return loadGroupForEditing(group, context, viewVersion)
  }
  await perform(runLoadGroupForEditing)
  await nextTick()
  if (showGroupDialog.value && editor.value?.id === group.id) groupNameInput.value?.focus()
}

/** Chọn hoặc bỏ một UUID độc lập với từ khóa đang tìm. */
function toggleMember(contact) {
  if (busy.value || !editor.value || !contact.uuid) return
  const members = editor.value.members
  const index = members.findIndex((member) => member.uuid === contact.uuid)
  if (index >= 0) members.splice(index, 1)
  else if (members.length < 100) members.push(contact)
  else error.value = { key: 'groupsUi.limit' }
}

/** Khóa thao tác lúc chờ backend và ngăn kết quả muộn từ view cũ. */
async function perform(action) {
  if (busy.value) return
  const context = captureSessionContext()
  const viewVersion = version
  busy.value = true
  error.value = null
  try {
    await action(context, viewVersion)
  } catch (failure) {
    if (stillActive(context, viewVersion)) {
      logger.error('CALL', 'Thao tác trên nhóm gọi thất bại:', failure)
      if (hasDialog.value) error.value = { cause: failure, key: 'groupsUi.actionFailed' }
      else showGroupToast(translateError(failure, 'groupsUi.actionFailed'), 'error')
    }
  } finally {
    if (stillActive(context, viewVersion)) busy.value = false
  }
}

/** Gửi phản hồi thao tác nhóm đến toast chung để tự ẩn mà không đẩy bố cục danh sách. */
function showGroupToast(message, type) {
  window.dispatchEvent(
    new CustomEvent('app-toast', {
      detail: { message, type },
    }),
  )
}

/** Gửi nhóm đang chỉnh sửa lên backend và chỉ cập nhật danh sách khi đã có phản hồi lưu thành công. */
async function saveDraftGroup(draft, context, viewVersion) {
  const saved = await saveCallGroup(authService.getToken(), draft.id, draft.name, selectedIds.value)
  if (!stillActive(context, viewVersion)) return
  if (!saved?.id || !Array.isArray(saved.members)) throw new Error('Thiếu thông tin nhóm đã lưu.')
  groupsLoadVersion += 1
  const savedIndex = groups.value.findIndex((group) => group.id === saved.id)
  if (savedIndex < 0) {
    groups.value.push(saved)
    // Bỏ bộ lọc sau khi tạo để nhóm vừa lưu luôn xuất hiện ngay trong danh sách.
    groupSearchQuery.value = ''
  } else groups.value.splice(savedIndex, 1, saved)
  clearGroupDraft()
  showGroupToast(t('groupsUi.saved'), 'success')
}

/** Thêm hoặc cập nhật danh sách sau ACK từ backend. */
async function submitGroup() {
  const draft = editor.value
  if (!draft?.name.trim() || selectedIds.value.length < 2) return
  /** Bọc tác vụ lưu bản nháp nhóm cho hàng đợi khóa thao tác. */
  function runSaveDraftGroup(context, viewVersion) {
    return saveDraftGroup(draft, context, viewVersion)
  }
  await perform(runSaveDraftGroup)
}

/** Gửi lệnh xóa nhóm lên backend rồi cập nhật lại danh sách nhóm đang mở. */
async function deleteSelectedGroup(group, context, viewVersion) {
  const result = await deleteCallGroup(authService.getToken(), group.id)
  if (!stillActive(context, viewVersion)) return
  if (result?.deleted !== true) throw new Error('Thiếu xác nhận đã xóa nhóm.')
  groupsLoadVersion += 1
  groups.value = groups.value.filter((item) => item.id !== group.id)
  if (!groups.value.length) groupSearchQuery.value = ''
  clearGroupDraft()
  showGroupToast(t('groupsUi.deleted'), 'success')
}

/** Đưa đúng tên nhóm vào popup để người dùng xác nhận trước khi gửi DELETE. */
function requestGroupDeletion(group) {
  if (busy.value) return
  error.value = null
  groupToDelete.value = group
}

/** Chỉ gửi lệnh xóa sau khi bấm nút Xóa trong popup. */
async function confirmGroupDeletion() {
  const group = groupToDelete.value
  if (!group) return
  /** Bọc tác vụ xóa nhóm được chọn cho hàng đợi khóa thao tác. */
  function runDeleteSelectedGroup(context, viewVersion) {
    return deleteSelectedGroup(group, context, viewVersion)
  }
  await perform(runDeleteSelectedGroup)
}

/** Ghép lý do từ danh bạ và số người đã rời danh bạ khi hiển thị kết quả xác minh. */
function groupRejectionDetails(result, missing) {
  const reasons = [...result.rejected]
  if (missing) reasons.push(t('groupsUi.missingMembers', { count: missing }))
  return reasons.join(', ')
}

/** Kiểm tra danh sách thành viên hiện hành, xác nhận các trường hợp rút gọn và khởi tạo cuộc gọi nhóm. */
async function executeGroupCall(group, context, viewVersion) {
  const members = await contactService.getSavedGroupMembers(group.members)
  const result = await contactService.prepareGroupTargets(members)
  // Chặn mở cuộc gọi mới nếu màn đã rời đi hoặc đã phát sinh cuộc gọi khác trong lúc tra cứu.
  if (!stillActive(context, viewVersion) || callState.activeCall || callService.isDialing) return
  const missing = group.members.length - members.length
  const reasons = groupRejectionDetails(result, missing)
  if (!result.extensions.length) {
    const key = reasons ? 'groupsUi.noAvailableWithReasons' : 'groupsUi.noAvailable'
    showGroupToast(t(key, { reasons }), 'warning')
    return
  }
  if (result.extensions.length === 1) {
    const confirmation = t('groupsUi.confirmSingle')
    const prompt = reasons
      ? `${t('groupsUi.rejected', { reasons })}\n\n${confirmation}`
      : confirmation
    if (!confirm(prompt)) return
  }
  if (
    reasons &&
    result.extensions.length > 1 &&
    !confirm(
      t('groupsUi.confirmRemaining', {
        notice: t('groupsUi.rejected', { reasons }),
        count: result.extensions.length,
      }),
    )
  )
    return
  let started = await groupCallService.startGroupCall(result.extensions, {
    groupTitle: group.name,
    requireGroupConfirmation: true,
  })
  if (!stillActive(context, viewVersion)) return
  if (started?.reason === 'TARGET_AVAILABILITY_CHANGED' && started.extension) {
    if (!confirm(t('groupsUi.confirmSingle'))) return
    started = await callService.startCall(started.extension, {
      expectedUuid: started.expectedUuid,
    })
    if (!stillActive(context, viewVersion)) return
  }
  if (!started?.success) {
    const key =
      started?.reason === 'NO_AVAILABLE_TARGETS' ? 'groupsUi.noAvailable' : 'groupsUi.callFailed'
    showGroupToast(t(key), 'warning')
    return
  }
  emit('called')
}

/** Lấy máy lẻ mới nhất, kiểm tra presence và gọi nhóm qua luồng host hiện có. */
async function callGroup(group) {
  if (callState.activeCall || callService.isDialing) return
  /** Bọc tác vụ quay số nhóm cho hàng đợi khóa thao tác. */
  function runExecuteGroupCall(context, viewVersion) {
    return executeGroupCall(group, context, viewVersion)
  }
  await perform(runExecuteGroupCall)
}

/** Đọc kết quả chọn thành viên từ dịch vụ danh bạ. */
function loadContacts(query) {
  return contactService.listPublishedContacts(query)
}

/** Cập nhật presence của trang bộ chọn đang mở. */
function refreshPresence(contacts, force) {
  void contactService.refreshDirectoryPresence(contacts, force)
}
</script>

<style scoped>
.groups-view {
  --group-ink: #122943;
  --group-muted: #526981;
  --group-line: #dce6f0;
  --group-blue: #1765c5;
  --group-blue-soft: #eaf3fe;
  --group-danger: #ac343d;
  color: var(--group-ink);
  font-family: Inter, 'Segoe UI', system-ui, sans-serif;
}
.groups-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding-bottom: 8px;
  margin-bottom: 10px;
  border-bottom: 1px solid var(--group-line);
}
.group-search {
  display: flex;
  flex: 1 1 136px;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: 40px;
  padding: 0 12px;
  border: 1px solid #cbd5e1;
  border-radius: 20px;
  background: #fff;
}
.group-search:focus-within {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px #dbeafe;
}
.group-search > svg {
  flex-shrink: 0;
}
.group-search input {
  width: 100%;
  min-width: 0;
  padding: 8px 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.88rem;
}
.group-search input::-webkit-search-cancel-button {
  display: none;
}
.group-search-clear {
  display: inline-grid;
  flex: 0 0 26px;
  place-items: center;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--group-muted);
  cursor: pointer;
}
.group-search-clear:hover {
  background: var(--group-blue-soft);
  color: var(--group-blue);
}
.group-search-clear:focus-visible {
  outline: 2px solid #327fdb;
  outline-offset: 2px;
}
.group-search-empty {
  margin: 0;
  padding: 28px 12px;
  color: var(--group-muted);
  text-align: center;
  font-size: 0.88rem;
}
.group-card-copy p {
  margin: 0;
  color: var(--group-muted);
  font-size: 0.88rem;
  line-height: 1.55;
}
.group-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr));
  gap: 16px;
}
.group-card,
.group-form,
.group-directory,
.group-empty {
  border: 1px solid var(--group-line);
  border-radius: 14px;
  background: #fff;
}
.group-card {
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-shadow: 0 2px 6px #12294308;
}
.group-card-main {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 19px 17px;
}
.group-emblem {
  width: 47px;
  height: 47px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  border-radius: 12px;
  background: var(--group-blue-soft);
  color: var(--group-blue);
  font-size: 1.35rem;
}
.group-card-copy {
  min-width: 0;
}
.group-card h2,
.group-form h2,
.group-directory h2,
.group-empty h2 {
  margin: 0;
  font-size: 1rem;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.group-card-copy p {
  margin-top: 3px;
}
.group-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  padding: 12px;
  border-top: 1px solid var(--group-line);
}
.group-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 40px;
  padding: 7px 12px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--group-ink);
  cursor: pointer;
  font: inherit;
  font-weight: 650;
  font-size: 0.84rem;
  white-space: nowrap;
}
.group-button:not(:disabled):focus-visible,
.group-name-field input:focus-visible {
  outline: 2px solid var(--group-blue);
  outline-offset: 3px;
}
.group-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.group-primary {
  background: var(--group-blue);
  color: #fff;
  padding-inline: 16px;
}
.group-primary:hover:not(:disabled) {
  background: #1256a8;
}
.group-call {
  margin-right: auto;
  min-width: 84px;
  background: var(--group-blue-soft);
  color: #135aaf;
}
.group-quiet {
  color: var(--group-muted);
}
.group-call:hover:not(:disabled),
.group-quiet:hover:not(:disabled),
.group-remove:hover:not(:disabled) {
  background: #eaf2fb;
  color: #1256a8;
}
.group-delete:hover:not(:disabled) {
  background: #fcecef;
  color: var(--group-danger);
}
.group-danger {
  background: var(--group-danger);
  color: #fff;
}
.group-danger:hover:not(:disabled) {
  background: #8c2631;
}
.group-empty {
  display: grid;
  justify-items: center;
  gap: 10px;
  padding: clamp(25px, 5vw, 56px) 16px;
  text-align: center;
}
.group-empty p {
  margin: 0 0 6px;
  color: var(--group-muted);
}
.group-message {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 10px 13px;
  border: 1px solid #d2e4fb;
  border-radius: 8px;
  background: #eef6ff;
  color: #214c77;
  margin: 0 0 16px;
  font-size: 0.86rem;
}
.group-message-error {
  border-color: #efcdd1;
  background: #fdf1f2;
  color: #8c2631;
}
.group-dialog {
  position: fixed;
  inset: 0;
  box-sizing: border-box;
  width: min(940px, calc(100% - 32px));
  max-width: none;
  max-height: calc(100dvh - 32px);
  margin: auto;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--group-line);
  border-radius: 18px;
  background: #fff;
  color: var(--group-ink);
  box-shadow: 0 20px 65px #12294340;
}
.group-dialog[open] {
  display: flex;
  flex-direction: column;
}
.group-dialog::backdrop {
  background: #0f203b80;
}
.group-dialog--delete {
  width: min(460px, calc(100% - 32px));
}
.group-dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px 10px 20px;
  border-bottom: 1px solid var(--group-line);
}
.group-dialog-header h2 {
  margin: 0;
  font-size: 1.13rem;
}
.group-dialog-close {
  padding: 8px;
  font-size: 1.1rem;
}
.group-dialog-body {
  min-height: 0;
  padding: 16px;
  overflow: auto;
  overscroll-behavior: contain;
}
.group-delete-text {
  margin: 4px;
  overflow-wrap: anywhere;
  line-height: 1.5;
}
.group-editor {
  display: grid;
  align-items: start;
  grid-template-columns: minmax(245px, 1fr) minmax(0, 1.62fr);
  gap: 16px;
}
.group-form,
.group-directory {
  min-width: 0;
}
.group-form-body {
  padding: 17px;
}
.group-name-field {
  display: grid;
  gap: 8px;
  font-weight: 650;
  font-size: 0.88rem;
}
.group-name-field input {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  min-height: 43px;
  border: 1px solid #c6d6e7;
  border-radius: 8px;
  padding: 8px 11px;
  color: var(--group-ink);
  background: #f9fbfe;
  font: inherit;
  font-weight: 400;
}
.group-roster-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-top: 23px;
}
.group-roster-heading h2 span {
  display: inline-grid;
  place-items: center;
  min-width: 22px;
  height: 22px;
  margin-left: 4px;
  padding-inline: 3px;
  border-radius: 8px;
  background: var(--group-blue-soft);
  color: var(--group-blue);
  font-size: 0.75rem;
}
.group-roster-heading > span,
.group-roster-empty {
  color: var(--group-muted);
  font-size: 0.78rem;
}
.group-roster {
  max-height: 292px;
  overflow: auto;
  list-style: none;
  padding: 0 2px 0 0;
  margin: 9px 0 0;
}
.group-roster li {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  padding: 6px 0;
}
.group-roster li + li {
  border-top: 1px solid #edf2f7;
}
.group-member-avatar {
  display: grid;
  place-items: center;
  flex: 0 0 32px;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  color: #fff;
  font-size: 0.69rem;
  font-weight: 700;
}
.group-member-details {
  display: grid;
  gap: 2px;
  min-width: 0;
  flex: 1;
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}
.group-member-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--group-muted);
}
.group-remove {
  min-width: 36px;
  padding-inline: 6px;
  color: var(--group-muted);
}
.group-form-actions {
  justify-content: flex-end;
  padding-inline: 16px;
}
.group-directory {
  padding: 15px 13px 13px;
}
.group-directory > h2 {
  padding: 0 4px 12px;
}
.group-directory :deep(.contacts-col) {
  max-width: none;
}
.group-directory :deep(.directory-panel) {
  height: clamp(275px, 53dvh, 470px);
  box-shadow: none;
}
@media (max-width: 690px) {
  .group-editor {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 520px) {
  .group-dialog {
    width: calc(100% - 16px);
    max-height: calc(100dvh - 16px);
  }
  .group-dialog-body {
    padding: 10px;
  }
  .group-grid {
    gap: 11px;
  }
  .group-directory {
    padding-inline: 8px;
  }
}
</style>
