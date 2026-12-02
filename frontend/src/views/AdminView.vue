<template>
  <div class="admin-view">
    <!-- Trạng thái kiểm tra cookie quản trị lúc mới mở /admin -->
    <div v-if="checkingSession" class="admin-login-shell">
      <div class="admin-loading-card" role="status">
        <span class="admin-spinner" aria-hidden="true"></span>
        <span>Đang kiểm tra phiên quản trị…</span>
      </div>
    </div>

    <!-- Màn hình đăng nhập dành riêng cho tài khoản quản trị -->
    <div v-else-if="!adminUser" class="admin-login-shell">
      <header class="admin-topbar">
        <div class="admin-brand">
          <img src="/app-icon.webp" alt="SmartCall" class="admin-brand-logo" />
          <span class="admin-brand-title">SmartCall</span>
          <span class="admin-badge">Quản trị</span>
        </div>
      </header>

      <main class="admin-login-wrapper">
        <div class="admin-login-card">
          <div class="admin-card-header">
            <h1>Đăng nhập Quản trị SmartCall</h1>
            <p>Phê duyệt yêu cầu đăng nhập Single ID và tra cứu danh bạ nội bộ.</p>
          </div>

          <form class="admin-login-form" @submit.prevent="handleLogin">
            <div class="admin-form-group">
              <label for="admin-username">Tài khoản quản trị</label>
              <div class="admin-input-box">
                <UiIcon name="user" class="admin-input-icon" />
                <input
                  id="admin-username"
                  v-model="username"
                  type="text"
                  placeholder="Nhập tài khoản quản trị"
                  autocomplete="username"
                  required
                  :disabled="loggingIn"
                />
              </div>
            </div>

            <div class="admin-form-group">
              <label for="admin-password">Mật khẩu</label>
              <div class="admin-input-box">
                <UiIcon name="lock" class="admin-input-icon" />
                <input
                  id="admin-password"
                  v-model="password"
                  :type="showPassword ? 'text' : 'password'"
                  placeholder="Nhập mật khẩu quản trị"
                  autocomplete="current-password"
                  required
                  :disabled="loggingIn"
                />
                <button
                  type="button"
                  class="admin-toggle-eye"
                  :title="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'"
                  :aria-label="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'"
                  @click="togglePasswordVisibility"
                >
                  <UiIcon :name="showPassword ? 'eye' : 'eye-off'" />
                </button>
              </div>
            </div>

            <div v-if="loginError" class="admin-alert is-error" role="alert">
              <UiIcon name="warning-outline" class="admin-alert-icon" />
              <span>{{ loginError }}</span>
            </div>

            <button
              type="submit"
              class="admin-btn-primary admin-login-submit"
              :disabled="loggingIn || !username.trim() || !password"
            >
              {{ loggingIn ? 'Đang xác thực…' : 'ĐĂNG NHẬP QUẢN TRỊ' }}
            </button>
          </form>
        </div>
      </main>
    </div>

    <!-- Giao diện Bảng điều khiển Quản trị sau khi xác thực thành công -->
    <div v-else class="admin-console-shell">
      <header class="admin-topbar">
        <div class="admin-brand">
          <img src="/app-icon.webp" alt="SmartCall" class="admin-brand-logo" />
          <span class="admin-brand-title">SmartCall</span>
          <span class="admin-badge">Quản trị</span>
        </div>

        <div class="admin-header-actions">
          <span class="admin-user-pill">
            <UiIcon name="user" class="admin-pill-icon" />
            <span>{{ adminUser.username }}</span>
          </span>
          <button
            type="button"
            class="admin-btn-secondary"
            :disabled="refreshingAll || loggingOut"
            @click="handleRefresh"
          >
            <UiIcon name="refresh-arrow" class="admin-btn-icon" />
            <span>Làm mới</span>
          </button>
          <button
            type="button"
            class="admin-btn-danger-outline"
            :disabled="loggingOut"
            @click="handleLogout"
          >
            <UiIcon name="logout" class="admin-btn-icon" />
            <span>{{ loggingOut ? 'Đang thoát…' : 'Đăng xuất' }}</span>
          </button>
        </div>
      </header>

      <main class="admin-main">
        <div v-if="consoleError" class="admin-alert is-error" role="alert">
          <UiIcon name="warning-outline" class="admin-alert-icon" />
          <span>{{ consoleError }}</span>
        </div>

        <!-- 2 tab chính của cổng Quản trị -->
        <div class="admin-main-tabs" role="tablist" aria-label="Chức năng quản trị">
          <button
            id="admin-tab-search"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'search' }"
            :aria-selected="activeMainTab === 'search'"
            @click="selectMainTab('search')"
          >
            <UiIcon name="search-outline" class="admin-tab-icon" />
            <span>Tìm kiếm</span>
          </button>
          <button
            id="admin-tab-approvals"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'approvals' }"
            :aria-selected="activeMainTab === 'approvals'"
            @click="selectMainTab('approvals')"
          >
            <UiIcon name="people" class="admin-tab-icon" />
            <span>Phê duyệt</span>
            <span class="admin-tab-count" :class="{ 'has-pending': pendingApprovals.length > 0 }">
              {{ pendingApprovals.length }}
            </span>
          </button>
        </div>

        <!-- Tab 1: Tra cứu danh bạ chỉ đọc (không có bàn phím gọi/yêu thích/gọi nhóm/gần đây) -->
        <section
          v-show="activeMainTab === 'search'"
          class="admin-section admin-directory-section"
          aria-labelledby="admin-tab-search"
        >
          <div class="admin-section-header">
            <h2>Tra cứu danh bạ nhân viên</h2>
            <p>Chỉ xem thông tin máy lẻ, bộ phận, email và mã nhân viên trên toàn hệ thống.</p>
          </div>
          <div class="admin-directory-wrap">
            <DirectoryPanel
              ref="directoryPanelRef"
              :active="activeMainTab === 'search'"
              :admin-mode="true"
              :load-contacts="loadAdminContacts"
              :load-departments="loadAdminDepartments"
              :refresh-presence="noopRefreshPresence"
            />
          </div>
        </section>

        <!-- Tab 2: Quản lý yêu cầu phê duyệt tài khoản Single ID -->
        <section
          v-show="activeMainTab === 'approvals'"
          class="admin-section admin-approvals-section"
          aria-labelledby="admin-tab-approvals"
        >
          <div class="admin-section-header">
            <h2>Phê duyệt tài khoản Single ID</h2>
            <p>
              Người dùng mới đăng nhập Single ID nhưng chưa có trên Wazo sẽ xuất hiện ở mục Chờ phê
              duyệt.
            </p>
          </div>

          <div class="admin-sub-tabs" role="tablist" aria-label="Trạng thái phê duyệt">
            <button
              type="button"
              role="tab"
              class="admin-sub-tab"
              :class="{ active: approvalSubTab === 'pending' }"
              :aria-selected="approvalSubTab === 'pending'"
              @click="selectApprovalSubTab('pending')"
            >
              <span>Chờ phê duyệt</span>
              <span class="admin-sub-badge">{{ pendingApprovals.length }}</span>
            </button>
            <button
              type="button"
              role="tab"
              class="admin-sub-tab"
              :class="{ active: approvalSubTab === 'approved' }"
              :aria-selected="approvalSubTab === 'approved'"
              @click="selectApprovalSubTab('approved')"
            >
              <span>Đã phê duyệt</span>
              <span class="admin-sub-badge is-approved">{{ approvedApprovals.length }}</span>
            </button>
          </div>

          <div v-if="approvalError" class="admin-alert is-error" role="alert">
            <UiIcon name="warning-outline" class="admin-alert-icon" />
            <span>{{ approvalError }}</span>
          </div>

          <div v-if="approvalNotice" class="admin-alert is-success" role="status">
            <UiIcon name="info-outline" class="admin-alert-icon" />
            <span>{{ approvalNotice }}</span>
          </div>

          <div v-if="loadingApprovals && !approvals.length" class="admin-empty-box" role="status">
            Đang tải danh sách phê duyệt…
          </div>

          <div v-else-if="!visibleApprovals.length" class="admin-empty-box">
            {{
              approvalSubTab === 'pending'
                ? 'Không có yêu cầu nào đang chờ phê duyệt.'
                : 'Chưa có tài khoản nào được phê duyệt.'
            }}
          </div>

          <div v-else class="approval-list">
            <article v-for="item in visibleApprovals" :key="item.email" class="approval-card">
              <div class="approval-card-head">
                <div class="approval-identity">
                  <h3>{{ item.name || item.email }}</h3>
                  <span
                    class="approval-status-badge"
                    :class="item.approved ? 'is-approved' : 'is-pending'"
                  >
                    {{ item.approved ? 'Đã phê duyệt' : 'Chờ phê duyệt' }}
                  </span>
                </div>

                <div v-if="!item.approved" class="approval-actions">
                  <button
                    type="button"
                    class="admin-btn-approve"
                    :disabled="isEmailSubmitting(item.email)"
                    @click="handleApprove(item)"
                  >
                    {{ isEmailSubmitting(item.email) ? 'Đang xử lý…' : 'Phê duyệt' }}
                  </button>

                  <template v-if="confirmingRejectEmail !== item.email">
                    <button
                      type="button"
                      class="admin-btn-reject"
                      :disabled="isEmailSubmitting(item.email)"
                      @click="requestRejectConfirm(item.email)"
                    >
                      Từ chối / Xóa
                    </button>
                  </template>
                  <div v-else class="reject-confirm-group">
                    <span class="reject-confirm-label">Xác nhận xóa?</span>
                    <button
                      type="button"
                      class="admin-btn-reject-confirm"
                      :disabled="isEmailSubmitting(item.email)"
                      @click="handleReject(item)"
                    >
                      Xác nhận xóa
                    </button>
                    <button
                      type="button"
                      class="admin-btn-cancel"
                      :disabled="isEmailSubmitting(item.email)"
                      @click="cancelRejectConfirm"
                    >
                      Hủy
                    </button>
                  </div>
                </div>
              </div>

              <dl class="approval-meta">
                <div class="approval-meta-item">
                  <dt>Email</dt>
                  <dd>{{ item.email }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Bộ phận</dt>
                  <dd>{{ item.department || 'Chưa có' }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Mã nhân viên</dt>
                  <dd>{{ item.employee_id || 'Chưa có' }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Thời gian tạo</dt>
                  <dd>{{ formatTimestamp(item.created_at) }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Cập nhật gần nhất</dt>
                  <dd>{{ formatTimestamp(item.updated_at) }}</dd>
                </div>
                <div v-if="item.approved" class="approval-meta-item">
                  <dt>Người duyệt</dt>
                  <dd>{{ item.approved_by || '---' }}</dd>
                </div>
                <div v-if="item.approved" class="approval-meta-item">
                  <dt>Thời gian duyệt</dt>
                  <dd>{{ formatTimestamp(item.approved_at) }}</dd>
                </div>
              </dl>
            </article>
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import UiIcon from '@/components/common/UiIcon.vue'
import DirectoryPanel from '@/components/contacts/DirectoryPanel.vue'
import {
  approveRegistration,
  getAdminSession,
  listApprovals,
  loadAdminDepartments as fetchAdminDepartments,
  loadAdminDirectoryContacts,
  loginAdmin,
  logoutAdmin,
  rejectRegistration,
} from '@/services/auth/adminApi.js'

const checkingSession = ref(true)
const adminUser = ref(null)
const username = ref('')
const password = ref('')
const showPassword = ref(false)
const loggingIn = ref(false)
const loggingOut = ref(false)
const loginError = ref('')
const consoleError = ref('')

const activeMainTab = ref('search')
const approvalSubTab = ref('pending')
const approvals = ref([])
const loadingApprovals = ref(false)
const refreshingAll = ref(false)
const approvalError = ref('')
const approvalNotice = ref('')
const pendingEmails = ref({})
const confirmingRejectEmail = ref('')
const directoryPanelRef = ref(null)

let active = true

/** Kiểm tra bản ghi có đang chờ phê duyệt hay không. */
function isPendingApproval(item) {
  return item?.approved !== true
}

/** Kiểm tra bản ghi đã được quản trị viên phê duyệt hay không. */
function isApprovedRecord(item) {
  return item?.approved === true
}

const pendingApprovals = computed(function getPendingApprovals() {
  return approvals.value.filter(isPendingApproval)
})

const approvedApprovals = computed(function getApprovedApprovals() {
  return approvals.value.filter(isApprovedRecord)
})

const visibleApprovals = computed(function getVisibleApprovals() {
  return approvalSubTab.value === 'pending' ? pendingApprovals.value : approvedApprovals.value
})

/** Bật/tắt hiển thị ký tự mật khẩu ở màn hình đăng nhập quản trị. */
function togglePasswordVisibility() {
  showPassword.value = !showPassword.value
}

/** Chuyển lỗi đăng nhập quản trị sang thông điệp tiếng Việt rõ ràng. */
function formatAdminLoginError(error) {
  const message = String(error?.message || '')
  if (error?.name === 'TypeError' || /failed to fetch|network/i.test(message)) {
    return 'Không kết nối được máy chủ quản trị. Vui lòng kiểm tra mạng và thử lại.'
  }
  return message || 'Đăng nhập quản trị thất bại. Vui lòng thử lại.'
}

/** Chuyển giao diện về màn hình đăng nhập khi cookie quản trị hết hạn hoặc trả 401. */
function handleAdminUnauthorized(error) {
  if (error?.status !== 401) return false
  adminUser.value = null
  approvals.value = []
  approvalError.value = ''
  approvalNotice.value = ''
  consoleError.value = ''
  confirmingRejectEmail.value = ''
  pendingEmails.value = {}
  loginError.value = error.message || 'Phiên quản trị đã hết hạn. Vui lòng đăng nhập lại.'
  return true
}

/** Định dạng mốc thời gian ISO từ backend để hiển thị dễ đọc trong bảng phê duyệt. */
function formatTimestamp(value) {
  const raw = String(value || '').trim()
  if (!raw) return '---'
  const parsed = Date.parse(raw)
  if (Number.isNaN(parsed)) return raw
  return new Intl.DateTimeFormat('vi-VN', {
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(new Date(parsed))
}

/** Kiểm tra một email có đang gửi yêu cầu phê duyệt/từ chối để khóa thao tác trùng. */
function isEmailSubmitting(email) {
  return Boolean(pendingEmails.value[email])
}

/** Đánh dấu hoặc gỡ cờ đang gửi thao tác cho một email cụ thể. */
function setEmailSubmitting(email, value) {
  if (value) {
    pendingEmails.value = { ...pendingEmails.value, [email]: true }
    return
  }
  const { [email]: _removed, ...rest } = pendingEmails.value
  pendingEmails.value = rest
}

/** Tải danh sách yêu cầu phê duyệt từ backend quản trị. */
async function refreshApprovals() {
  if (loadingApprovals.value) return
  loadingApprovals.value = true
  approvalError.value = ''
  try {
    const data = await listApprovals()
    if (!active) return
    approvals.value = data.items
  } catch (error) {
    if (!active) return
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không tải được danh sách phê duyệt.'
  } finally {
    if (active) loadingApprovals.value = false
  }
}

/** Khôi phục phiên quản trị nếu trình duyệt còn cookie hợp lệ khi mở trang /admin. */
async function initializeAdminSession() {
  checkingSession.value = true
  loginError.value = ''
  try {
    const session = await getAdminSession()
    if (!active) return
    if (session) {
      adminUser.value = session
      checkingSession.value = false
      await refreshApprovals()
    } else {
      adminUser.value = null
    }
  } catch (error) {
    if (!active) return
    adminUser.value = null
    loginError.value = formatAdminLoginError(error)
  } finally {
    if (active) checkingSession.value = false
  }
}

/** Xác thực tài khoản quản trị và nạp ngay dữ liệu phê duyệt sau khi đăng nhập thành công. */
async function handleLogin() {
  const trimmedUsername = username.value.trim()
  if (loggingIn.value || !trimmedUsername || !password.value) return
  loggingIn.value = true
  loginError.value = ''
  consoleError.value = ''
  try {
    const data = await loginAdmin(trimmedUsername, password.value)
    if (!active) return
    password.value = ''
    adminUser.value = {
      authenticated: true,
      username: data?.username || trimmedUsername,
    }
    await refreshApprovals()
  } catch (error) {
    if (!active) return
    loginError.value = formatAdminLoginError(error)
  } finally {
    if (active) loggingIn.value = false
  }
}

/** Đăng xuất phiên quản trị và xóa toàn bộ state nhạy cảm khỏi bộ nhớ trang. */
async function handleLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  consoleError.value = ''
  try {
    await logoutAdmin()
    if (!active) return
    adminUser.value = null
    approvals.value = []
    approvalError.value = ''
    approvalNotice.value = ''
    confirmingRejectEmail.value = ''
    pendingEmails.value = {}
    username.value = ''
    password.value = ''
    activeMainTab.value = 'search'
    approvalSubTab.value = 'pending'
  } catch (error) {
    if (!active) return
    if (!handleAdminUnauthorized(error)) {
      consoleError.value = error.message || 'Không đăng xuất được phiên quản trị.'
    }
  } finally {
    if (active) loggingOut.value = false
  }
}

/** Chuyển tab chính giữa Tìm kiếm và Phê duyệt; làm mới danh sách duyệt khi mở tab Phê duyệt. */
function selectMainTab(tab) {
  activeMainTab.value = tab
  consoleError.value = ''
  if (tab === 'approvals') {
    void refreshApprovals()
  }
}

/** Chuyển giữa 2 sub-tab Chờ phê duyệt và Đã phê duyệt, đồng thời đóng xác nhận xóa đang mở. */
function selectApprovalSubTab(subTab) {
  approvalSubTab.value = subTab
  confirmingRejectEmail.value = ''
}

/** Làm mới dữ liệu danh sách phê duyệt và kết quả tra cứu đang mở trên tab hiện tại. */
async function handleRefresh() {
  if (refreshingAll.value) return
  refreshingAll.value = true
  consoleError.value = ''
  approvalNotice.value = ''
  try {
    await refreshApprovals()
    if (activeMainTab.value === 'search') {
      directoryPanelRef.value?.refresh()
    }
  } finally {
    if (active) refreshingAll.value = false
  }
}

/** Phê duyệt một yêu cầu đăng ký và cập nhật bản ghi sang danh sách Đã phê duyệt. */
async function handleApprove(item) {
  const email = item?.email
  if (!email || isEmailSubmitting(email)) return
  setEmailSubmitting(email, true)
  approvalError.value = ''
  approvalNotice.value = ''
  if (confirmingRejectEmail.value === email) confirmingRejectEmail.value = ''
  try {
    const result = await approveRegistration(email)
    if (!active) return
    if (result?.item) {
      /** Thay thế đúng bản ghi vừa được server phê duyệt để chuyển ngay sang sub-tab Đã phê duyệt. */
      const replaceApprovedItem = (entry) => (entry.email === email ? result.item : entry)
      approvals.value = approvals.value.map(replaceApprovedItem)
    } else {
      await refreshApprovals()
    }
    approvalNotice.value = `Đã phê duyệt tài khoản ${email}.`
  } catch (error) {
    if (!active) return
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không thể phê duyệt tài khoản này.'
  } finally {
    if (active) setEmailSubmitting(email, false)
  }
}

/** Mở bước xác nhận xóa/từ chối ngay trên thẻ để tránh bấm nhầm thao tác xóa. */
function requestRejectConfirm(email) {
  confirmingRejectEmail.value = email
  approvalError.value = ''
}

/** Đóng bước xác nhận xóa/từ chối khi quản trị viên đổi ý. */
function cancelRejectConfirm() {
  confirmingRejectEmail.value = ''
}

/** Gửi lệnh xóa yêu cầu đăng ký khỏi cơ sở dữ liệu sau khi đã xác nhận. */
async function handleReject(item) {
  const email = item?.email
  if (!email || isEmailSubmitting(email)) return
  setEmailSubmitting(email, true)
  approvalError.value = ''
  approvalNotice.value = ''
  try {
    await rejectRegistration(email)
    if (!active) return
    confirmingRejectEmail.value = ''
    /** Loại bỏ bản ghi đã xóa khỏi danh sách hiển thị sau khi backend xác nhận thành công. */
    const keepOtherEmails = (entry) => entry.email !== email
    approvals.value = approvals.value.filter(keepOtherEmails)
    approvalNotice.value = `Đã từ chối và xóa yêu cầu của ${email}.`
  } catch (error) {
    if (!active) return
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không thể từ chối hoặc xóa yêu cầu này.'
  } finally {
    if (active) setEmailSubmitting(email, false)
  }
}

/** Tải danh bạ quản trị và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminContacts(query) {
  try {
    return await loadAdminDirectoryContacts(query)
  } catch (error) {
    if (active && error?.name !== 'AbortError') handleAdminUnauthorized(error)
    throw error
  }
}

/** Tải danh sách bộ phận quản trị và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminDepartments(signal, force) {
  try {
    return await fetchAdminDepartments(signal, force)
  } catch (error) {
    if (active && error?.name !== 'AbortError') handleAdminUnauthorized(error)
    throw error
  }
}

/** Chế độ quản trị nhận trạng thái trực tiếp từ API tìm kiếm, không mở WebSocket Chatd người dùng. */
function noopRefreshPresence() {}

/** Đánh dấu view đã unmount để bỏ qua phản hồi bất đồng bộ đến muộn. */
function cleanupAdminView() {
  active = false
}

onMounted(initializeAdminSession)
onUnmounted(cleanupAdminView)
</script>

<style scoped>
.admin-view {
  min-height: 100vh;
  background: #f1f5f9;
  color: #0f172a;
}

.admin-login-shell,
.admin-console-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}

.admin-topbar {
  height: 58px;
  padding: 0 24px;
  background: #1e293b;
  color: #f8fafc;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid #334155;
}

.admin-brand {
  display: flex;
  align-items: center;
  gap: 10px;
}

.admin-brand-logo {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  object-fit: contain;
}

.admin-brand-title {
  font-size: 1.12rem;
  font-weight: 700;
}

.admin-badge {
  padding: 2px 9px;
  border-radius: 999px;
  background: #0284c7;
  color: #ffffff;
  font-size: 0.75rem;
  font-weight: 700;
}

.admin-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.admin-user-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: #334155;
  color: #e2e8f0;
  font-size: 0.84rem;
  font-weight: 600;
}

.admin-pill-icon,
.admin-btn-icon,
.admin-tab-icon {
  width: 15px;
  height: 15px;
  flex-shrink: 0;
}

.admin-btn-secondary,
.admin-btn-danger-outline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
}

.admin-btn-secondary {
  border: 1px solid #475569;
  background: #334155;
  color: #f8fafc;
}

.admin-btn-secondary:hover:not(:disabled) {
  background: #475569;
}

.admin-btn-danger-outline {
  border: 1px solid #f87171;
  background: transparent;
  color: #fecaca;
}

.admin-btn-danger-outline:hover:not(:disabled) {
  background: #dc2626;
  border-color: #dc2626;
  color: #ffffff;
}

.admin-login-wrapper {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px 16px;
}

.admin-loading-card,
.admin-login-card {
  width: 100%;
  max-width: 440px;
  margin: auto;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  padding: 32px;
  box-shadow: 0 12px 28px -8px rgba(15, 23, 42, 0.12);
}

.admin-loading-card {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  font-weight: 600;
  color: #334155;
}

.admin-spinner {
  width: 18px;
  height: 18px;
  border: 2px solid #cbd5e1;
  border-top-color: #2563eb;
  border-radius: 50%;
  animation: admin-spin 0.8s linear infinite;
}

@keyframes admin-spin {
  to {
    transform: rotate(360deg);
  }
}

.admin-card-header {
  margin-bottom: 24px;
}

.admin-card-header h1 {
  font-size: 1.38rem;
  margin-bottom: 8px;
  color: #0f172a;
}

.admin-card-header p {
  font-size: 0.88rem;
  color: #64748b;
  line-height: 1.5;
}

.admin-login-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.admin-form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.admin-form-group label {
  font-size: 0.84rem;
  font-weight: 600;
  color: #334155;
}

.admin-input-box {
  display: flex;
  align-items: center;
  border: 1.5px solid #cbd5e1;
  border-radius: 10px;
  background: #f8fafc;
}

.admin-input-box:focus-within {
  background: #ffffff;
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
}

.admin-input-icon {
  width: 18px;
  height: 18px;
  margin-left: 12px;
  color: #94a3b8;
  flex-shrink: 0;
}

.admin-input-box input {
  flex: 1;
  border: 0;
  background: transparent;
  padding: 11px 12px 11px 10px;
  font-size: 0.92rem;
  color: #0f172a;
  outline: none;
}

.admin-toggle-eye {
  border: 0;
  background: transparent;
  color: #64748b;
  padding: 8px 12px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
}

.admin-btn-primary {
  border: 0;
  border-radius: 10px;
  padding: 12px 18px;
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%);
  color: #ffffff;
  font-size: 0.92rem;
  font-weight: 700;
  cursor: pointer;
}

.admin-btn-primary:disabled,
.admin-btn-secondary:disabled,
.admin-btn-danger-outline:disabled,
.admin-btn-approve:disabled,
.admin-btn-reject:disabled,
.admin-btn-reject-confirm:disabled,
.admin-btn-cancel:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.admin-main {
  width: min(1040px, 100% - 32px);
  margin: 24px auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.admin-main-tabs {
  display: inline-flex;
  gap: 8px;
  padding: 5px;
  border-radius: 12px;
  background: #e2e8f0;
  align-self: flex-start;
}

.admin-main-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 0;
  border-radius: 9px;
  padding: 9px 16px;
  background: transparent;
  color: #475569;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
}

.admin-main-tab.active {
  background: #ffffff;
  color: #1d4ed8;
  box-shadow: 0 2px 6px rgba(15, 23, 42, 0.08);
}

.admin-tab-count {
  min-width: 22px;
  height: 22px;
  padding: 0 6px;
  border-radius: 999px;
  background: #cbd5e1;
  color: #1e293b;
  font-size: 0.76rem;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.admin-tab-count.has-pending {
  background: #f59e0b;
  color: #ffffff;
}

.admin-section {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.04);
}

.admin-section-header h2 {
  font-size: 1.15rem;
  margin-bottom: 4px;
}

.admin-section-header p {
  font-size: 0.86rem;
  color: #64748b;
}

.admin-directory-wrap {
  display: flex;
  justify-content: center;
}

.admin-directory-wrap :deep(.contacts-col) {
  max-width: 100%;
  flex-basis: 100%;
}

.admin-sub-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 12px;
}

.admin-sub-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 14px;
  border-radius: 9px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #475569;
  font-size: 0.86rem;
  font-weight: 600;
  cursor: pointer;
}

.admin-sub-tab.active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}

.admin-sub-badge {
  padding: 1px 7px;
  border-radius: 999px;
  background: #fef3c7;
  color: #92400e;
  font-size: 0.76rem;
  font-weight: 700;
}

.admin-sub-badge.is-approved {
  background: #dcfce7;
  color: #166534;
}

.admin-alert {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 14px;
  border-radius: 10px;
  font-size: 0.86rem;
  font-weight: 500;
}

.admin-alert.is-error {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.admin-alert.is-success {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
}

.admin-alert-icon {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}

.admin-empty-box {
  padding: 36px 16px;
  text-align: center;
  color: #64748b;
  border: 1px dashed #cbd5e1;
  border-radius: 12px;
  background: #f8fafc;
}

.approval-list {
  display: grid;
  gap: 12px;
}

.approval-card {
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 16px;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.approval-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.approval-identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.approval-identity h3 {
  font-size: 1rem;
  color: #0f172a;
}

.approval-status-badge {
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 0.74rem;
  font-weight: 700;
}

.approval-status-badge.is-pending {
  background: #fef3c7;
  color: #92400e;
}

.approval-status-badge.is-approved {
  background: #dcfce7;
  color: #166534;
}

.approval-actions,
.reject-confirm-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.reject-confirm-label {
  font-size: 0.82rem;
  font-weight: 600;
  color: #b91c1c;
}

.admin-btn-approve,
.admin-btn-reject,
.admin-btn-reject-confirm,
.admin-btn-cancel {
  padding: 7px 13px;
  border-radius: 8px;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
}

.admin-btn-approve {
  border: 0;
  background: #16a34a;
  color: #ffffff;
}

.admin-btn-approve:hover:not(:disabled) {
  background: #15803d;
}

.admin-btn-reject {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
}

.admin-btn-reject:hover:not(:disabled) {
  background: #fee2e2;
}

.admin-btn-reject-confirm {
  border: 0;
  background: #dc2626;
  color: #ffffff;
}

.admin-btn-cancel {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
}

.approval-meta {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 10px 16px;
}

.approval-meta-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.approval-meta-item dt {
  font-size: 0.74rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.02em;
}

.approval-meta-item dd {
  font-size: 0.88rem;
  color: #1e293b;
  overflow-wrap: anywhere;
}

@media (max-width: 640px) {
  .admin-topbar {
    height: auto;
    padding: 12px 14px;
    flex-wrap: wrap;
  }

  .admin-main {
    width: calc(100% - 20px);
    margin: 14px auto;
  }

  .admin-section {
    padding: 14px;
  }
}
</style>
