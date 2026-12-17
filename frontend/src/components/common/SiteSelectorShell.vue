<template>
  <div class="site-selector-card" role="region" :aria-label="t('site.title')">
    <div class="site-selector-header">
      <img src="/app-icon.webp" :alt="t('brand.name')" class="site-selector-logo" />
      <LanguageSelector class="site-selector-language" compact />
    </div>
    <h1 class="site-selector-title">{{ t('site.title') }}</h1>
    <p class="site-selector-desc">
      {{ t('site.description') }}
    </p>

    <div v-if="loadingSites" class="site-selector-status" role="status">
      <LoadingIndicator>{{ t('site.loading') }}</LoadingIndicator>
    </div>

    <template v-else-if="visibleSites.length">
      <div class="site-option-list" role="radiogroup" :aria-label="t('site.list')">
        <label
          v-for="site in visibleSites"
          :key="site.key"
          class="site-option-card"
          :class="{ selected: selectedSiteKey === site.key, disabled: checkingTls }"
        >
          <input
            v-model="selectedSiteKey"
            type="radio"
            name="smartcall-site"
            class="site-option-radio"
            :value="site.key"
            :disabled="checkingTls"
          />
          <span class="site-option-body">
            <span class="site-option-label">{{ site.label }}</span>
            <span class="site-option-meta">
              {{ t('site.extensionDigits', { count: site.extension_digits }) }}
            </span>
          </span>
        </label>
      </div>

      <div v-if="certificateTrust.certificateUntrusted.value" class="cert-notice" role="status">
        <strong class="cert-notice-title">{{ t('site.certificateTitle') }}</strong>
        <p class="cert-notice-text">
          {{ t('site.certificateInstructions') }}
        </p>
        <p
          v-if="certificateTrust.popupBlocked.value && certificateTrust.certificateUrl.value"
          class="cert-fallback-text"
        >
          {{ t('site.certificatePopupBlocked') }}
          <a
            :href="certificateTrust.certificateUrl.value"
            target="_blank"
            rel="noopener noreferrer"
            class="cert-fallback-link"
            @click="certificateTrust.startCertificateWatcher"
            >{{ t('site.openCertificatePage') }}</a
          >
          {{ t('site.certificateResume') }}
        </p>
      </div>

      <p v-if="errorMessage" class="site-selector-error" role="alert">{{ errorMessage }}</p>

      <div class="site-selector-actions">
        <button
          v-if="
            certificateTrust.certificateUntrusted.value && certificateTrust.certificateUrl.value
          "
          type="button"
          class="btn-cert-verify"
          :disabled="checkingTls"
          @click="certificateTrust.openCertificateTrustPopup"
        >
          {{ t('site.verifyCertificate') }}
        </button>
        <button
          v-else
          type="button"
          class="btn-site-continue"
          :disabled="checkingTls || !selectedSiteKey"
          :aria-busy="checkingTls"
          @click="handleContinue"
        >
          <LoadingIndicator v-if="checkingTls">{{ t('site.checkingConnection') }}</LoadingIndicator>
          <template v-else>{{ t('site.continue') }}</template>
        </button>
      </div>
    </template>

    <div v-else class="site-selector-fallback">
      <p class="site-selector-error" role="alert">
        {{ t('site.catalogUnavailable') }}
      </p>
      <div class="site-selector-actions">
        <button type="button" class="btn-site-secondary" @click="loadSiteCatalog">
          {{ t('common.retry') }}
        </button>
        <button type="button" class="btn-site-continue" @click="startDefaultSingleIdLogin">
          {{ t('callback.title') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import LanguageSelector from '@/components/common/LanguageSelector.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { authService } from '@/services/index.js'
import { useCertificateTrust } from '@/composables/useCertificateTrust.js'
import { t, translateError } from '@/i18n/index.js'
import { logger } from '@/services/common/loggerService.js'

const props = defineProps({
  sites: { type: Array, default: null },
  defaultSite: { type: String, default: '' },
})

const loadedSites = ref([])
const loadedDefaultSite = ref('')
const loadingSites = ref(false)
const selectedSiteKey = ref('')
const checkingTls = ref(false)
const connectionIssue = ref(null)

let mounted = true
let activeTlsSiteKey = ''

/** Dịch lỗi kiểm tra kết nối theo ngôn ngữ đang chọn trên màn hình. */
const errorMessage = computed(function resolveErrorMessage() {
  if (!connectionIssue.value) return ''
  return translateError(connectionIssue.value, 'site.connectionFailed')
})

/** Đọc khóa site đã được chọn gần nhất từ localStorage để gợi ý mặc định thuận tiện. */
function readStoredSelectedSite() {
  try {
    return localStorage.getItem('smartcall_selected_site') || ''
  } catch {
    /* Bỏ qua nếu trình duyệt hạn chế đọc localStorage. */
    return ''
  }
}

/** Trả danh sách site hiển thị từ prop cha hoặc dữ liệu tự nạp khi component chạy độc lập. */
function resolveVisibleSites() {
  return Array.isArray(props.sites) ? props.sites : loadedSites.value
}
const visibleSites = computed(resolveVisibleSites)

/** Kiểm tra một phần tử site có khớp khóa đang cần tìm hay không. */
function createSiteKeyMatcher(targetKey) {
  /** So sánh khóa site sau khi chuẩn hóa chuỗi. */
  return function matchesSiteKey(site) {
    return Boolean(site?.key && site.key === targetKey)
  }
}

/** Chọn site mặc định theo thứ tự: site đã lưu, site mặc định backend, hoặc phần tử đầu tiên. */
function pickInitialSiteKey(items, preferredDefault) {
  if (!items.length) return ''
  const storedKey = readStoredSelectedSite()
  if (storedKey && items.some(createSiteKeyMatcher(storedKey))) return storedKey
  if (preferredDefault && items.some(createSiteKeyMatcher(preferredDefault))) {
    return preferredDefault
  }
  return items[0].key
}

/** Tìm thông tin đầy đủ của site đang được chọn trong danh sách hiện có. */
function findSelectedSite(targetKey = selectedSiteKey.value) {
  return visibleSites.value.find(createSiteKeyMatcher(targetKey)) || null
}

/** Cho biết luồng kiểm tra TLS ban đầu có đang bận hay không để tránh watcher chạy chồng. */
function isTlsCheckBusy() {
  return checkingTls.value
}

/** Điều hướng ngay sang Single ID cho site đã được xác nhận tin cậy chứng chỉ TLS. */
function proceedAfterCertificateTrusted() {
  if (!mounted) return
  const targetKey = activeTlsSiteKey || selectedSiteKey.value
  const targetSite = findSelectedSite(targetKey)
  if (!targetSite) return
  authService.beginSingleIdLogin(targetSite.key)
}

const certificateTrust = useCertificateTrust({
  auth: authService,
  isBusy: isTlsCheckBusy,
  onTrusted: proceedAfterCertificateTrusted,
})

/** Đồng bộ danh sách site và lựa chọn mặc định khi prop hoặc dữ liệu tải về thay đổi. */
function applySiteCatalog(items, preferredDefault) {
  const list = Array.isArray(items) ? items : []
  const currentValid =
    selectedSiteKey.value && list.some(createSiteKeyMatcher(selectedSiteKey.value))
  if (!currentValid) {
    selectedSiteKey.value = pickInitialSiteKey(list, preferredDefault)
  }
}

/** Nạp danh sách site khi component không nhận sẵn từ App.vue. */
async function loadSiteCatalog() {
  if (Array.isArray(props.sites)) {
    applySiteCatalog(props.sites, props.defaultSite)
    return
  }
  loadingSites.value = true
  connectionIssue.value = null
  try {
    const catalog =
      typeof authService.loadAvailableSites === 'function'
        ? await authService.loadAvailableSites()
        : { items: [], default_site: '' }
    if (!mounted) return
    loadedSites.value = Array.isArray(catalog?.items) ? catalog.items : []
    loadedDefaultSite.value = String(catalog?.default_site || '')
    applySiteCatalog(loadedSites.value, loadedDefaultSite.value)
  } catch (error) {
    if (mounted) {
      logger.error('AUTH', 'Tải danh sách site khả dụng thất bại:', error)
      connectionIssue.value = error
    }
  } finally {
    if (mounted) loadingSites.value = false
  }
}

/** Đồng bộ lại lựa chọn khi App.vue cập nhật prop danh sách site hoặc site mặc định. */
function handlePropsSitesChange([nextSites, nextDefault]) {
  if (Array.isArray(nextSites)) {
    applySiteCatalog(nextSites, nextDefault)
  }
}
watch([() => props.sites, () => props.defaultSite], handlePropsSitesChange, { immediate: true })

/** Xóa trạng thái nhắc chứng chỉ cũ khi người dùng chuyển sang chọn một site khác. */
function handleSelectedSiteChange() {
  activeTlsSiteKey = ''
  connectionIssue.value = null
  certificateTrust.resetCertificateState()
}
watch(selectedSiteKey, handleSelectedSiteChange)

/** Chạy kiểm tra TLS tới tổng đài của site đã chọn rồi điều hướng sang Single ID khi sẵn sàng. */
async function handleContinue() {
  const targetSite = findSelectedSite()
  if (!targetSite || checkingTls.value || !mounted) return
  checkingTls.value = true
  connectionIssue.value = null
  activeTlsSiteKey = targetSite.key
  if (targetSite.wazo_url) {
    authService.host = targetSite.wazo_url
  }
  try {
    const trusted = await certificateTrust.checkCertificateTrust()
    if (!mounted) return
    if (trusted) {
      authService.beginSingleIdLogin(targetSite.key)
    }
  } catch (error) {
    if (mounted) {
      logger.error('AUTH', `Kiểm tra TLS/chuyển hướng site [${targetSite.key}] thất bại:`, error)
      connectionIssue.value = error
    }
  } finally {
    if (mounted) checkingTls.value = false
  }
}

/** Chuyển hướng dự phòng sang Single ID mặc định khi không nạp được danh mục site. */
function startDefaultSingleIdLogin() {
  authService.beginSingleIdLogin()
}

/** Khởi tạo dữ liệu site ngay khi shell được mount vào màn hình chờ đăng nhập. */
function initializeSiteSelector() {
  mounted = true
  void loadSiteCatalog()
}

/** Đánh dấu shell đã unmount và giải phóng mọi watcher TLS còn hoạt động. */
function cleanupSiteSelector() {
  mounted = false
  certificateTrust.dispose()
}

onMounted(initializeSiteSelector)
onUnmounted(cleanupSiteSelector)
</script>

<style scoped>
.site-selector-card {
  width: 100%;
  max-width: 440px;
  padding: 28px 24px;
  border-radius: 16px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  text-align: center;
  box-shadow: 0 12px 28px -8px rgba(15, 23, 42, 0.08);
  color: #0f172a;
}

.site-selector-header {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  margin-bottom: 12px;
}

.site-selector-language {
  grid-column: 3;
  justify-self: end;
}

.site-selector-logo {
  grid-column: 2;
  width: 48px;
  height: 48px;
  border-radius: 12px;
  object-fit: contain;
}

.site-selector-title {
  font-size: 1.12rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 6px;
}

.site-selector-desc {
  font-size: 0.88rem;
  color: #64748b;
  line-height: 1.45;
  margin-bottom: 18px;
}

.site-selector-status {
  padding: 16px 12px;
  color: #475569;
  font-size: 0.9rem;
}

.site-option-list {
  display: grid;
  gap: 10px;
  margin-bottom: 18px;
  text-align: left;
}

.site-option-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid #cbd5e1;
  border-radius: 12px;
  background: #f8fafc;
  cursor: pointer;
  transition: all 0.15s ease;
}

.site-option-card:hover:not(.disabled) {
  border-color: #60a5fa;
  background: #eff6ff;
}

.site-option-card.selected {
  border-color: #2563eb;
  background: #eff6ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.15);
}

.site-option-card.disabled {
  opacity: 0.65;
  cursor: wait;
}

.site-option-radio {
  width: 17px;
  height: 17px;
  accent-color: #2563eb;
  cursor: pointer;
}

.site-option-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.site-option-label {
  font-size: 0.96rem;
  font-weight: 700;
  color: #0f172a;
}

.site-option-meta {
  font-size: 0.8rem;
  color: #475569;
}

.cert-notice {
  margin: 0 0 16px;
  padding: 14px 16px;
  border: 1px solid #0284c7;
  border-radius: 12px;
  background: #f0f9ff;
  color: #0c4a6e;
  text-align: left;
}

.cert-notice-title {
  display: block;
  margin-bottom: 6px;
  font-size: 0.92rem;
  color: #075985;
}

.cert-notice-text {
  margin: 0;
  font-size: 0.85rem;
  line-height: 1.5;
}

.cert-fallback-text {
  margin: 10px 0 0;
  font-size: 0.84rem;
  line-height: 1.45;
}

.cert-fallback-link {
  color: #0369a1;
  font-weight: 600;
}

.site-selector-error {
  margin: 0 0 14px;
  color: #b91c1c;
  font-size: 0.86rem;
  line-height: 1.45;
}

.site-selector-actions {
  display: flex;
  gap: 10px;
  justify-content: center;
}

.btn-site-continue,
.btn-cert-verify,
.btn-site-secondary {
  flex: 1;
  padding: 11px 16px;
  border-radius: 10px;
  font-size: 0.92rem;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.15s ease;
}

.btn-site-continue {
  border: none;
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%);
  color: #ffffff;
}

.btn-site-continue:hover:not(:disabled) {
  background: linear-gradient(135deg, #1e40af 0%, #1d4ed8 100%);
}

.btn-cert-verify {
  border: 1px solid #0369a1;
  background: #0284c7;
  color: #ffffff;
}

.btn-site-secondary {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
}

button:disabled {
  opacity: 0.6;
  cursor: wait;
}
</style>
