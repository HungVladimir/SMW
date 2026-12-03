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
            <p>Phê duyệt yêu cầu đăng nhập Single ID, chuyển site và tra cứu danh bạ nội bộ.</p>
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
            class="admin-btn-danger-outline"
            :disabled="loggingOut"
            @click="handleLogout"
          >
            <UiIcon name="logout-outline" class="admin-btn-icon" />
            <span>{{ loggingOut ? 'Đang thoát…' : 'Đăng xuất' }}</span>
          </button>
        </div>
      </header>

      <main class="admin-main">
        <div v-if="consoleError" class="admin-alert is-error" role="alert">
          <UiIcon name="warning-outline" class="admin-alert-icon" />
          <span>{{ consoleError }}</span>
        </div>

        <!-- 3 tab chính của cổng Quản trị -->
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
          <button
            id="admin-tab-site-changes"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'site-changes' }"
            :aria-selected="activeMainTab === 'site-changes'"
            @click="selectMainTab('site-changes')"
          >
            <UiIcon name="office" class="admin-tab-icon" />
            <span>Chuyển site</span>
            <span class="admin-tab-count" :class="{ 'has-pending': pendingSiteChanges.length > 0 }">
              {{ pendingSiteChanges.length }}
            </span>
          </button>
        </div>

        <!-- Tab 1: Tra cứu danh bạ chỉ đọc theo từng site -->
        <section
          v-show="activeMainTab === 'search'"
          class="admin-section admin-directory-section"
          aria-labelledby="admin-tab-search"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>Tra cứu danh bạ nhân viên</h2>
              <p>Chỉ xem thông tin máy lẻ, bộ phận, email và mã nhân viên theo từng site.</p>
            </div>

            <div
              v-if="adminSites.length"
              class="admin-site-selector"
              role="group"
              aria-label="Chọn site tra cứu danh bạ"
            >
              <span class="admin-site-selector-label">Site</span>
              <div class="admin-site-pills">
                <button
                  v-for="site in adminSites"
                  :key="site.key"
                  type="button"
                  class="admin-site-pill"
                  :class="{ active: selectedDirectorySite === site.key }"
                  :data-site="site.key"
                  :aria-pressed="selectedDirectorySite === site.key"
                  @click="selectDirectorySite(site.key)"
                >
                  <span>{{ site.label || site.key }}</span>
                  <span v-if="site.extension_digits" class="admin-site-digits">
                    ({{ site.extension_digits }} số)
                  </span>
                </button>
              </div>
            </div>
          </div>

          <div class="admin-directory-wrap">
            <DirectoryPanel
              :active="directoryPanelActive"
              :admin-mode="true"
              :extension-digits="selectedDirectoryExtensionDigits"
              :load-contacts="loadAdminContacts"
              :peek-contacts="peekAdminContacts"
              :load-departments="loadAdminDepartments"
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

          <div class="admin-approval-toolbar">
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

            <div class="admin-toolbar-right">
              <div
                v-if="adminSites.length"
                class="admin-site-filter"
                role="group"
                aria-label="Lọc yêu cầu phê duyệt theo site"
              >
                <button
                  type="button"
                  class="admin-site-filter-btn"
                  :class="{ active: selectedApprovalSite === '' }"
                  :aria-pressed="selectedApprovalSite === ''"
                  @click="selectApprovalSite('')"
                >
                  Tất cả
                </button>
                <button
                  v-for="site in adminSites"
                  :key="site.key"
                  type="button"
                  class="admin-site-filter-btn"
                  :class="{ active: selectedApprovalSite === site.key }"
                  :data-site="site.key"
                  :aria-pressed="selectedApprovalSite === site.key"
                  @click="selectApprovalSite(site.key)"
                >
                  {{ site.label || site.key }}
                </button>
              </div>

              <button
                type="button"
                class="admin-approval-refresh"
                aria-label="Làm mới danh sách phê duyệt"
                title="Làm mới danh sách phê duyệt"
                :disabled="loadingApprovals || loggingOut"
                @click="refreshApprovals()"
              >
                <UiIcon name="refresh-arrow" class="admin-btn-icon" />
              </button>
            </div>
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
            <article
              v-for="item in visibleApprovals"
              :key="getApprovalKey(item)"
              class="approval-card"
            >
              <div class="approval-card-head">
                <div class="approval-identity">
                  <h3>{{ item.name || item.email }}</h3>
                  <span v-if="item.site_label || item.site_key" class="approval-site-badge">
                    {{ item.site_label || item.site_key }}
                  </span>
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
                    :disabled="isApprovalSubmitting(item)"
                    @click="handleApprove(item)"
                  >
                    {{ isApprovalSubmitting(item) ? 'Đang xử lý…' : 'Phê duyệt' }}
                  </button>

                  <template v-if="confirmingRejectKey !== getApprovalKey(item)">
                    <button
                      type="button"
                      class="admin-btn-reject"
                      :disabled="isApprovalSubmitting(item)"
                      @click="requestRejectConfirm(item)"
                    >
                      Từ chối / Xóa
                    </button>
                  </template>
                  <div v-else class="reject-confirm-group">
                    <span class="reject-confirm-label">Xác nhận xóa?</span>
                    <button
                      type="button"
                      class="admin-btn-reject-confirm"
                      :disabled="isApprovalSubmitting(item)"
                      @click="handleReject(item)"
                    >
                      Xác nhận xóa
                    </button>
                    <button
                      type="button"
                      class="admin-btn-cancel"
                      :disabled="isApprovalSubmitting(item)"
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

        <!-- Tab 3: Quản lý yêu cầu chuyển site của người dùng -->
        <section
          v-show="activeMainTab === 'site-changes'"
          class="admin-section admin-site-changes-section"
          aria-labelledby="admin-tab-site-changes"
        >
          <div class="admin-section-header">
            <h2>Quản lý yêu cầu chuyển site</h2>
            <p>
              Khi phê duyệt chuyển site, tài khoản Wazo ở site cũ sẽ bị xóa và hệ thống tạo lại tài
              khoản mới trên site đích.
            </p>
          </div>

          <div class="admin-approval-toolbar">
            <div class="admin-sub-tabs" role="tablist" aria-label="Trạng thái chuyển site">
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: siteChangeSubTab === 'pending' }"
                :aria-selected="siteChangeSubTab === 'pending'"
                @click="selectSiteChangeSubTab('pending')"
              >
                <span>Chờ chuyển</span>
                <span class="admin-sub-badge">{{ pendingSiteChanges.length }}</span>
              </button>
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: siteChangeSubTab === 'processed' }"
                :aria-selected="siteChangeSubTab === 'processed'"
                @click="selectSiteChangeSubTab('processed')"
              >
                <span>Đã xử lý</span>
                <span class="admin-sub-badge is-approved">{{ processedSiteChanges.length }}</span>
              </button>
            </div>

            <div class="admin-toolbar-right">
              <button
                type="button"
                class="admin-approval-refresh"
                aria-label="Làm mới danh sách chuyển site"
                title="Làm mới danh sách chuyển site"
                :disabled="loadingSiteChanges || loggingOut"
                @click="refreshSiteChanges()"
              >
                <UiIcon name="refresh-arrow" class="admin-btn-icon" />
              </button>
            </div>
          </div>

          <div v-if="siteChangeError" class="admin-alert is-error" role="alert">
            <UiIcon name="warning-outline" class="admin-alert-icon" />
            <span>{{ siteChangeError }}</span>
          </div>

          <div v-if="siteChangeNotice" class="admin-alert is-success" role="status">
            <UiIcon name="info-outline" class="admin-alert-icon" />
            <span>{{ siteChangeNotice }}</span>
          </div>

          <div
            v-if="loadingSiteChanges && !siteChanges.length"
            class="admin-empty-box"
            role="status"
          >
            Đang tải danh sách chuyển site…
          </div>

          <div v-else-if="!visibleSiteChanges.length" class="admin-empty-box">
            {{
              siteChangeSubTab === 'pending'
                ? 'Không có yêu cầu chuyển site nào đang chờ xử lý.'
                : 'Chưa có yêu cầu chuyển site nào đã xử lý.'
            }}
          </div>

          <div v-else class="approval-list">
            <article v-for="item in visibleSiteChanges" :key="item.id" class="approval-card">
              <div class="approval-card-head">
                <div class="approval-identity">
                  <h3>{{ item.name || item.email }}</h3>
                  <span class="site-route-badge">{{ formatSiteRoute(item) }}</span>
                  <span
                    class="approval-status-badge"
                    :class="getSiteChangeStatusClass(item.status)"
                  >
                    {{ getSiteChangeStatusLabel(item.status) }}
                  </span>
                </div>

                <div
                  v-if="item.status === 'pending' || item.status === 'migration_partial'"
                  class="approval-actions"
                >
                  <template v-if="item.status === 'pending'">
                    <template v-if="confirmingSiteChangeAction?.id !== item.id">
                      <button
                        type="button"
                        class="admin-btn-approve"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="requestSiteChangeConfirm(item.id, 'approve')"
                      >
                        Phê duyệt chuyển
                      </button>
                      <button
                        type="button"
                        class="admin-btn-reject"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="requestSiteChangeConfirm(item.id, 'reject')"
                      >
                        Từ chối
                      </button>
                    </template>

                    <div
                      v-else-if="confirmingSiteChangeAction?.action === 'approve'"
                      class="site-change-confirm-group"
                    >
                      <span class="site-change-confirm-note">
                        Sẽ xóa tài khoản Wazo ở {{ getFromSiteLabel(item) }} và tạo tài khoản mới
                        tại {{ getToSiteLabel(item) }}.
                      </span>
                      <button
                        type="button"
                        class="admin-btn-approve"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="handleApproveSiteChange(item)"
                      >
                        {{ isSiteChangeSubmitting(item.id) ? 'Đang chuyển…' : 'Xác nhận chuyển' }}
                      </button>
                      <button
                        type="button"
                        class="admin-btn-cancel"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="cancelSiteChangeConfirm"
                      >
                        Hủy
                      </button>
                    </div>

                    <div v-else class="site-change-confirm-group">
                      <input
                        v-model="siteChangeRejectReason"
                        type="text"
                        class="admin-inline-reason-input"
                        maxlength="500"
                        placeholder="Lý do từ chối (tùy chọn)"
                        aria-label="Lý do từ chối chuyển site"
                        :disabled="isSiteChangeSubmitting(item.id)"
                      />
                      <button
                        type="button"
                        class="admin-btn-reject-confirm"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="handleRejectSiteChange(item)"
                      >
                        {{ isSiteChangeSubmitting(item.id) ? 'Đang xử lý…' : 'Xác nhận từ chối' }}
                      </button>
                      <button
                        type="button"
                        class="admin-btn-cancel"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="cancelSiteChangeConfirm"
                      >
                        Hủy
                      </button>
                    </div>
                  </template>

                  <button
                    v-else
                    type="button"
                    class="admin-btn-retry"
                    :disabled="isSiteChangeSubmitting(item.id)"
                    @click="handleApproveSiteChange(item)"
                  >
                    {{
                      isSiteChangeSubmitting(item.id)
                        ? 'Đang thử lại…'
                        : 'Thử lại tạo tài khoản đích'
                    }}
                  </button>
                </div>
              </div>

              <div
                v-if="item.status === 'migration_partial'"
                class="admin-alert is-error"
                role="alert"
              >
                <UiIcon name="warning-outline" class="admin-alert-icon" />
                <span>
                  {{
                    item.error_detail ||
                    'Tài khoản site cũ đã được xóa nhưng bước tạo tài khoản tại site đích chưa hoàn tất.'
                  }}
                </span>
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
                  <dt>Tuyến chuyển</dt>
                  <dd>{{ formatSiteRoute(item) }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Lý do</dt>
                  <dd>{{ item.reason || 'Không ghi lý do' }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>Thời gian gửi</dt>
                  <dd>{{ formatTimestamp(item.created_at) }}</dd>
                </div>
                <div
                  v-if="
                    item.reviewed_by ||
                    item.reviewed_at ||
                    item.status === 'approved' ||
                    item.status === 'rejected'
                  "
                  class="approval-meta-item"
                >
                  <dt>Người xử lý</dt>
                  <dd>{{ item.reviewed_by || '---' }}</dd>
                </div>
                <div
                  v-if="
                    item.reviewed_at || item.status === 'approved' || item.status === 'rejected'
                  "
                  class="approval-meta-item"
                >
                  <dt>Thời gian xử lý</dt>
                  <dd>{{ formatTimestamp(item.reviewed_at || item.updated_at) }}</dd>
                </div>
                <div
                  v-if="item.status === 'rejected' && item.error_detail"
                  class="approval-meta-item"
                >
                  <dt>Ghi chú từ chối</dt>
                  <dd>{{ item.error_detail }}</dd>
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
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import UiIcon from '@/components/common/UiIcon.vue'
import DirectoryPanel from '@/components/contacts/DirectoryPanel.vue'
import {
  approveAdminRegistration,
  approveAdminSiteChange,
  fetchAdminApprovals,
  fetchAdminDirectoryContacts,
  fetchAdminDirectoryDepartments,
  fetchAdminSiteChanges,
  fetchAdminSites,
  getAdminSession,
  loginAdmin,
  logoutAdmin,
  rejectAdminRegistration,
  rejectAdminSiteChange,
} from '@/services/auth/adminApi.js'

const SITE_CHANGE_STATUS_LABELS = {
  pending: 'Chờ duyệt',
  migration_partial: 'Chưa hoàn tất bước đích',
  approved: 'Đã chuyển',
  rejected: 'Từ chối',
}

const SITE_CHANGE_STATUS_CLASSES = {
  pending: 'is-pending',
  migration_partial: 'is-partial',
  approved: 'is-approved',
  rejected: 'is-rejected',
}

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
const adminSites = ref([])
const selectedDirectorySite = ref('')
const directorySiteRefreshing = ref(false)

const approvalSubTab = ref('pending')
const selectedApprovalSite = ref('')
const approvals = ref([])
const loadingApprovals = ref(false)
const approvalError = ref('')
const approvalNotice = ref('')
const pendingApprovalKeys = ref({})
const confirmingRejectKey = ref('')

const siteChangeSubTab = ref('pending')
const siteChanges = ref([])
const loadingSiteChanges = ref(false)
const siteChangeError = ref('')
const siteChangeNotice = ref('')
const pendingSiteChangeIds = ref({})
const confirmingSiteChangeAction = ref(null)
const siteChangeRejectReason = ref('')

let active = true
let adminSessionEpoch = 0
let approvalRequestToken = 0
let siteChangeRequestToken = 0
let directorySwitchToken = 0
let pendingDirectorySiteReload = false
let pendingDirectorySwitchWhileInactive = false
let hasDirectoryRequestStarted = false

/** Lấy CSRF token hiện tại của phiên quản trị để truyền xuống các thao tác ghi. */
function getAdminCsrfToken() {
  return String(adminUser.value?.csrf_token || '')
}

/** Tạo khóa duy nhất theo site và email để tránh trùng thẻ khi cùng email tồn tại trên nhiều site. */
function getApprovalKey(item) {
  const siteScope = String(item?.site_key || item?.tenant || '').trim()
  const email = String(item?.email || '').trim()
  return `${siteScope}:${email}`
}

/** Kiểm tra một phần tử site có khớp khóa site tra cứu danh bạ đang chọn hay không. */
function matchesCurrentDirectorySite(site) {
  return site?.key === selectedDirectorySite.value
}

/** Kiểm tra một phần tử site có khớp bộ lọc site của tab Phê duyệt hay không. */
function matchesCurrentApprovalSite(site) {
  return site?.key === selectedApprovalSite.value
}

/** Tìm cấu hình site theo key trong danh sách site đã tải từ backend. */
function findSiteByKey(siteKey) {
  const normalized = String(siteKey || '').trim()
  if (!normalized) return null
  /** Kiểm tra site trong danh sách có khớp khóa cần tìm hay không. */
  function matchesSiteKey(site) {
    return site?.key === normalized
  }
  return adminSites.value.find(matchesSiteKey) || null
}

/** Lấy nhãn hiển thị cho một site từ trường nhãn backend hoặc cấu hình site đã tải. */
function getSiteLabel(siteKey, explicitLabel = '') {
  const cleanedLabel = String(explicitLabel || '').trim()
  if (cleanedLabel) return cleanedLabel
  const matched = findSiteByKey(siteKey)
  if (matched?.label) return matched.label
  return String(siteKey || '').trim() || '---'
}

/** Lấy nhãn site nguồn của một yêu cầu chuyển site. */
function getFromSiteLabel(item) {
  return getSiteLabel(item?.from_site, item?.from_site_label)
}

/** Lấy nhãn site đích của một yêu cầu chuyển site. */
function getToSiteLabel(item) {
  return getSiteLabel(item?.to_site, item?.to_site_label)
}

/** Định dạng tuyến chuyển site dạng "V1 → V3" để hiển thị trên thẻ yêu cầu. */
function formatSiteRoute(item) {
  return `${getFromSiteLabel(item)} → ${getToSiteLabel(item)}`
}

/** Kiểm tra bản ghi đăng ký có đang chờ phê duyệt hay không. */
function isPendingApproval(item) {
  return item?.approved !== true
}

/** Kiểm tra bản ghi đăng ký đã được quản trị viên phê duyệt hay không. */
function isApprovedRecord(item) {
  return item?.approved === true
}

/** Kiểm tra bản ghi đăng ký có thuộc site đang lọc (hoặc không bật lọc site) hay không. */
function matchesApprovalSite(item) {
  if (!selectedApprovalSite.value) return true
  if (!item?.site_key) return true
  return item.site_key === selectedApprovalSite.value
}

/** Kiểm tra yêu cầu chuyển site còn đang chờ xử lý hoặc đang lỗi bước đích cần thử lại. */
function isPendingSiteChange(item) {
  return item?.status === 'pending' || item?.status === 'migration_partial'
}

/** Kiểm tra yêu cầu chuyển site đã hoàn tất phê duyệt hoặc đã bị từ chối. */
function isProcessedSiteChange(item) {
  return item?.status === 'approved' || item?.status === 'rejected'
}

/** Chuyển mã trạng thái yêu cầu chuyển site sang nhãn tiếng Việt rõ nghĩa. */
function getSiteChangeStatusLabel(status) {
  return SITE_CHANGE_STATUS_LABELS[status] || String(status || 'Chưa rõ')
}

/** Chuyển mã trạng thái yêu cầu chuyển site sang lớp CSS huy hiệu tương ứng. */
function getSiteChangeStatusClass(status) {
  return SITE_CHANGE_STATUS_CLASSES[status] || 'is-pending'
}

/** Xác định cấu hình site đang chọn cho tab Tìm kiếm danh bạ. */
const selectedDirectorySiteConfig = computed(function getSelectedDirectorySiteConfig() {
  if (!adminSites.value.length) return null
  return adminSites.value.find(matchesCurrentDirectorySite) || adminSites.value[0]
})

/** Trả số chữ số máy lẻ (4 hoặc 5) của site đang chọn để DirectoryPanel kiểm tra đầu vào. */
const selectedDirectoryExtensionDigits = computed(function getSelectedDirectoryExtensionDigits() {
  const digits = Number(selectedDirectorySiteConfig.value?.extension_digits)
  if (digits === 4 || digits === 5) return digits
  return undefined
})

/** Xác định trạng thái active truyền xuống DirectoryPanel, tạm tắt một nhịp khi đổi site để nạp lại dữ liệu. */
const directoryPanelActive = computed(function isDirectoryPanelActive() {
  return activeMainTab.value === 'search' && !directorySiteRefreshing.value
})

/** Lọc danh sách phê duyệt theo bộ lọc site đang chọn ở thanh công cụ. */
const siteFilteredApprovals = computed(function getSiteFilteredApprovals() {
  return approvals.value.filter(matchesApprovalSite)
})

/** Danh sách tài khoản đang chờ phê duyệt sau khi áp bộ lọc site. */
const pendingApprovals = computed(function getPendingApprovals() {
  return siteFilteredApprovals.value.filter(isPendingApproval)
})

/** Danh sách tài khoản đã được phê duyệt sau khi áp bộ lọc site. */
const approvedApprovals = computed(function getApprovedApprovals() {
  return siteFilteredApprovals.value.filter(isApprovedRecord)
})

/** Tập bản ghi phê duyệt hiển thị theo sub-tab hiện hành. */
const visibleApprovals = computed(function getVisibleApprovals() {
  return approvalSubTab.value === 'pending' ? pendingApprovals.value : approvedApprovals.value
})

/** Danh sách yêu cầu chuyển site đang chờ duyệt hoặc chưa hoàn tất bước đích. */
const pendingSiteChanges = computed(function getPendingSiteChanges() {
  return siteChanges.value.filter(isPendingSiteChange)
})

/** Danh sách yêu cầu chuyển site đã được phê duyệt hoặc từ chối. */
const processedSiteChanges = computed(function getProcessedSiteChanges() {
  return siteChanges.value.filter(isProcessedSiteChange)
})

/** Tập yêu cầu chuyển site hiển thị theo sub-tab hiện hành. */
const visibleSiteChanges = computed(function getVisibleSiteChanges() {
  return siteChangeSubTab.value === 'pending'
    ? pendingSiteChanges.value
    : processedSiteChanges.value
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

/** Xóa toàn bộ dữ liệu nhạy cảm và trạng thái tạm thời của bảng điều khiển quản trị. */
function resetAdminConsoleState() {
  adminSessionEpoch += 1
  approvalRequestToken += 1
  siteChangeRequestToken += 1
  directorySwitchToken += 1
  pendingDirectorySiteReload = false
  pendingDirectorySwitchWhileInactive = false
  hasDirectoryRequestStarted = false
  directorySiteRefreshing.value = false
  loadingApprovals.value = false
  loadingSiteChanges.value = false
  adminUser.value = null
  adminSites.value = []
  selectedDirectorySite.value = ''
  selectedApprovalSite.value = ''
  approvals.value = []
  approvalError.value = ''
  approvalNotice.value = ''
  confirmingRejectKey.value = ''
  pendingApprovalKeys.value = {}
  siteChanges.value = []
  siteChangeError.value = ''
  siteChangeNotice.value = ''
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
  pendingSiteChangeIds.value = {}
  consoleError.value = ''
}

/** Chuyển giao diện về màn hình đăng nhập khi cookie quản trị hết hạn hoặc trả 401. */
function handleAdminUnauthorized(error) {
  if (error?.status !== 401) return false
  resetAdminConsoleState()
  loginError.value = error.message || 'Phiên quản trị đã hết hạn. Vui lòng đăng nhập lại.'
  return true
}

/** Định dạng mốc thời gian ISO từ backend để hiển thị dễ đọc trong bảng quản trị. */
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

/** Kiểm tra một bản ghi phê duyệt có đang gửi thao tác lên backend để khóa bấm trùng. */
function isApprovalSubmitting(item) {
  return Boolean(pendingApprovalKeys.value[getApprovalKey(item)])
}

/** Đánh dấu hoặc gỡ cờ đang gửi thao tác cho một bản ghi phê duyệt. */
function setApprovalSubmitting(item, value) {
  const key = getApprovalKey(item)
  if (value) {
    pendingApprovalKeys.value = { ...pendingApprovalKeys.value, [key]: true }
    return
  }
  const { [key]: _removed, ...rest } = pendingApprovalKeys.value
  pendingApprovalKeys.value = rest
}

/** Kiểm tra một yêu cầu chuyển site có đang gửi thao tác lên backend hay không. */
function isSiteChangeSubmitting(requestId) {
  return Boolean(pendingSiteChangeIds.value[requestId])
}

/** Đánh dấu hoặc gỡ cờ đang gửi thao tác cho một yêu cầu chuyển site cụ thể. */
function setSiteChangeSubmitting(requestId, value) {
  if (value) {
    pendingSiteChangeIds.value = { ...pendingSiteChangeIds.value, [requestId]: true }
    return
  }
  const { [requestId]: _removed, ...rest } = pendingSiteChangeIds.value
  pendingSiteChangeIds.value = rest
}

/** Kích hoạt lại việc nạp bộ phận và danh bạ trên DirectoryPanel sau khi đổi site tra cứu. */
async function triggerDirectorySiteReload() {
  const currentToken = ++directorySwitchToken
  pendingDirectorySiteReload = true
  directorySiteRefreshing.value = true
  await nextTick()
  // Bỏ qua nếu view đã unmount hoặc quản trị viên vừa chuyển tiếp sang site khác mới hơn.
  if (!active || currentToken !== directorySwitchToken) return
  directorySiteRefreshing.value = false
  await nextTick()
  if (!active || currentToken !== directorySwitchToken) return
  pendingDirectorySiteReload = false
}

/** Tải danh sách site Wazo từ backend; tự chọn site mặc định khi chưa chọn site tra cứu. */
async function loadAdminSites(sessionEpoch = adminSessionEpoch) {
  try {
    const data = await fetchAdminSites()
    // Bỏ qua phản hồi đến muộn sau khi phiên quản trị đã đăng xuất hoặc đổi sang phiên mới.
    if (!active || sessionEpoch !== adminSessionEpoch) return
    adminSites.value = data.items
    const previousSite = selectedDirectorySite.value
    const hasSelectedSite = adminSites.value.some(matchesCurrentDirectorySite)
    if (!hasSelectedSite) {
      selectedDirectorySite.value = data.defaultSite || adminSites.value[0]?.key || ''
    }
    if (selectedApprovalSite.value && !adminSites.value.some(matchesCurrentApprovalSite)) {
      selectedApprovalSite.value = ''
    }
    if (
      hasDirectoryRequestStarted &&
      selectedDirectorySite.value &&
      selectedDirectorySite.value !== previousSite
    ) {
      void triggerDirectorySiteReload()
    }
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (handleAdminUnauthorized(error)) return
    consoleError.value = error.message || 'Không tải được danh sách site.'
  }
}

/** Tải danh sách yêu cầu phê duyệt từ backend quản trị theo bộ lọc site đang chọn. */
async function refreshApprovals(force = false) {
  if (loadingApprovals.value && force !== true) return
  const sessionEpoch = adminSessionEpoch
  const requestToken = ++approvalRequestToken
  const requestedSite = selectedApprovalSite.value
  loadingApprovals.value = true
  approvalError.value = ''
  try {
    const data = await fetchAdminApprovals(requestedSite)
    // Kiểm tra thế hệ phiên, mã lượt gọi và bộ lọc site để không ghi đè dữ liệu từ request cũ hơn.
    if (
      !active ||
      sessionEpoch !== adminSessionEpoch ||
      requestToken !== approvalRequestToken ||
      requestedSite !== selectedApprovalSite.value
    ) {
      return
    }
    approvals.value = data.items
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch || requestToken !== approvalRequestToken) {
      return
    }
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không tải được danh sách phê duyệt.'
  } finally {
    if (active && sessionEpoch === adminSessionEpoch && requestToken === approvalRequestToken) {
      loadingApprovals.value = false
    }
  }
}

/** Tải danh sách yêu cầu chuyển site từ backend quản trị. */
async function refreshSiteChanges(force = false) {
  if (loadingSiteChanges.value && force !== true) return
  const sessionEpoch = adminSessionEpoch
  const requestToken = ++siteChangeRequestToken
  loadingSiteChanges.value = true
  siteChangeError.value = ''
  try {
    const data = await fetchAdminSiteChanges()
    if (!active || sessionEpoch !== adminSessionEpoch || requestToken !== siteChangeRequestToken) {
      return
    }
    siteChanges.value = data.items
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch || requestToken !== siteChangeRequestToken) {
      return
    }
    if (handleAdminUnauthorized(error)) return
    siteChangeError.value = error.message || 'Không tải được danh sách chuyển site.'
  } finally {
    if (active && sessionEpoch === adminSessionEpoch && requestToken === siteChangeRequestToken) {
      loadingSiteChanges.value = false
    }
  }
}

/** Nạp đồng thời danh sách site, yêu cầu phê duyệt và yêu cầu chuyển site khi vào console. */
async function loadInitialConsoleData() {
  const sessionEpoch = adminSessionEpoch
  await Promise.all([loadAdminSites(sessionEpoch), refreshApprovals(), refreshSiteChanges()])
}

/** Khôi phục phiên quản trị nếu trình duyệt còn cookie hợp lệ khi mở trang /admin. */
async function initializeAdminSession() {
  checkingSession.value = true
  loginError.value = ''
  try {
    const session = await getAdminSession()
    if (!active) return
    if (session) {
      adminSessionEpoch += 1
      adminUser.value = session
      checkingSession.value = false
      await loadInitialConsoleData()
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

/** Xác thực tài khoản quản trị và nạp ngay dữ liệu site, phê duyệt, chuyển site sau khi đăng nhập. */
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
    adminSessionEpoch += 1
    adminUser.value = {
      authenticated: true,
      username: data?.username || trimmedUsername,
      csrf_token: String(data?.csrf_token || ''),
    }
    await loadInitialConsoleData()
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
    resetAdminConsoleState()
    username.value = ''
    password.value = ''
    activeMainTab.value = 'search'
    approvalSubTab.value = 'pending'
    siteChangeSubTab.value = 'pending'
  } catch (error) {
    if (!active) return
    if (!handleAdminUnauthorized(error)) {
      consoleError.value = error.message || 'Không đăng xuất được phiên quản trị.'
    }
  } finally {
    if (active) loggingOut.value = false
  }
}

/** Chuyển tab chính giữa Tìm kiếm, Phê duyệt và Chuyển site; đồng bộ dữ liệu tương ứng. */
function selectMainTab(tab) {
  activeMainTab.value = tab
  consoleError.value = ''
  if (tab === 'search' && pendingDirectorySwitchWhileInactive) {
    pendingDirectorySwitchWhileInactive = false
    void triggerDirectorySiteReload()
    return
  }
  if (tab === 'approvals') {
    void refreshApprovals()
    return
  }
  if (tab === 'site-changes') {
    void refreshSiteChanges()
  }
}

/** Đổi site tra cứu ở tab Tìm kiếm và nạp lại bộ phận/liên hệ của site mới chọn. */
function selectDirectorySite(siteKey) {
  const normalized = String(siteKey || '').trim()
  if (!normalized || normalized === selectedDirectorySite.value) return
  selectedDirectorySite.value = normalized
  if (activeMainTab.value !== 'search') {
    pendingDirectorySwitchWhileInactive = true
    return
  }
  void triggerDirectorySiteReload()
}

/** Chuyển giữa 2 sub-tab Chờ phê duyệt và Đã phê duyệt, đồng thời đóng xác nhận xóa đang mở. */
function selectApprovalSubTab(subTab) {
  approvalSubTab.value = subTab
  confirmingRejectKey.value = ''
}

/** Chọn bộ lọc site cho tab Phê duyệt và tải lại danh sách theo site đã chọn. */
function selectApprovalSite(siteKey) {
  const normalized = String(siteKey || '').trim()
  if (normalized === selectedApprovalSite.value) return
  selectedApprovalSite.value = normalized
  confirmingRejectKey.value = ''
  void refreshApprovals(true)
}

/** Chuyển giữa 2 sub-tab Chờ chuyển và Đã xử lý ở tab Chuyển site, đồng thời đóng xác nhận đang mở. */
function selectSiteChangeSubTab(subTab) {
  siteChangeSubTab.value = subTab
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
}

/** Phê duyệt một yêu cầu đăng ký theo email + site và chuyển bản ghi sang danh sách Đã phê duyệt. */
async function handleApprove(item) {
  const email = item?.email
  if (!email || isApprovalSubmitting(item)) return
  const targetKey = getApprovalKey(item)
  const sessionEpoch = adminSessionEpoch
  setApprovalSubmitting(item, true)
  approvalError.value = ''
  approvalNotice.value = ''
  if (confirmingRejectKey.value === targetKey) confirmingRejectKey.value = ''
  try {
    const result = await approveAdminRegistration(email, getAdminCsrfToken(), item?.site_key || '')
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (result?.item) {
      /** Thay thế đúng bản ghi vừa được server phê duyệt để chuyển ngay sang sub-tab Đã phê duyệt. */
      function replaceApprovedItem(entry) {
        return getApprovalKey(entry) === targetKey ? result.item : entry
      }
      approvals.value = approvals.value.map(replaceApprovedItem)
    } else {
      await refreshApprovals()
    }
    approvalNotice.value = `Đã phê duyệt tài khoản ${email}.`
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không thể phê duyệt tài khoản này.'
  } finally {
    if (active && sessionEpoch === adminSessionEpoch) setApprovalSubmitting(item, false)
  }
}

/** Mở bước xác nhận xóa/từ chối ngay trên thẻ để tránh bấm nhầm thao tác xóa. */
function requestRejectConfirm(item) {
  confirmingRejectKey.value = getApprovalKey(item)
  approvalError.value = ''
}

/** Đóng bước xác nhận xóa/từ chối khi quản trị viên đổi ý. */
function cancelRejectConfirm() {
  confirmingRejectKey.value = ''
}

/** Gửi lệnh xóa yêu cầu đăng ký khỏi cơ sở dữ liệu theo email + site sau khi đã xác nhận. */
async function handleReject(item) {
  const email = item?.email
  if (!email || isApprovalSubmitting(item)) return
  const targetKey = getApprovalKey(item)
  const sessionEpoch = adminSessionEpoch
  setApprovalSubmitting(item, true)
  approvalError.value = ''
  approvalNotice.value = ''
  try {
    await rejectAdminRegistration(email, getAdminCsrfToken(), item?.site_key || '')
    if (!active || sessionEpoch !== adminSessionEpoch) return
    confirmingRejectKey.value = ''
    /** Loại bỏ bản ghi đã xóa khỏi danh sách hiển thị sau khi backend xác nhận thành công. */
    function keepOtherApprovals(entry) {
      return getApprovalKey(entry) !== targetKey
    }
    approvals.value = approvals.value.filter(keepOtherApprovals)
    approvalNotice.value = `Đã từ chối và xóa yêu cầu của ${email}.`
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (handleAdminUnauthorized(error)) return
    approvalError.value = error.message || 'Không thể từ chối hoặc xóa yêu cầu này.'
  } finally {
    if (active && sessionEpoch === adminSessionEpoch) setApprovalSubmitting(item, false)
  }
}

/** Mở bước xác nhận phê duyệt chuyển hoặc từ chối ngay trên thẻ yêu cầu chuyển site. */
function requestSiteChangeConfirm(requestId, action) {
  confirmingSiteChangeAction.value = { id: requestId, action }
  siteChangeRejectReason.value = ''
  siteChangeError.value = ''
}

/** Đóng hộp xác nhận thao tác chuyển site khi quản trị viên hủy bỏ. */
function cancelSiteChangeConfirm() {
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
}

/** Phê duyệt chuyển site (hoặc thử lại tạo tài khoản đích khi migration_partial) cho người dùng. */
async function handleApproveSiteChange(item) {
  const requestId = item?.id
  if (!requestId || isSiteChangeSubmitting(requestId)) return
  const sessionEpoch = adminSessionEpoch
  setSiteChangeSubmitting(requestId, true)
  siteChangeError.value = ''
  siteChangeNotice.value = ''
  try {
    const result = await approveAdminSiteChange(requestId, getAdminCsrfToken())
    if (!active || sessionEpoch !== adminSessionEpoch) return
    confirmingSiteChangeAction.value = null
    if (result?.item) {
      /** Cập nhật đúng thẻ vừa xử lý thành trạng thái mới để chuyển sang sub-tab Đã xử lý. */
      function replaceUpdatedSiteChange(entry) {
        return entry.id === requestId ? result.item : entry
      }
      siteChanges.value = siteChanges.value.map(replaceUpdatedSiteChange)
    } else {
      await refreshSiteChanges()
    }
    siteChangeNotice.value = `Đã hoàn tất chuyển site cho ${item.email} (${formatSiteRoute(item)}).`
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (handleAdminUnauthorized(error)) return
    confirmingSiteChangeAction.value = null
    siteChangeError.value = error.message || 'Không thể thực hiện chuyển site.'
    // Làm mới lại danh sách để hiển thị ngay trạng thái migration_partial và nút thử lại nếu bước đích vừa lỗi.
    await refreshSiteChanges(true)
  } finally {
    if (active && sessionEpoch === adminSessionEpoch) setSiteChangeSubmitting(requestId, false)
  }
}

/** Từ chối yêu cầu chuyển site đang chờ duyệt và cập nhật bản ghi sang danh sách Đã xử lý. */
async function handleRejectSiteChange(item) {
  const requestId = item?.id
  if (!requestId || isSiteChangeSubmitting(requestId)) return
  const sessionEpoch = adminSessionEpoch
  const reason = siteChangeRejectReason.value.trim()
  setSiteChangeSubmitting(requestId, true)
  siteChangeError.value = ''
  siteChangeNotice.value = ''
  try {
    const result = await rejectAdminSiteChange(requestId, getAdminCsrfToken(), reason)
    if (!active || sessionEpoch !== adminSessionEpoch) return
    confirmingSiteChangeAction.value = null
    siteChangeRejectReason.value = ''
    if (result?.item) {
      /** Cập nhật bản ghi vừa từ chối để chuyển sang sub-tab Đã xử lý. */
      function replaceRejectedSiteChange(entry) {
        return entry.id === requestId ? result.item : entry
      }
      siteChanges.value = siteChanges.value.map(replaceRejectedSiteChange)
    } else {
      await refreshSiteChanges()
    }
    siteChangeNotice.value = `Đã từ chối yêu cầu chuyển site của ${item.email}.`
  } catch (error) {
    if (!active || sessionEpoch !== adminSessionEpoch) return
    if (handleAdminUnauthorized(error)) return
    siteChangeError.value = error.message || 'Không thể từ chối yêu cầu chuyển site này.'
  } finally {
    if (active && sessionEpoch === adminSessionEpoch) setSiteChangeSubmitting(requestId, false)
  }
}

/** Báo cho DirectoryPanel xóa kết quả site cũ và nạp ngay site mới khi vừa chuyển site tra cứu. */
function peekAdminContacts() {
  if (!pendingDirectorySiteReload) return null
  return { contacts: [], notice: '', fresh: false }
}

/** Tải danh bạ quản trị theo site đang chọn và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminContacts(query) {
  hasDirectoryRequestStarted = true
  try {
    return await fetchAdminDirectoryContacts({
      ...query,
      site: query?.site || selectedDirectorySite.value,
    })
  } catch (error) {
    if (active && error?.name !== 'AbortError') handleAdminUnauthorized(error)
    throw error
  }
}

/** Tải danh sách bộ phận quản trị theo site đang chọn và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminDepartments(signal, force) {
  hasDirectoryRequestStarted = true
  try {
    return await fetchAdminDirectoryDepartments({
      signal,
      refresh: force === true,
      site: selectedDirectorySite.value,
    })
  } catch (error) {
    if (active && error?.name !== 'AbortError') handleAdminUnauthorized(error)
    throw error
  }
}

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
  min-height: 58px;
  height: auto;
  padding: 8px 24px;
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
  flex-shrink: 0;
  white-space: nowrap;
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
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  background: #0284c7;
  color: #ffffff;
  font-size: 0.75rem;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
}

.admin-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: nowrap;
  flex-shrink: 0;
}

.admin-user-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 12px;
  border-radius: 999px;
  background: #334155;
  color: #e2e8f0;
  font-size: 0.84rem;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
}

.admin-pill-icon,
.admin-btn-icon,
.admin-tab-icon {
  display: block;
  width: 15px;
  height: 15px;
  flex-shrink: 0;
}

.admin-btn-danger-outline {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 34px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 0.84rem;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  cursor: pointer;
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
  display: block;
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
  justify-content: center;
  line-height: 1;
}

.admin-toggle-eye :deep(.ui-icon) {
  display: block;
  width: 18px;
  height: 18px;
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
.admin-approval-refresh:disabled,
.admin-btn-danger-outline:disabled,
.admin-btn-approve:disabled,
.admin-btn-reject:disabled,
.admin-btn-reject-confirm:disabled,
.admin-btn-retry:disabled,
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
  flex-wrap: wrap;
  gap: 6px;
  padding: 5px;
  border-radius: 12px;
  background: #e2e8f0;
  align-self: flex-start;
  max-width: 100%;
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
  line-height: 1.2;
  white-space: nowrap;
  flex-shrink: 0;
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

.admin-section-header-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 18px;
}

.admin-section-header-row > div:first-child {
  flex: 1 1 320px;
  min-width: 0;
}

.admin-section-header h2 {
  font-size: 1.15rem;
  margin-bottom: 4px;
}

.admin-section-header p {
  font-size: 0.86rem;
  color: #64748b;
}

.admin-site-selector {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.admin-site-selector-label {
  font-size: 0.82rem;
  font-weight: 700;
  color: #475569;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.admin-site-pills,
.admin-site-filter {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px;
  border-radius: 10px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
}

.admin-site-pill,
.admin-site-filter-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 0;
  border-radius: 7px;
  padding: 6px 12px;
  background: transparent;
  color: #475569;
  font-size: 0.82rem;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.admin-site-pill.active,
.admin-site-filter-btn.active {
  background: #ffffff;
  color: #1d4ed8;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.1);
}

.admin-site-digits {
  font-size: 0.74rem;
  font-weight: 500;
  color: #64748b;
}

.admin-site-pill.active .admin-site-digits {
  color: #3b82f6;
}

.admin-directory-wrap {
  display: flex;
  justify-content: center;
}

.admin-directory-wrap :deep(.contacts-col) {
  max-width: 100%;
  flex-basis: 100%;
}

.admin-approval-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 12px;
}

.admin-toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 8px;
  margin-left: auto;
}

.admin-sub-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.admin-approval-refresh {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: 0 0 38px;
  padding: 0;
  border: 1px solid #cbd5e1;
  border-radius: 50%;
  background: #fff;
  color: #475569;
  line-height: 1;
  cursor: pointer;
}

.admin-approval-refresh:hover:not(:disabled) {
  background: #eff6ff;
  color: #1d4ed8;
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
  line-height: 1.2;
  white-space: nowrap;
  flex-shrink: 0;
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
  display: block;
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
  gap: 10px 16px;
}

.approval-identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  flex: 1 1 260px;
  min-width: 0;
  gap: 8px 10px;
}

.approval-identity h3 {
  font-size: 1rem;
  color: #0f172a;
}

.approval-site-badge,
.site-route-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  background: #e0f2fe;
  color: #0369a1;
  font-size: 0.74rem;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
}

.approval-status-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 0.74rem;
  font-weight: 700;
  line-height: 1.2;
  white-space: nowrap;
}

.approval-status-badge.is-pending {
  background: #fef3c7;
  color: #92400e;
}

.approval-status-badge.is-partial {
  background: #ffedd5;
  color: #9a3412;
}

.approval-status-badge.is-approved {
  background: #dcfce7;
  color: #166534;
}

.approval-status-badge.is-rejected {
  background: #fee2e2;
  color: #991b1b;
}

.approval-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
  flex-shrink: 0;
}

.reject-confirm-group,
.site-change-confirm-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 10px;
}

.reject-confirm-group {
  background: #fef2f2;
  border: 1px solid #fecaca;
}

.site-change-confirm-group {
  background: #fff7ed;
  border: 1px solid #fed7aa;
}

.reject-confirm-label {
  font-size: 0.82rem;
  font-weight: 600;
  color: #b91c1c;
  white-space: nowrap;
}

.site-change-confirm-note {
  font-size: 0.82rem;
  font-weight: 600;
  color: #9a3412;
  line-height: 1.35;
}

.admin-inline-reason-input {
  min-width: 210px;
  padding: 6px 10px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 0.82rem;
  color: #0f172a;
  background: #f8fafc;
}

.admin-inline-reason-input:focus {
  outline: none;
  border-color: #2563eb;
  background: #ffffff;
}

.admin-btn-approve,
.admin-btn-reject,
.admin-btn-reject-confirm,
.admin-btn-retry,
.admin-btn-cancel {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 7px 13px;
  border-radius: 8px;
  font-size: 0.84rem;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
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

.admin-btn-retry {
  border: 0;
  background: #ea580c;
  color: #ffffff;
}

.admin-btn-retry:hover:not(:disabled) {
  background: #c2410c;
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

  .admin-header-actions {
    flex-wrap: wrap;
  }

  .admin-main {
    width: calc(100% - 20px);
    margin: 14px auto;
  }

  .admin-section {
    padding: 14px;
  }

  .admin-toolbar-right {
    flex-wrap: wrap;
    margin-left: 0;
  }

  .approval-actions {
    margin-left: 0;
    width: 100%;
  }
}
</style>
