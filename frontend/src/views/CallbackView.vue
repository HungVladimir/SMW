<template>
  <main class="callback-panel">
    <div class="callback-header">
      <h1>{{ t('callback.title') }}</h1>
      <LanguageSelector compact />
    </div>
    <p role="status">
      <LoadingIndicator v-if="working || statusKey === 'callback.checkingSession'">
        {{ t(statusKey) }}
      </LoadingIndicator>
      <template v-else>{{ t(statusKey) }}</template>
    </p>
    <dl v-if="profile">
      <dt>{{ t('callback.fullName') }}</dt>
      <dd>{{ profile.name }}</dd>
      <dt>{{ t('common.email') }}</dt>
      <dd>{{ profile.email }}</dd>
      <dt>{{ t('callback.employeeId') }}</dt>
      <dd>{{ profile.employee_id || t('callback.profileFieldUnavailable') }}</dd>
      <dt>{{ t('callback.department') }}</dt>
      <dd>{{ profile.department || t('callback.profileFieldUnavailable') }}</dd>
    </dl>
    <div v-if="approvalPending && errorMessage" class="approval-notice" role="status">
      <strong class="approval-notice-title">{{ t('callback.approvalPendingTitle') }}</strong>
      <p v-if="approvalSiteLabel" class="approval-site-label">
        {{ t('callback.approvalSite', { site: approvalSiteLabel }) }}
      </p>
      <p class="approval-notice-text">{{ errorMessage }}</p>
    </div>
    <div v-else-if="siteChangeInfo" class="site-change-notice" role="status">
      <strong class="site-change-title">{{ t('callback.siteChangeTitle') }}</strong>
      <p class="site-change-desc">
        {{
          t('callback.siteChangeDescription', {
            currentSite: currentSiteLabel,
            requestedSite: requestedSiteLabel,
          })
        }}
      </p>
      <div v-if="siteChangeInfo.pending_request" class="site-change-pending-box">
        <p class="site-change-pending-text">{{ pendingSiteChangeStatusText }}</p>
        <p v-if="siteChangeInfo.pending_request.reason" class="site-change-pending-reason">
          {{ t('callback.siteChangeReason', { reason: siteChangeInfo.pending_request.reason }) }}
        </p>
      </div>
      <p v-if="siteChangeRequested" class="site-change-confirm" role="status">
        {{ t('callback.siteChangeRequested') }}
      </p>
      <p v-if="siteChangeError" class="site-change-error" role="alert">
        {{ siteChangeError }}
      </p>
      <div v-if="!siteChangeInfo.pending_request" class="site-change-form">
        <label for="site-change-reason" class="site-change-label">
          {{ t('callback.siteChangeReasonLabel') }}
        </label>
        <textarea
          id="site-change-reason"
          v-model="siteChangeReason"
          rows="2"
          maxlength="500"
          class="site-change-input"
          :placeholder="t('callback.siteChangeReasonPlaceholder')"
          :disabled="working || submittingSiteChange"
        />
        <button
          type="button"
          class="btn-site-change-request"
          :disabled="working || submittingSiteChange || !requestedSiteKey"
          :aria-busy="submittingSiteChange"
          @click="submitSiteChangeRequest"
        >
          <LoadingIndicator v-if="submittingSiteChange">{{
            t('callback.sendingSiteChange')
          }}</LoadingIndicator>
          <template v-else>{{
            t('callback.requestSiteChange', { site: requestedSiteLabel })
          }}</template>
        </button>
      </div>
      <div class="site-change-actions">
        <button
          type="button"
          class="btn-enter-current-site"
          :disabled="working || submittingSiteChange || !currentSiteKey"
          @click="enterCurrentSite"
        >
          {{ currentSiteEnterButtonLabel }}
        </button>
      </div>
    </div>
    <div
      v-else-if="certificateTrust.certificateUntrusted.value && errorMessage"
      class="cert-notice"
      role="status"
    >
      <strong class="cert-notice-title">{{ t('site.certificateTitle') }}</strong>
      <p class="cert-notice-text">{{ errorMessage }}</p>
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
    <p v-else-if="errorMessage" role="alert">{{ errorMessage }}</p>
    <p v-if="incidentRequestId" class="callback-request-id">
      {{ t('callback.requestId', { id: incidentRequestId }) }}
    </p>
    <div
      v-if="
        (certificateTrust.certificateUntrusted.value && certificateTrust.certificateUrl.value) ||
        (!profile && !approvalPending && !siteChangeInfo && errorMessage)
      "
      class="callback-actions"
    >
      <button
        v-if="certificateTrust.certificateUntrusted.value && certificateTrust.certificateUrl.value"
        type="button"
        class="btn-cert-verify"
        :disabled="working"
        @click="certificateTrust.openCertificateTrustPopup"
      >
        {{ t('site.verifyCertificate') }}
      </button>
      <button
        v-else-if="!profile && !approvalPending && !siteChangeInfo && errorMessage"
        type="button"
        :disabled="working"
        @click="restartLogin"
      >
        {{ t('callback.restartLogin') }}
      </button>
    </div>
  </main>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import LanguageSelector from '@/components/common/LanguageSelector.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { authService } from '@/services/index.js'
import { useCertificateTrust } from '@/composables/useCertificateTrust.js'
import { t, translateError } from '@/i18n/index.js'
import { logger } from '@/services/common/loggerService.js'

const router = useRouter()
const route = useRoute()
const profile = ref(null)
const statusKey = ref('callback.checkingSession')
const loginIssue = ref(null)
const approvalPending = ref(false)
const approvalSiteLabel = ref('')
const siteChangeInfo = ref(null)
const siteChangeReason = ref('')
const siteChangeRequested = ref(false)
const siteChangeIssue = ref(null)
const submittingSiteChange = ref(false)
const working = ref(false)
const selectedSiteKey = ref('')
const selectedSiteInfo = ref(null)

let active = true
let completed = false
let csrfToken = ''

/** Dịch lỗi đăng nhập theo ngôn ngữ đang chọn, kể cả sau khi lỗi đã xuất hiện. */
const errorMessage = computed(function resolveLoginErrorMessage() {
  if (!loginIssue.value) return ''
  const { error, key } = loginIssue.value
  return error ? translateError(error, key) : t(key)
})

/** Chỉ hiện mã tra cứu của lỗi thực tế, không thêm mã vào thông báo chờ duyệt hoặc chuyển site. */
const incidentRequestId = computed(function resolveIncidentRequestId() {
  if (approvalPending.value || siteChangeInfo.value) return ''
  return route.query.request_id || loginIssue.value?.error?.requestId || ''
})

/** Dịch lỗi gửi yêu cầu chuyển site khi khung báo lỗi được hiển thị. */
const siteChangeError = computed(function resolveSiteChangeErrorMessage() {
  if (!siteChangeIssue.value) return ''
  return translateError(siteChangeIssue.value, 'callback.siteChangeFailed')
})

/** Đọc site đã chọn trước khi điều hướng IdP để giữ đúng tổng đài nếu backend chưa trả kèm. */
function readStoredSelectedSite() {
  try {
    return localStorage.getItem('smartcall_selected_site') || ''
  } catch {
    /* Bỏ qua nếu trình duyệt hạn chế đọc localStorage. */
    return ''
  }
}

/** Cho watcher TLS biết connectWazo có đang xử lý để không gửi yêu cầu nối phiên chồng chéo. */
function isConnectWorking() {
  return working.value
}

/** Tự động kết nối lại phiên Wazo sau khi người dùng xác nhận chứng chỉ tổng đài thành công. */
async function reconnectAfterCertificateTrust() {
  await connectWazo()
}

const certificateTrust = useCertificateTrust({
  auth: authService,
  isBusy: isConnectWorking,
  onTrusted: reconnectAfterCertificateTrust,
})

/** Trích mã site hiện hành của tài khoản từ thông báo SITE_CHANGE_REQUIRED. */
function resolveCurrentSiteKey() {
  return String(siteChangeInfo.value?.current_site?.key || '').trim()
}
const currentSiteKey = computed(resolveCurrentSiteKey)

/** Trích nhãn hiển thị của site hiện hành mà tài khoản đang trực thuộc. */
function resolveCurrentSiteLabel() {
  const site = siteChangeInfo.value?.current_site
  return String(site?.label || site?.key || '').trim() || t('callback.currentSite')
}
const currentSiteLabel = computed(resolveCurrentSiteLabel)

/** Trích mã site đích mà người dùng vừa chọn khi đăng nhập. */
function resolveRequestedSiteKey() {
  return String(siteChangeInfo.value?.requested_site?.key || selectedSiteKey.value || '').trim()
}
const requestedSiteKey = computed(resolveRequestedSiteKey)

/** Trích nhãn hiển thị của site đích mà người dùng vừa yêu cầu truy cập. */
function resolveRequestedSiteLabel() {
  const site = siteChangeInfo.value?.requested_site
  const label = site?.label || site?.key || selectedSiteInfo.value?.label
  return String(label || '').trim() || t('callback.requestedSite')
}
const requestedSiteLabel = computed(resolveRequestedSiteLabel)

/** Đổi trạng thái yêu cầu chuyển site đang mở thành thông điệp dễ hiểu cho người dùng. */
function formatPendingSiteChangeStatus() {
  const pending = siteChangeInfo.value?.pending_request
  if (!pending) return ''
  const targetLabel =
    pending.to_site === requestedSiteKey.value
      ? requestedSiteLabel.value
      : String(pending.to_site || '').toUpperCase()
  if (pending.status === 'migration_partial') {
    return t('callback.siteChangeProvisioningPending', { site: targetLabel })
  }
  return t('callback.siteChangeApprovalPending', { site: targetLabel })
}
const pendingSiteChangeStatusText = computed(formatPendingSiteChangeStatus)

/** Chọn nhãn nút vào lại site cũ phù hợp trước và sau khi người dùng gửi yêu cầu chuyển site. */
function formatCurrentSiteEnterLabel() {
  const key = siteChangeInfo.value?.pending_request
    ? 'callback.useCurrentSite'
    : 'callback.returnToCurrentSite'
  return t(key, { site: currentSiteLabel.value })
}
const currentSiteEnterButtonLabel = computed(formatCurrentSiteEnterLabel)

/** Cập nhật thông điệp hướng dẫn khi kết nối TLS tới tổng đài chưa được trình duyệt tin cậy. */
function applyUntrustedCertificateMessages(messageKey = 'callback.certificateRequired') {
  statusKey.value = messageKey
  loginIssue.value = { key: 'site.certificateInstructions' }
  void authService.reportClientIncident?.('CERTIFICATE_UNTRUSTED')
}

/** Kiểm tra kết nối TLS tới tổng đài trước khi gọi phiên Wazo để tránh lỗi giả lệch danh tính. */
async function checkCertificateBeforeConnect() {
  const trusted = await certificateTrust.checkCertificateTrust()
  if (!active) return false
  if (trusted) return true
  applyUntrustedCertificateMessages()
  return false
}

/** Lấy phiên Wazo qua backend rồi công bố đăng nhập khi SDK đã chấp nhận đúng user. */
async function connectWazo(siteKeyOverride = '') {
  if (working.value || !active) return
  working.value = true
  approvalPending.value = false
  approvalSiteLabel.value = ''
  siteChangeInfo.value = null
  siteChangeIssue.value = null
  loginIssue.value = null
  statusKey.value = 'callback.connectingWazo'
  const targetSiteKey = String(siteKeyOverride || selectedSiteKey.value || '').trim()
  try {
    if (targetSiteKey) {
      await authService.completeSingleIdLogin(csrfToken, targetSiteKey)
    } else {
      await authService.completeSingleIdLogin(csrfToken)
    }
    if (!active) return
    completed = true
    certificateTrust.stopCertificateWatcher()
    localStorage.setItem('smartcall_logged_in', 'true')
    window.dispatchEvent(new CustomEvent('app-login-success'))
    await router.replace('/calls')
  } catch (error) {
    if (!active) return
    if (error?.code === 'WAZO_APPROVAL_REQUIRED') {
      logger.warn('AUTH', 'Tài khoản Single ID đang chờ phê duyệt vào site:', error)
      approvalPending.value = true
      approvalSiteLabel.value = String(
        error?.details?.site?.label ||
          error?.details?.site_label ||
          selectedSiteInfo.value?.label ||
          targetSiteKey ||
          '',
      ).trim()
      statusKey.value = 'callback.approvalPendingStatus'
      loginIssue.value = { error, key: 'callback.approvalPendingMessage' }
      return
    }
    if (error?.code === 'SITE_CHANGE_REQUIRED') {
      logger.warn(
        'AUTH',
        'Tài khoản thuộc site khác, cần xác nhận hoặc gửi yêu cầu chuyển site:',
        error,
      )
      siteChangeInfo.value = {
        current_site: error?.details?.current_site || {},
        requested_site: error?.details?.requested_site || {},
        pending_request: error?.details?.pending_request || null,
      }
      siteChangeReason.value = ''
      siteChangeRequested.value = false
      siteChangeIssue.value = null
      statusKey.value = 'callback.accountAtAnotherSite'
      loginIssue.value = null
      return
    }
    if (error?.code === 'WAZO_CERTIFICATE_UNTRUSTED') {
      logger.warn('AUTH', 'Trình duyệt chưa tin cậy chứng chỉ TLS máy chủ tổng đài:', error)
      certificateTrust.markCertificateUntrusted()
      applyUntrustedCertificateMessages('callback.certificateUntrusted')
      return
    }
    logger.error('AUTH', 'Kết nối phiên Wazo sau đăng nhập Single ID thất bại:', error)
    statusKey.value = 'callback.wazoConnectionIncomplete'
    loginIssue.value = { error, key: 'callback.wazoConnectionFailed' }
  } finally {
    working.value = false
  }
}

/** Kết nối ngay vào site hiện tại của tài khoản mà không cần điều hướng đăng nhập lại IdP. */
async function enterCurrentSite() {
  const currentSite = siteChangeInfo.value?.current_site
  const key = String(currentSite?.key || '').trim()
  if (!key || working.value || submittingSiteChange.value) return
  if (currentSite?.wazo_url) {
    authService.host = currentSite.wazo_url
  }
  selectedSiteKey.value = key
  selectedSiteInfo.value = currentSite
  siteChangeInfo.value = null
  siteChangeRequested.value = false
  siteChangeIssue.value = null
  if (await checkCertificateBeforeConnect()) {
    await connectWazo(key)
  }
}

/** Gửi yêu cầu chuyển site kèm lý do lên hàng chờ quản trị; vẫn giữ nút vào dùng site cũ. */
async function submitSiteChangeRequest() {
  const targetKey = requestedSiteKey.value
  if (!targetKey || working.value || submittingSiteChange.value) return
  submittingSiteChange.value = true
  siteChangeIssue.value = null
  siteChangeRequested.value = false
  try {
    const result = await authService.requestSiteChange(
      targetKey,
      siteChangeReason.value.trim(),
      csrfToken,
    )
    if (!active) return
    if (siteChangeInfo.value) {
      siteChangeInfo.value = {
        ...siteChangeInfo.value,
        pending_request: result?.request || {
          from_site: currentSiteKey.value,
          to_site: targetKey,
          reason: siteChangeReason.value.trim(),
          status: 'pending',
        },
      }
    }
    siteChangeRequested.value = true
  } catch (error) {
    if (active) {
      logger.error('AUTH', 'Gửi yêu cầu chuyển site thất bại:', error)
      siteChangeIssue.value = error
    }
  } finally {
    if (active) submittingSiteChange.value = false
  }
}

/** Bắt đầu giao dịch OIDC mới theo site hiện chọn; không tái sử dụng code/state của lần trước. */
function restartLogin() {
  if (selectedSiteKey.value) {
    authService.beginSingleIdLogin(selectedSiteKey.value)
    return
  }
  authService.beginSingleIdLogin()
}

/** Khởi động kiểm tra hồ sơ Single ID, đối chiếu TLS và kết nối phiên Wazo ngay khi mở callback. */
async function initializeCallbackView() {
  if (route.query.error) {
    logger.warn('AUTH', `Callback Single ID nhận mã lỗi từ IdP: ${String(route.query.error)}`)
    statusKey.value = 'callback.loginIncomplete'
    loginIssue.value =
      route.query.error === 'idp_denied'
        ? { key: 'callback.idpLoginCanceled' }
        : { error: { code: route.query.error }, key: 'callback.idpLoginFailed' }
    return
  }
  try {
    const data = await authService.getSingleIdProfile()
    if (!active) return
    profile.value = data.profile
    csrfToken = data.csrf_token
    selectedSiteKey.value = String(
      data?.selected_site || data?.site?.key || readStoredSelectedSite() || '',
    ).trim()
    selectedSiteInfo.value = data?.site || null
    if (await certificateTrust.checkCertificateTrust()) {
      if (active) await connectWazo()
    } else if (active) {
      applyUntrustedCertificateMessages()
    }
  } catch (error) {
    if (active) {
      logger.error('AUTH', 'Không đọc được hồ sơ Single ID tại /callback:', error)
      statusKey.value = 'callback.profileUnavailable'
      loginIssue.value = { error, key: 'callback.profileRequestFailed' }
    }
  }
}

// Callback là route công khai nhưng profile chỉ được API cookie backend xác minh trả về.
onMounted(initializeCallbackView)

/** Dọn theo dõi unmount; chỉ hủy phiên dở dang khi đang xử lý và không ở trạng thái chờ duyệt, chuyển site hoặc chứng chỉ. */
function cleanupCallbackView() {
  active = false
  certificateTrust.dispose()
  if (
    working.value &&
    !completed &&
    !approvalPending.value &&
    !siteChangeInfo.value &&
    !certificateTrust.certificateUntrusted.value
  ) {
    authService.cancelSingleIdLogin()
  }
}

// Không điều hướng hoặc ghi UI sau khi người dùng đã rời callback.
onUnmounted(cleanupCallbackView)
</script>

<style scoped>
.callback-panel {
  width: min(640px, 100% - 40px);
  margin: 48px auto;
  padding: 28px;
  border: 1px solid #cbd5e1;
  border-radius: 16px;
  background: white;
  color: #0f172a;
}
.callback-header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}
.callback-header h1 {
  margin: 0;
  overflow-wrap: anywhere;
}
p {
  margin: 14px 0;
  line-height: 1.6;
}
dl {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: 14px;
  margin: 24px 0;
}
dt {
  font-weight: 600;
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
[role='alert'] {
  color: #b91c1c;
}
.callback-request-id {
  color: #475569;
  font-size: 0.85rem;
  overflow-wrap: anywhere;
}
.approval-notice {
  margin: 18px 0;
  padding: 16px 18px;
  border: 1px solid #f59e0b;
  border-radius: 12px;
  background: #fffbeb;
  color: #92400e;
}
.approval-notice-title {
  display: block;
  margin-bottom: 6px;
  font-size: 0.98rem;
  color: #78350f;
}
.approval-site-label {
  margin: 0 0 6px;
  font-size: 0.9rem;
  color: #78350f;
}
.approval-notice-text {
  margin: 0;
  line-height: 1.55;
}
.site-change-notice {
  margin: 18px 0;
  padding: 18px;
  border: 1px solid #2563eb;
  border-radius: 12px;
  background: #eff6ff;
  color: #1e3a8a;
}
.site-change-title {
  display: block;
  margin-bottom: 6px;
  font-size: 1rem;
  color: #1d4ed8;
}
.site-change-desc {
  margin: 0 0 12px;
  line-height: 1.55;
}
.site-change-pending-box {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #93c5fd;
  background: #ffffff;
  color: #1e40af;
}
.site-change-pending-text {
  margin: 0;
  font-weight: 600;
}
.site-change-pending-reason {
  margin: 4px 0 0;
  font-size: 0.88rem;
  color: #334155;
}
.site-change-confirm {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #ecfdf5;
  border: 1px solid #10b981;
  color: #065f46;
  font-size: 0.9rem;
}
.site-change-error {
  margin: 0 0 12px;
  color: #b91c1c;
  font-size: 0.9rem;
}
.site-change-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
}
.site-change-label {
  font-size: 0.86rem;
  font-weight: 600;
  color: #1e3a8a;
}
.site-change-input {
  width: 100%;
  padding: 9px 11px;
  border: 1px solid #93c5fd;
  border-radius: 8px;
  background: #ffffff;
  color: #0f172a;
  font: inherit;
  font-size: 0.9rem;
  resize: vertical;
  box-sizing: border-box;
}
.site-change-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.btn-enter-current-site {
  background: #1d4ed8;
  border-color: #1e40af;
  color: #ffffff;
  font-weight: 600;
}
.btn-site-change-request {
  align-self: flex-start;
  background: #ffffff;
  border-color: #2563eb;
  color: #1d4ed8;
  font-weight: 600;
}
.cert-notice {
  margin: 18px 0;
  padding: 16px 18px;
  border: 1px solid #0284c7;
  border-radius: 12px;
  background: #f0f9ff;
  color: #0c4a6e;
}
.cert-notice-title {
  display: block;
  margin-bottom: 6px;
  font-size: 0.98rem;
  color: #075985;
}
.cert-notice-text {
  margin: 0;
  line-height: 1.55;
}
.cert-fallback-text {
  margin: 10px 0 0;
  font-size: 0.92rem;
  line-height: 1.5;
}
.cert-fallback-link {
  color: #0369a1;
  font-weight: 600;
}
.btn-cert-verify {
  background: #0284c7;
  border-color: #0369a1;
  color: #ffffff;
  font-weight: 600;
}
.callback-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
button {
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #94a3b8;
  cursor: pointer;
  background: #eff6ff;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
</style>
