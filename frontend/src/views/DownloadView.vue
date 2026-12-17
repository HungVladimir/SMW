<template>
  <main class="download-page">
    <section class="download-card" :aria-busy="loading">
      <div class="download-language">
        <LanguageSelector compact />
      </div>

      <div class="download-app-icon" aria-hidden="true">{{ t('downloadUi.appMark') }}</div>
      <h1 class="download-title">{{ t('brand.name') }}</h1>

      <div class="download-version-badge" :class="{ 'is-error': Boolean(loadError) }" role="status">
        <LoadingIndicator v-if="loading">{{ versionBadgeText }}</LoadingIndicator>
        <template v-else>{{ versionBadgeText }}</template>
      </div>

      <p v-if="hasValidRelease && metaText" class="download-meta">{{ metaText }}</p>

      <div v-if="hasValidRelease && release.forceUpdate" class="download-force-wrap">
        <span class="download-force-badge">{{ t('downloadUi.forceUpdateBadge') }}</span>
      </div>

      <div v-if="hasValidRelease && trimmedReleaseNotes" class="download-notes-box">
        <p class="download-notes-title">{{ t('downloadUi.releaseNotesTitle') }}</p>
        <p class="download-notes-content">{{ release.releaseNotes }}</p>
      </div>

      <a v-if="hasValidRelease" class="download-btn" :href="release.apkUrl" download>
        {{ t('downloadUi.downloadLatestButton', { version: release.versionName }) }}
      </a>
      <span v-else class="download-btn is-disabled" aria-disabled="true">
        <LoadingIndicator v-if="loading">{{ disabledButtonText }}</LoadingIndicator>
        <template v-else>{{ disabledButtonText }}</template>
      </span>

      <button
        v-if="loadError"
        type="button"
        class="download-retry-btn"
        :disabled="loading"
        @click="loadLatestRelease"
      >
        {{ t('downloadUi.retry') }}
      </button>

      <div class="download-hint">
        <p>{{ t('downloadUi.hintStep') }}</p>
        <p>{{ t('downloadUi.hintNote') }}</p>
      </div>
    </section>
  </main>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import LanguageSelector from '@/components/common/LanguageSelector.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { languageTag, t } from '@/i18n/index.js'
import { fetchLatestAppRelease, formatApkFileSize } from '@/services/data/releaseService.js'
import { logger } from '@/services/common/loggerService.js'

const loading = ref(true)
const loadError = ref(false)
const release = ref(null)

let active = true
let activeController = null

/** Xác định backend đã trả thông tin bản phát hành APK hợp lệ và có đường dẫn tải về hay chưa. */
function checkHasValidRelease() {
  return Boolean(release.value?.hasRelease && release.value?.apkUrl)
}
/** Cờ cho biết hiện có bản APK khả dụng để tải về trên trang công khai. */
const hasValidRelease = computed(checkHasValidRelease)

/** Lấy chuỗi ghi chú cập nhật đã cắt khoảng trắng hai đầu để ẩn hộp ghi chú khi trống. */
function readTrimmedReleaseNotes() {
  return String(release.value?.releaseNotes || '').trim()
}
/** Nội dung ghi chú cập nhật của bản phát hành mới nhất (rỗng nếu không có). */
const trimmedReleaseNotes = computed(readTrimmedReleaseNotes)

/** Chọn nhãn hiển thị cho huy hiệu phiên bản theo trạng thái tải, lỗi kết nối hoặc bản mới nhất. */
function resolveVersionBadgeText() {
  if (loading.value) return t('downloadUi.checking')
  if (loadError.value) return t('downloadUi.connectionError')
  if (!hasValidRelease.value) return t('downloadUi.noRelease')
  return t('downloadUi.latestBadge', { version: release.value.versionName })
}
/** Văn bản hiển thị trên huy hiệu phiên bản mới nhất dưới tên ứng dụng. */
const versionBadgeText = computed(resolveVersionBadgeText)

/** Chọn nhãn nút tải khi trang đang kiểm tra, lỗi mạng hoặc chưa có bản APK nào. */
function resolveDisabledButtonText() {
  if (loading.value) return t('downloadUi.loadingInfo')
  if (loadError.value) return t('downloadUi.unavailableButton')
  return t('downloadUi.noApkButton')
}
/** Văn bản trên nút tải ở trạng thái chưa sẵn sàng tải xuống. */
const disabledButtonText = computed(resolveDisabledButtonText)

/** Định dạng ngày phát hành ISO theo ngôn ngữ giao diện đang chọn để hiển thị cùng kích thước APK. */
function formatReleaseDate(isoValue) {
  const raw = String(isoValue || '').trim()
  if (!raw) return ''
  const parsed = Date.parse(raw)
  if (Number.isNaN(parsed)) return raw
  return new Intl.DateTimeFormat(languageTag.value, {
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(new Date(parsed))
}

/** Ghép dung lượng file APK và thời điểm cập nhật mới nhất thành một dòng meta gọn gàng. */
function buildMetaText() {
  if (!hasValidRelease.value) return ''
  const sizeText = formatApkFileSize(release.value.fileSize, { emptyText: '' })
  const dateText = formatReleaseDate(release.value.updatedAt)
  return [sizeText, dateText].filter(Boolean).join(' • ')
}
/** Dòng thông tin kích thước và ngày phát hành hiển thị bên dưới huy hiệu phiên bản. */
const metaText = computed(buildMetaText)

/** Nạp thông tin bản phát hành mới nhất từ /api/v1/check-update; hủy request cũ nếu có lượt mới. */
async function loadLatestRelease() {
  // Hủy request trước để tránh kết quả đến muộn ghi đè lượt tải mới hơn.
  if (activeController) {
    activeController.abort()
  }
  const controller = new AbortController()
  activeController = controller
  loading.value = true
  loadError.value = false
  try {
    const data = await fetchLatestAppRelease({ signal: controller.signal })
    // Không ghi vào state nếu trang đã bị hủy hoặc đã có lượt tải khác thay thế.
    if (!active || controller !== activeController) return
    release.value = data
  } catch (error) {
    if (!active || controller !== activeController || error?.name === 'AbortError') return
    logger.error('API', 'Tải thông tin phát hành APK công khai thất bại:', error)
    release.value = null
    loadError.value = true
  } finally {
    if (active && controller === activeController) {
      loading.value = false
    }
  }
}

/** Dọn request đang chạy và đánh dấu unmount khi người dùng rời trang /download. */
function cleanupDownloadView() {
  active = false
  activeController?.abort()
  activeController = null
}

onMounted(loadLatestRelease)
onUnmounted(cleanupDownloadView)
</script>

<style scoped>
.download-page {
  min-height: 100vh;
  background: #f1f5f9;
  color: #0f172a;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.download-card {
  position: relative;
  width: 100%;
  max-width: 440px;
  background: #ffffff;
  border-radius: 18px;
  padding: 36px 24px 28px;
  box-shadow: 0 10px 25px rgba(15, 23, 42, 0.08);
  text-align: center;
}

.download-language {
  position: absolute;
  top: 14px;
  inset-inline-end: 14px;
}

.download-app-icon {
  width: 68px;
  height: 68px;
  border-radius: 18px;
  background: #2563eb;
  color: #ffffff;
  font-size: 30px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 14px;
}

.download-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
}

.download-version-badge {
  display: inline-block;
  margin-top: 8px;
  padding: 4px 12px;
  border-radius: 99px;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 600;
}

.download-version-badge.is-error {
  background: #fee2e2;
  color: #991b1b;
}

.download-meta {
  margin-top: 10px;
  font-size: 13px;
  color: #64748b;
}

.download-force-wrap {
  margin-top: 8px;
}

.download-force-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 99px;
  background: #fee2e2;
  color: #991b1b;
  font-size: 12px;
  font-weight: 600;
}

.download-notes-box {
  margin-top: 20px;
  text-align: left;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px;
}

.download-notes-title {
  font-size: 13px;
  font-weight: 700;
  color: #334155;
  margin: 0 0 6px;
}

.download-notes-content {
  margin: 0;
  font-size: 13.5px;
  color: #475569;
  white-space: pre-line;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.download-btn {
  display: block;
  width: 100%;
  margin-top: 22px;
  padding: 14px 18px;
  border-radius: 12px;
  background: #2563eb;
  color: #ffffff;
  font-size: 16px;
  font-weight: 700;
  text-decoration: none;
  transition: background 0.2s;
}

.download-btn:hover {
  background: #1d4ed8;
}

.download-btn.is-disabled {
  background: #94a3b8;
  pointer-events: none;
}

.download-retry-btn {
  margin-top: 10px;
  padding: 8px 14px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #ffffff;
  color: #1e293b;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.download-retry-btn:hover:not(:disabled) {
  background: #f8fafc;
}

.download-hint {
  margin-top: 14px;
  font-size: 12px;
  color: #64748b;
  line-height: 1.5;
}

.download-hint p {
  margin: 0;
}
</style>
