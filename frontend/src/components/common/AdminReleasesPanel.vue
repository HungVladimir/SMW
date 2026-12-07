<template>
  <div class="releases-panel">
    <div class="releases-grid">
      <!-- Cột trái: Form phát hành bản cập nhật APK mới -->
      <div class="releases-card">
        <h3>{{ t('admin.releases.uploadTitle') }}</h3>

        <form class="releases-form" @submit.prevent="submitUploadForm">
          <div class="releases-form-row">
            <label class="releases-field">
              <span>{{ t('admin.releases.versionCodeLabel') }}</span>
              <input
                v-model="versionCode"
                type="number"
                min="1"
                step="1"
                required
                :placeholder="t('admin.releases.versionCodePlaceholder')"
                :disabled="uploading"
                @input="clearLocalValidationError"
              />
            </label>
            <label class="releases-field">
              <span>{{ t('admin.releases.versionNameLabel') }}</span>
              <input
                v-model.trim="versionName"
                type="text"
                maxlength="64"
                required
                :placeholder="t('admin.releases.versionNamePlaceholder')"
                :disabled="uploading"
                @input="clearLocalValidationError"
              />
            </label>
          </div>

          <label class="releases-field">
            <span>{{ t('admin.releases.apkFileLabel') }}</span>
            <input
              ref="fileInputRef"
              type="file"
              accept=".apk"
              required
              :disabled="uploading"
              @change="handleApkFileChange"
            />
          </label>

          <label class="releases-field">
            <span>{{ t('admin.releases.releaseNotesLabel') }}</span>
            <textarea
              v-model="releaseNotes"
              rows="3"
              maxlength="4000"
              :placeholder="t('admin.releases.releaseNotesPlaceholder')"
              :disabled="uploading"
            />
          </label>

          <label class="releases-checkbox-row">
            <input v-model="forceUpdate" type="checkbox" :disabled="uploading" />
            <span>{{ t('admin.releases.forceUpdateLabel') }}</span>
          </label>

          <button type="submit" class="release-btn release-btn--primary" :disabled="uploading">
            {{ t(uploading ? 'admin.releases.uploading' : 'admin.releases.uploadSubmit') }}
          </button>

          <div v-if="uploading || uploadProgress > 0" class="releases-progress-wrap">
            <div
              class="releases-progress-track"
              role="progressbar"
              :aria-valuenow="uploadProgress"
              aria-valuemin="0"
              aria-valuemax="100"
              :aria-label="t('admin.releases.uploadProgress', { percent: uploadProgress })"
            >
              <div class="releases-progress-bar" :style="{ width: `${uploadProgress}%` }"></div>
            </div>
            <span class="releases-progress-text">
              {{ t('admin.releases.uploadProgress', { percent: uploadProgress }) }}
            </span>
          </div>

          <div
            v-if="displayedUploadStatus"
            class="releases-status"
            :class="displayedUploadStatus.ok ? 'is-ok' : 'is-err'"
            :role="displayedUploadStatus.ok ? 'status' : 'alert'"
          >
            {{ displayedUploadStatus.message }}
          </div>
        </form>
      </div>

      <!-- Cột phải: API Check Update cho Android & JSON thực tế -->
      <div class="releases-card">
        <h3>{{ t('admin.releases.apiCardTitle') }}</h3>

        <div class="releases-api-box">
          <span class="releases-api-url">{{ apiEndpoint || t('admin.releases.loading') }}</span>
          <button
            type="button"
            class="release-btn release-btn--outline release-btn--sm"
            :disabled="!apiEndpoint"
            @click="emitCopyApiEndpoint"
          >
            {{ t(copied ? 'admin.releases.copied' : 'admin.releases.copy') }}
          </button>
        </div>

        <div
          v-if="copyStatus"
          class="releases-status"
          :class="copyStatus.ok ? 'is-ok' : 'is-err'"
          :role="copyStatus.ok ? 'status' : 'alert'"
        >
          {{ copyStatus.message }}
        </div>

        <p class="releases-preview-label">{{ t('admin.releases.jsonPreviewLabel') }}</p>
        <pre class="releases-json-preview">{{ formattedJsonPreview }}</pre>

        <div class="releases-latest-wrap">
          <a
            v-if="latest?.apkUrl"
            class="release-btn release-btn--primary release-btn--sm"
            :href="latest.apkUrl"
            download
          >
            {{ t('admin.releases.downloadLatest', { version: latest.versionName }) }}
          </a>
          <span v-else class="releases-muted-note">{{ t('admin.releases.noApkPublished') }}</span>
        </div>
      </div>
    </div>

    <!-- Bảng lịch sử các phiên bản đã phát hành -->
    <div class="releases-card">
      <h3>{{ t('admin.releases.historyTitle') }}</h3>

      <p v-if="loading && !history.length" class="releases-muted-note" role="status">
        {{ t('admin.releases.loading') }}
      </p>

      <div v-else class="releases-table-wrap">
        <table class="releases-table">
          <thead>
            <tr>
              <th>{{ t('admin.releases.colVersion') }}</th>
              <th>{{ t('admin.releases.colSize') }}</th>
              <th>{{ t('admin.releases.colNotes') }}</th>
              <th>{{ t('admin.releases.colTime') }}</th>
              <th>{{ t('admin.releases.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!history.length">
              <td colspan="5" class="releases-empty-cell">
                {{ t('admin.releases.emptyHistory') }}
              </td>
            </tr>
            <tr v-for="(item, index) in history" :key="item.id">
              <td>
                <div class="releases-version-cell">
                  <strong>{{
                    t('admin.releases.versionPrefix', { version: item.versionName })
                  }}</strong>
                  <span class="releases-code-text">
                    {{ t('admin.releases.versionCodeBadge', { code: item.versionCode }) }}
                  </span>
                  <span v-if="index === 0" class="releases-badge releases-badge--latest">
                    {{ t('admin.releases.latestBadge') }}
                  </span>
                  <span v-if="item.forceUpdate" class="releases-badge releases-badge--force">
                    {{ t('admin.releases.forceBadge') }}
                  </span>
                </div>
              </td>
              <td>{{ formatReleaseSize(item.fileSize) }}</td>
              <td class="releases-notes-cell">{{ item.releaseNotes || t('admin.noData') }}</td>
              <td>{{ formatTimestamp(item.updatedAt || item.createdAt) }}</td>
              <td>
                <div class="releases-row-actions">
                  <a
                    class="release-btn release-btn--outline release-btn--sm"
                    :href="item.apkUrl"
                    download
                  >
                    {{ t('admin.releases.downloadAction') }}
                  </a>

                  <template v-if="confirmDeleteId !== item.id">
                    <button
                      type="button"
                      class="release-btn release-btn--danger release-btn--sm"
                      :disabled="Boolean(deletingId)"
                      @click="requestDeleteConfirm(item.id)"
                    >
                      {{ t('admin.releases.deleteAction') }}
                    </button>
                  </template>
                  <div v-else class="releases-delete-confirm">
                    <span class="releases-confirm-label">
                      {{ t('admin.releases.confirmDeleteQuestion', { version: item.versionName }) }}
                    </span>
                    <button
                      type="button"
                      class="release-btn release-btn--danger release-btn--sm"
                      :disabled="Boolean(deletingId)"
                      @click="confirmDeleteRelease(item.id)"
                    >
                      {{ t('admin.confirmDelete') }}
                    </button>
                    <button
                      type="button"
                      class="release-btn release-btn--neutral release-btn--sm"
                      :disabled="Boolean(deletingId)"
                      @click="cancelDeleteConfirm"
                    >
                      {{ t('common.cancel') }}
                    </button>
                  </div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, shallowRef, watch } from 'vue'
import { t } from '@/i18n/index.js'
import { formatApkFileSize } from '@/services/data/releaseService.js'

const props = defineProps({
  apiEndpoint: { type: String, default: '' },
  latest: { type: Object, default: null },
  history: { type: Array, default: () => [] },
  checkUpdatePayload: { type: Object, default: null },
  previewError: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  uploading: { type: Boolean, default: false },
  uploadProgress: { type: Number, default: 0 },
  uploadStatus: { type: Object, default: null },
  deletingId: { type: String, default: '' },
  copied: { type: Boolean, default: false },
  copyStatus: { type: Object, default: null },
  resetKey: { type: Number, default: 0 },
  formatTimestamp: { type: Function, required: true },
})

const emit = defineEmits(['upload', 'delete', 'copy'])

const versionCode = ref('')
const versionName = ref('')
const releaseNotes = ref('')
const forceUpdate = ref(false)
const selectedFile = shallowRef(null)
const fileInputRef = ref(null)
const localValidationError = ref('')
const confirmDeleteId = ref('')

/** Dọn thông báo kiểm tra đầu vào cục bộ khi người dùng sửa lại thông tin biểu mẫu. */
function clearLocalValidationError() {
  if (localValidationError.value) localValidationError.value = ''
}

/** Cập nhật đối tượng tệp APK vừa chọn từ input file và xóa lỗi kiểm tra cũ nếu có. */
function handleApkFileChange(event) {
  selectedFile.value = event?.target?.files?.[0] || null
  clearLocalValidationError()
}

/** Xóa trắng toàn bộ biểu mẫu upload sau khi backend đã xác nhận phát hành thành công. */
function resetUploadForm() {
  versionCode.value = ''
  versionName.value = ''
  releaseNotes.value = ''
  forceUpdate.value = false
  selectedFile.value = null
  localValidationError.value = ''
  if (fileInputRef.value) {
    fileInputRef.value.value = ''
  }
}

/** Lấy giá trị resetKey để kích hoạt dọn form mỗi khi AdminView tăng khóa sau upload thành công. */
function readResetKey() {
  return props.resetKey
}
watch(readResetKey, resetUploadForm)

/** Kiểm tra một dòng lịch sử có trùng ID phiên bản đang mở hộp xác nhận xóa hay không. */
function matchesConfirmDeleteId(item) {
  return item?.id === confirmDeleteId.value
}

/** Lấy danh sách lịch sử hiện tại để đóng xác nhận nếu bản ghi đã bị xóa hoặc tải lại. */
function readHistoryItems() {
  return props.history
}

/** Đóng hộp xác nhận xóa nếu dòng tương ứng không còn trong danh sách lịch sử mới. */
function syncConfirmDeleteState() {
  if (confirmDeleteId.value && !props.history.some(matchesConfirmDeleteId)) {
    confirmDeleteId.value = ''
  }
}
watch(readHistoryItems, syncConfirmDeleteState)

/** Chọn trạng thái hiển thị dưới form upload, ưu tiên cảnh báo kiểm tra đầu vào tại chỗ. */
function resolveDisplayedUploadStatus() {
  if (localValidationError.value) {
    return { ok: false, message: localValidationError.value }
  }
  return props.uploadStatus
}
/** Thông báo thành công hoặc lỗi hiển thị ngay dưới biểu mẫu phát hành APK. */
const displayedUploadStatus = computed(resolveDisplayedUploadStatus)

/** Chuyển dữ liệu JSON thực tế từ /api/v1/check-update sang chuỗi định dạng dễ đọc. */
function buildJsonPreviewText() {
  if (props.checkUpdatePayload) {
    return JSON.stringify(props.checkUpdatePayload, null, 2)
  }
  if (props.previewError) {
    return props.previewError
  }
  return t('admin.releases.loading')
}
/** Chuỗi JSON hiển thị trong khối preview của card API Check Update. */
const formattedJsonPreview = computed(buildJsonPreviewText)

/** Định dạng kích thước file APK trong bảng lịch sử phiên bản. */
function formatReleaseSize(bytes) {
  return formatApkFileSize(bytes, { emptyText: t('admin.releases.zeroBytes') })
}

/** Kiểm tra dữ liệu nhập hợp lệ rồi phát sự kiện upload lên AdminView xử lý qua service. */
function submitUploadForm() {
  // Không phát thêm yêu cầu mới trong lúc trình duyệt đang stream tệp APK lên backend.
  if (props.uploading) return
  const parsedCode = Number.parseInt(String(versionCode.value ?? ''), 10)
  if (!Number.isFinite(parsedCode) || parsedCode <= 0) {
    localValidationError.value = t('admin.releases.invalidVersionCode')
    return
  }
  const cleanedName = String(versionName.value || '').trim()
  if (!cleanedName) {
    localValidationError.value = t('admin.releases.versionNameRequired')
    return
  }
  if (!selectedFile.value) {
    localValidationError.value = t('admin.releases.fileRequired')
    return
  }
  if (selectedFile.value.name && !/\.apk$/i.test(String(selectedFile.value.name).trim())) {
    localValidationError.value = t('admin.releases.apkExtensionRequired')
    return
  }
  localValidationError.value = ''
  emit('upload', {
    versionCode: parsedCode,
    versionName: cleanedName,
    releaseNotes: releaseNotes.value,
    forceUpdate: forceUpdate.value,
    file: selectedFile.value,
  })
}

/** Phát yêu cầu sao chép liên kết API kiểm tra cập nhật lên AdminView thực hiện clipboard. */
function emitCopyApiEndpoint() {
  if (!props.apiEndpoint) return
  emit('copy', props.apiEndpoint)
}

/** Mở hộp xác nhận xóa ngay tại hàng phiên bản để tránh bấm nhầm xóa file APK. */
function requestDeleteConfirm(releaseId) {
  confirmDeleteId.value = releaseId
}

/** Đóng hộp xác nhận xóa khi quản trị viên hủy thao tác. */
function cancelDeleteConfirm() {
  confirmDeleteId.value = ''
}

/** Xác nhận xóa và phát sự kiện lên AdminView để gọi API DELETE /api/admin/releases/{id}. */
function confirmDeleteRelease(releaseId) {
  confirmDeleteId.value = ''
  emit('delete', releaseId)
}
</script>

<style scoped>
.releases-panel {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.releases-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}

.releases-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 18px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.releases-card h3 {
  margin: 0;
  font-size: 1rem;
  font-weight: 700;
  color: #0f172a;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}

.releases-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.releases-form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.releases-field {
  display: grid;
  gap: 6px;
  color: #334155;
  font-size: 0.84rem;
  font-weight: 600;
  min-width: 0;
}

.releases-field input,
.releases-field textarea {
  box-sizing: border-box;
  width: 100%;
  padding: 9px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #ffffff;
  color: #0f172a;
  font: inherit;
  font-weight: 400;
}

.releases-field textarea {
  min-height: 82px;
  resize: vertical;
}

.releases-field :is(input, textarea):focus {
  outline: 2px solid #bfdbfe;
  border-color: #2563eb;
}

.releases-checkbox-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 0.88rem;
  color: #1e293b;
  cursor: pointer;
}

.releases-checkbox-row input {
  width: auto;
}

.release-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 16px;
  border: 0;
  border-radius: 8px;
  font: inherit;
  font-size: 0.88rem;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
}

.release-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.release-btn--primary {
  background: #2563eb;
  color: #ffffff;
  align-self: flex-start;
}

.release-btn--primary:hover:not(:disabled) {
  background: #1d4ed8;
}

.release-btn--outline {
  background: #ffffff;
  color: #1d4ed8;
  border: 1px solid #93c5fd;
}

.release-btn--outline:hover:not(:disabled) {
  background: #eff6ff;
}

.release-btn--danger {
  background: #dc2626;
  color: #ffffff;
}

.release-btn--danger:hover:not(:disabled) {
  background: #b91c1c;
}

.release-btn--neutral {
  background: #ffffff;
  color: #334155;
  border: 1px solid #cbd5e1;
}

.release-btn--sm {
  padding: 6px 11px;
  font-size: 0.8rem;
}

.releases-progress-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.releases-progress-track {
  width: 100%;
  height: 8px;
  background: #e2e8f0;
  border-radius: 99px;
  overflow: hidden;
}

.releases-progress-bar {
  height: 100%;
  background: #2563eb;
  transition: width 0.2s ease;
}

.releases-progress-text {
  font-size: 0.8rem;
  font-weight: 600;
  color: #1d4ed8;
}

.releases-status {
  font-size: 0.84rem;
  padding: 10px 12px;
  border-radius: 8px;
}

.releases-status.is-ok {
  background: #dcfce7;
  color: #166534;
}

.releases-status.is-err {
  background: #fee2e2;
  color: #991b1b;
}

.releases-api-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #f8fafc;
}

.releases-api-url {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.8rem;
  color: #0f172a;
  word-break: break-all;
}

.releases-preview-label {
  margin: 4px 0 0;
  font-size: 0.84rem;
  font-weight: 600;
  color: #334155;
}

.releases-json-preview {
  margin: 0;
  padding: 14px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.78rem;
  line-height: 1.45;
  overflow-x: auto;
  max-height: 290px;
}

.releases-latest-wrap {
  margin-top: 2px;
}

.releases-muted-note {
  font-size: 0.84rem;
  color: #64748b;
}

.releases-table-wrap {
  overflow-x: auto;
}

.releases-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.84rem;
}

.releases-table th,
.releases-table td {
  text-align: left;
  padding: 10px 8px;
  border-bottom: 1px solid #e2e8f0;
  vertical-align: top;
}

.releases-table th {
  color: #64748b;
  font-weight: 600;
  white-space: nowrap;
}

.releases-empty-cell {
  color: #64748b;
  text-align: center;
  padding: 20px 8px;
}

.releases-version-cell {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.releases-code-text {
  color: #475569;
  font-size: 0.8rem;
}

.releases-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 99px;
  font-size: 0.72rem;
  font-weight: 700;
}

.releases-badge--latest {
  background: #dbeafe;
  color: #1e40af;
}

.releases-badge--force {
  background: #fee2e2;
  color: #991b1b;
}

.releases-notes-cell {
  white-space: pre-line;
  max-width: 260px;
  overflow-wrap: anywhere;
}

.releases-row-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.releases-delete-confirm {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
}

.releases-confirm-label {
  font-size: 0.78rem;
  font-weight: 600;
  color: #991b1b;
}

@media (max-width: 780px) {
  .releases-grid,
  .releases-form-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
