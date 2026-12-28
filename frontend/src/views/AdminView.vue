<template>
  <div class="admin-view">
    <!-- Trạng thái kiểm tra cookie quản trị lúc mới mở /admin -->
    <div v-if="checkingSession" class="admin-login-shell">
      <div class="admin-loading-card" role="status">
        <LoadingIndicator>{{ t('admin.sessionChecking') }}</LoadingIndicator>
      </div>
    </div>

    <!-- Màn hình đăng nhập dành riêng cho tài khoản quản trị -->
    <div v-else-if="!adminUser" class="admin-login-shell">
      <header class="admin-topbar">
        <div class="admin-brand">
          <img src="/app-icon.webp" :alt="t('brand.name')" class="admin-brand-logo" />
          <span class="admin-brand-title">{{ t('brand.name') }}</span>
          <span class="admin-badge">{{ t('admin.badge') }}</span>
        </div>
        <LanguageSelector compact dark />
      </header>

      <main class="admin-login-wrapper">
        <div class="admin-login-card">
          <div class="admin-card-header">
            <h1>{{ t('admin.singleIdTitle') }}</h1>
            <p>{{ t('admin.loginDescription') }}</p>
            <div v-if="loginError" class="admin-alert is-error" role="alert">
              <UiIcon name="warning-outline" class="admin-alert-icon" />
              <span>{{ renderAdminMessage(loginError) }}</span>
            </div>
          </div>
        </div>
      </main>
    </div>

    <!-- Giao diện Bảng điều khiển Quản trị sau khi xác thực thành công -->
    <div v-else class="admin-console-shell">
      <header class="admin-topbar">
        <div class="admin-brand">
          <img src="/app-icon.webp" :alt="t('brand.name')" class="admin-brand-logo" />
          <span class="admin-brand-title">{{ t('brand.name') }}</span>
          <span class="admin-badge">{{ t('admin.badge') }}</span>
        </div>

        <div class="admin-header-actions">
          <div class="admin-user-pill" :title="adminUser.email || adminUser.username">
            <UserAvatar
              class="admin-user-avatar"
              :name="adminDisplayName"
              :email="adminUser.email || adminUser.username"
              size="org"
            />
            <div class="admin-user-details">
              <span class="admin-user-name">{{ adminDisplayName }}</span>
              <span
                v-if="adminUser.department"
                class="admin-user-department"
                :title="adminUser.department"
              >
                {{ adminUser.department }}
              </span>
            </div>
          </div>
          <button
            type="button"
            class="admin-btn-danger-outline"
            :disabled="loggingOut"
            @click="handleLogout"
          >
            <LoadingIndicator v-if="loggingOut" class="admin-btn-icon" />
            <UiIcon v-else name="logout-outline" class="admin-btn-icon" />
            <span>{{ t(loggingOut ? 'admin.logoutPending' : 'common.signOut') }}</span>
          </button>
          <LanguageSelector compact dark />
        </div>
      </header>

      <main class="admin-main">
        <div v-if="consoleError" class="admin-alert is-error" role="alert">
          <UiIcon name="warning-outline" class="admin-alert-icon" />
          <span>{{ renderAdminMessage(consoleError) }}</span>
        </div>

        <!-- Chức năng quản trị và tab quản lý quyền dành cho super admin. -->
        <div class="admin-main-tabs" role="tablist" :aria-label="t('admin.functions')">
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
            <span>{{ t('admin.search') }}</span>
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
            <span>{{ t('admin.approvalsTab') }}</span>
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
            <span>{{ t('admin.siteChangesTab') }}</span>
            <span class="admin-tab-count" :class="{ 'has-pending': pendingSiteChanges.length > 0 }">
              {{ pendingSiteChanges.length }}
            </span>
          </button>
          <button
            id="admin-tab-releases"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'releases' }"
            :aria-selected="activeMainTab === 'releases'"
            aria-controls="admin-releases-panel"
            @click="selectMainTab('releases')"
          >
            <UiIcon name="mobile" class="admin-tab-icon" />
            <span>{{ t('admin.releases.tab') }}</span>
          </button>
          <button
            id="admin-tab-incidents"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'incidents' }"
            :aria-selected="activeMainTab === 'incidents'"
            aria-controls="admin-incidents-panel"
            @click="selectMainTab('incidents')"
          >
            <UiIcon name="warning-outline" class="admin-tab-icon" />
            <span>{{ t('admin.incidents.tab') }}</span>
          </button>
          <button
            id="admin-tab-statistics"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'statistics' }"
            :aria-selected="activeMainTab === 'statistics'"
            aria-controls="admin-statistics-panel"
            @click="selectMainTab('statistics')"
          >
            <UiIcon name="history-outline" class="admin-tab-icon" />
            <span>{{ t('admin.statistics.tab') }}</span>
          </button>
          <button
            v-if="adminUser.role === 'super_admin'"
            id="admin-tab-accounts"
            type="button"
            role="tab"
            class="admin-main-tab"
            :class="{ active: activeMainTab === 'accounts' }"
            :aria-selected="activeMainTab === 'accounts'"
            aria-controls="admin-accounts-panel"
            @click="selectMainTab('accounts')"
          >
            <UiIcon name="lock" class="admin-tab-icon" />
            <span>{{ t('admin.accounts.title') }}</span>
          </button>
        </div>

        <!-- Tab 1: Tra cứu và quản lý người dùng theo site -->
        <section
          v-show="activeMainTab === 'search'"
          class="admin-section admin-directory-section"
          aria-labelledby="admin-tab-search"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>{{ t('admin.directoryTitle') }}</h2>
              <p>{{ t('admin.directoryDescription') }}</p>
            </div>

            <div
              v-if="adminSites.length"
              class="admin-site-selector"
              role="group"
              :aria-label="t('admin.directorySiteSelector')"
            >
              <span class="admin-site-selector-label">{{ t('admin.site') }}</span>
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
                    {{ t('admin.siteExtensionDigits', { count: site.extension_digits }) }}
                  </span>
                </button>
              </div>
              <button
                ref="addUserButton"
                type="button"
                class="admin-user-primary"
                :disabled="userSaving"
                aria-haspopup="dialog"
                @click="openUserForm"
              >
                <UiIcon name="user-plus" />
                {{ t('admin.users.add') }}
              </button>
            </div>
          </div>

          <div v-if="userError && !userDraft" class="admin-alert is-error" role="alert">
            {{ translateError(userError, 'admin.users.failed') }}
          </div>
          <dialog
            ref="userDialog"
            class="admin-user-dialog"
            aria-labelledby="admin-user-dialog-title"
            @cancel.prevent="dismissUserForm"
          >
            <form
              v-if="userDraft"
              class="admin-user-form"
              :aria-busy="userSaving"
              @submit.prevent="submitAdminUser"
            >
              <header class="admin-user-dialog-header">
                <span class="admin-user-emblem"><UiIcon name="user-plus" /></span>
                <h3 id="admin-user-dialog-title">{{ t('admin.users.add') }}</h3>
                <button
                  type="button"
                  class="admin-user-close"
                  :aria-label="t('common.close')"
                  :disabled="userSaving"
                  @click="dismissUserForm"
                >
                  <UiIcon name="close" />
                </button>
              </header>

              <div class="admin-user-fields">
                <fieldset :disabled="userSaving">
                  <label>
                    <span>{{ t('admin.site') }}</span>
                    <select v-model="userDraft.site" required>
                      <option v-for="site in adminSites" :key="site.key" :value="site.key">
                        {{ site.label || site.key }}
                      </option>
                    </select>
                  </label>
                  <label>
                    <span>{{ t('common.email') }}</span>
                    <input
                      v-model.trim="userDraft.email"
                      autofocus
                      required
                      type="email"
                      maxlength="254"
                      autocomplete="off"
                      spellcheck="false"
                    />
                  </label>
                  <label>
                    <span>{{ t('admin.users.lastName') }}</span>
                    <input v-model.trim="userDraft.lastname" required maxlength="128" />
                  </label>
                  <label>
                    <span>{{ t('admin.users.firstName') }}</span>
                    <input v-model.trim="userDraft.firstname" required maxlength="128" />
                  </label>
                  <label>
                    <span>
                      {{ t('admin.users.department') }}
                      <small>{{ t('admin.users.optional') }}</small>
                    </span>
                    <input v-model.trim="userDraft.department" maxlength="256" />
                  </label>
                  <label>
                    <span>
                      {{ t('admin.users.employeeId') }}
                      <small>{{ t('admin.users.optional') }}</small>
                    </span>
                    <input v-model.trim="userDraft.employee_id" maxlength="128" />
                  </label>
                </fieldset>

                <div v-if="userError" class="admin-alert is-error" role="alert">
                  <UiIcon name="warning-outline" class="admin-alert-icon" />
                  {{ translateError(userError, 'admin.users.failed') }}
                </div>
              </div>

              <footer class="admin-user-actions admin-user-dialog-footer">
                <button
                  type="button"
                  class="admin-btn-cancel"
                  :disabled="userSaving"
                  @click="dismissUserForm"
                >
                  {{ t('common.cancel') }}
                </button>
                <button type="submit" class="admin-user-primary" :disabled="userSaving">
                  <LoadingIndicator v-if="userSaving">{{
                    t('admin.users.working')
                  }}</LoadingIndicator>
                  <template v-else><UiIcon name="check" /> {{ t('admin.users.add') }}</template>
                </button>
              </footer>
            </form>
          </dialog>
          <div
            v-if="userToDelete"
            class="admin-user-confirm"
            role="group"
            :aria-label="t('admin.users.remove')"
          >
            <p>{{ t('admin.users.confirmDelete', userToDelete) }}</p>
            <div class="admin-user-actions">
              <button
                type="button"
                class="admin-btn-cancel"
                :disabled="userSaving"
                @click="cancelUserAction"
              >
                {{ t('common.cancel') }}
              </button>
              <button
                type="button"
                class="admin-btn-reject-confirm"
                :disabled="userSaving"
                @click="submitAdminUserDelete"
              >
                <LoadingIndicator v-if="userSaving">{{
                  t('admin.users.working')
                }}</LoadingIndicator>
                <template v-else>{{ t('admin.users.remove') }}</template>
              </button>
            </div>
          </div>

          <div class="admin-directory-wrap">
            <DirectoryPanel
              ref="adminDirectory"
              :active="directoryPanelActive"
              :admin-mode="true"
              :extension-digits="selectedDirectoryExtensionDigits"
              :load-contacts="loadAdminContacts"
              :peek-contacts="peekAdminContacts"
              :load-departments="loadAdminDepartments"
            >
              <template #admin-actions="{ contact }">
                <button
                  v-if="contact.uuid && selectedDirectorySite"
                  type="button"
                  class="admin-btn-reject admin-user-delete"
                  :aria-label="t('admin.users.removeName', { name: contact.name })"
                  :title="t('admin.users.remove')"
                  :disabled="userSaving"
                  @click.stop="askToDeleteUser(contact)"
                >
                  <UiIcon name="trash" />
                </button>
              </template>
            </DirectoryPanel>
          </div>
        </section>

        <!-- Tab 2: Quản lý yêu cầu phê duyệt tài khoản Single ID -->
        <section
          v-show="activeMainTab === 'approvals'"
          class="admin-section admin-approvals-section"
          aria-labelledby="admin-tab-approvals"
        >
          <div class="admin-section-header">
            <h2>{{ t('admin.approvalsTitle') }}</h2>
            <p>
              {{ t('admin.approvalsDescription') }}
            </p>
          </div>

          <div class="admin-approval-toolbar">
            <div class="admin-sub-tabs" role="tablist" :aria-label="t('admin.approvalStatus')">
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: approvalSubTab === 'pending' }"
                :aria-selected="approvalSubTab === 'pending'"
                @click="selectApprovalSubTab('pending')"
              >
                <span>{{ t('admin.approvalPending') }}</span>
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
                <span>{{ t('admin.approvalApproved') }}</span>
                <span v-if="approvalSubTab !== 'rejected'" class="admin-sub-badge is-approved">
                  {{ approvalHistory?.total ?? approvedApprovals.length }}
                </span>
              </button>
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: approvalSubTab === 'rejected' }"
                :aria-selected="approvalSubTab === 'rejected'"
                @click="selectApprovalSubTab('rejected')"
              >
                {{ t('admin.rejectedTab') }}
              </button>
            </div>

            <div class="admin-toolbar-right">
              <div
                v-if="adminSites.length"
                class="admin-site-filter"
                role="group"
                :aria-label="t('admin.approvalSiteFilter')"
              >
                <button
                  type="button"
                  class="admin-site-filter-btn"
                  :class="{ active: selectedApprovalSite === '' }"
                  :aria-pressed="selectedApprovalSite === ''"
                  @click="selectApprovalSite('')"
                >
                  {{ t('admin.allSites') }}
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
                :aria-label="t('admin.refreshApprovals')"
                :title="t('admin.refreshApprovals')"
                :disabled="loadingApprovals || loggingOut"
                @click="refreshApprovals()"
              >
                <LoadingIndicator
                  v-if="loadingApprovals && visibleApprovals.length"
                  class="admin-btn-icon"
                />
                <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
              </button>
            </div>
          </div>

          <AdminHistorySearch
            v-if="activeMainTab === 'approvals' && approvalSubTab !== 'pending'"
            :keyword="approvalHistoryKeyword"
            @search="searchApprovalHistory"
          />
          <div v-if="approvalError" class="admin-alert is-error" role="alert">
            <UiIcon name="warning-outline" class="admin-alert-icon" />
            <span>{{ renderAdminMessage(approvalError) }}</span>
          </div>

          <div
            v-if="loadingApprovals && !visibleApprovals.length"
            class="admin-empty-box"
            role="status"
          >
            <LoadingIndicator>{{ t('admin.approvalsLoading') }}</LoadingIndicator>
          </div>

          <div v-else-if="!visibleApprovals.length" class="admin-empty-box">
            {{
              t(
                approvalSubTab === 'pending'
                  ? 'admin.noPendingApprovals'
                  : approvalHistoryKeyword
                    ? 'admin.historyNoMatches'
                    : approvalSubTab === 'rejected'
                      ? 'admin.noRejectedApprovals'
                      : 'admin.noApprovedAccounts',
              )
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
                  <span class="approval-status-badge" :class="getApprovalStatusClass(item)">
                    {{ getApprovalStatusLabel(item) }}
                  </span>
                </div>

                <div v-if="isPendingApproval(item)" class="approval-actions">
                  <button
                    type="button"
                    class="admin-btn-approve"
                    :disabled="isApprovalSubmitting(item)"
                    @click="handleApprove(item)"
                  >
                    <LoadingIndicator v-if="isApprovalSubmitting(item)">{{
                      t('admin.working')
                    }}</LoadingIndicator>
                    <template v-else>{{ t('admin.approveAction') }}</template>
                  </button>

                  <template v-if="confirmingRejectKey !== getApprovalKey(item)">
                    <button
                      type="button"
                      class="admin-btn-reject"
                      :disabled="isApprovalSubmitting(item)"
                      @click="requestRejectConfirm(item)"
                    >
                      {{ t('admin.rejectApprovalAction') }}
                    </button>
                  </template>
                  <div v-else class="reject-confirm-group">
                    <span class="reject-confirm-label">{{
                      t('admin.confirmRejectApprovalQuestion')
                    }}</span>
                    <button
                      type="button"
                      class="admin-btn-reject-confirm"
                      :disabled="isApprovalSubmitting(item)"
                      @click="handleReject(item)"
                    >
                      {{ t('admin.rejectApprovalAction') }}
                    </button>
                    <button
                      type="button"
                      class="admin-btn-cancel"
                      :disabled="isApprovalSubmitting(item)"
                      @click="cancelRejectConfirm"
                    >
                      {{ t('common.cancel') }}
                    </button>
                  </div>
                </div>
              </div>

              <dl class="approval-meta">
                <div class="approval-meta-item">
                  <dt>{{ t('common.email') }}</dt>
                  <dd>{{ item.email }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.department') }}</dt>
                  <dd>{{ item.department || t('admin.noData') }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.employeeId') }}</dt>
                  <dd>{{ item.employee_id || t('admin.noData') }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.createdAt') }}</dt>
                  <dd>{{ formatTimestamp(item.created_at) }}</dd>
                </div>
                <div v-if="!item.rejected" class="approval-meta-item">
                  <dt>{{ t('admin.updatedAt') }}</dt>
                  <dd>{{ formatTimestamp(item.updated_at) }}</dd>
                </div>
                <div v-if="item.approved" class="approval-meta-item">
                  <dt>{{ t('admin.approvedBy') }}</dt>
                  <dd>{{ item.approved_by || '---' }}</dd>
                </div>
                <div v-if="item.approved" class="approval-meta-item">
                  <dt>{{ t('admin.approvedAt') }}</dt>
                  <dd>{{ formatTimestamp(item.approved_at) }}</dd>
                </div>
                <div v-if="item.rejected" class="approval-meta-item">
                  <dt>{{ t('admin.reviewedBy') }}</dt>
                  <dd>{{ item.rejected_by || '---' }}</dd>
                </div>
                <div v-if="item.rejected" class="approval-meta-item">
                  <dt>{{ t('admin.reviewedAt') }}</dt>
                  <dd>{{ formatTimestamp(item.rejected_at) }}</dd>
                </div>
              </dl>
            </article>
          </div>
          <AdminHistoryPager
            v-if="approvalSubTab !== 'pending'"
            :history="approvalHistory"
            :loading="loadingApprovals"
            @change-page="loadApprovalHistoryPage"
          />
        </section>

        <!-- Tab 3: Quản lý yêu cầu chuyển site của người dùng -->
        <section
          v-show="activeMainTab === 'site-changes'"
          class="admin-section admin-site-changes-section"
          aria-labelledby="admin-tab-site-changes"
        >
          <div class="admin-section-header">
            <h2>{{ t('admin.siteChangesTitle') }}</h2>
            <p>
              {{ t('admin.siteChangesDescription') }}
            </p>
          </div>

          <div class="admin-approval-toolbar">
            <div class="admin-sub-tabs" role="tablist" :aria-label="t('admin.siteChangeStatus')">
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: siteChangeSubTab === 'pending' }"
                :aria-selected="siteChangeSubTab === 'pending'"
                @click="selectSiteChangeSubTab('pending')"
              >
                <span>{{ t('admin.siteChangesPendingTab') }}</span>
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
                <span>{{ t('admin.siteChangesProcessedTab') }}</span>
                <span v-if="siteChangeSubTab !== 'rejected'" class="admin-sub-badge is-approved">
                  {{ siteChangeHistory?.total ?? processedSiteChanges.length }}
                </span>
              </button>
              <button
                type="button"
                role="tab"
                class="admin-sub-tab"
                :class="{ active: siteChangeSubTab === 'rejected' }"
                :aria-selected="siteChangeSubTab === 'rejected'"
                @click="selectSiteChangeSubTab('rejected')"
              >
                {{ t('admin.rejectedTab') }}
              </button>
            </div>

            <div class="admin-toolbar-right">
              <button
                type="button"
                class="admin-approval-refresh"
                :aria-label="t('admin.refreshSiteChanges')"
                :title="t('admin.refreshSiteChanges')"
                :disabled="loadingSiteChanges || loggingOut"
                @click="refreshSiteChanges()"
              >
                <LoadingIndicator
                  v-if="loadingSiteChanges && visibleSiteChanges.length"
                  class="admin-btn-icon"
                />
                <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
              </button>
            </div>
          </div>

          <AdminHistorySearch
            v-if="activeMainTab === 'site-changes' && siteChangeSubTab !== 'pending'"
            :keyword="siteChangeHistoryKeyword"
            @search="searchSiteChangeHistory"
          />
          <div v-if="siteChangeError" class="admin-alert is-error" role="alert">
            <UiIcon name="warning-outline" class="admin-alert-icon" />
            <span>{{ renderAdminMessage(siteChangeError) }}</span>
          </div>

          <div
            v-if="loadingSiteChanges && !visibleSiteChanges.length"
            class="admin-empty-box"
            role="status"
          >
            <LoadingIndicator>{{ t('admin.siteChangesLoading') }}</LoadingIndicator>
          </div>

          <div v-else-if="!visibleSiteChanges.length" class="admin-empty-box">
            {{
              t(
                siteChangeSubTab === 'pending'
                  ? 'admin.noPendingSiteChanges'
                  : siteChangeHistoryKeyword
                    ? 'admin.historyNoMatches'
                    : siteChangeSubTab === 'rejected'
                      ? 'admin.noRejectedSiteChanges'
                      : 'admin.noProcessedSiteChanges',
              )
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
                        {{ t('admin.approveSiteChange') }}
                      </button>
                      <button
                        type="button"
                        class="admin-btn-reject"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="requestSiteChangeConfirm(item.id, 'reject')"
                      >
                        {{ t('admin.rejectSiteChange') }}
                      </button>
                    </template>

                    <div
                      v-else-if="confirmingSiteChangeAction?.action === 'approve'"
                      class="site-change-confirm-group"
                    >
                      <span class="site-change-confirm-note">
                        {{
                          t('admin.siteChangeWarning', {
                            fromSite: getFromSiteLabel(item),
                            toSite: getToSiteLabel(item),
                          })
                        }}
                      </span>
                      <button
                        type="button"
                        class="admin-btn-approve"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="handleApproveSiteChange(item)"
                      >
                        <LoadingIndicator v-if="isSiteChangeSubmitting(item.id)">{{
                          t('admin.siteChangeSubmitting')
                        }}</LoadingIndicator>
                        <template v-else>{{ t('admin.confirmSiteChange') }}</template>
                      </button>
                      <button
                        type="button"
                        class="admin-btn-cancel"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="cancelSiteChangeConfirm"
                      >
                        {{ t('common.cancel') }}
                      </button>
                    </div>

                    <div v-else class="site-change-confirm-group">
                      <input
                        v-model="siteChangeRejectReason"
                        type="text"
                        class="admin-inline-reason-input"
                        maxlength="500"
                        :placeholder="t('admin.rejectReasonPlaceholder')"
                        :aria-label="t('admin.rejectReasonLabel')"
                        :disabled="isSiteChangeSubmitting(item.id)"
                      />
                      <button
                        type="button"
                        class="admin-btn-reject-confirm"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="handleRejectSiteChange(item)"
                      >
                        <LoadingIndicator v-if="isSiteChangeSubmitting(item.id)">{{
                          t('admin.working')
                        }}</LoadingIndicator>
                        <template v-else>{{ t('admin.confirmReject') }}</template>
                      </button>
                      <button
                        type="button"
                        class="admin-btn-cancel"
                        :disabled="isSiteChangeSubmitting(item.id)"
                        @click="cancelSiteChangeConfirm"
                      >
                        {{ t('common.cancel') }}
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
                    <LoadingIndicator v-if="isSiteChangeSubmitting(item.id)">{{
                      t('admin.retrySiteChangePending')
                    }}</LoadingIndicator>
                    <template v-else>{{ t('admin.retrySiteChange') }}</template>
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
                  {{ formatSiteChangeFailure(item.error_detail) }}
                </span>
              </div>

              <dl class="approval-meta">
                <div class="approval-meta-item">
                  <dt>{{ t('common.email') }}</dt>
                  <dd>{{ item.email }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.department') }}</dt>
                  <dd>{{ item.department || t('admin.noData') }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.employeeId') }}</dt>
                  <dd>{{ item.employee_id || t('admin.noData') }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.siteChangeRoute') }}</dt>
                  <dd>{{ formatSiteRoute(item) }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.reason') }}</dt>
                  <dd>{{ item.reason || t('admin.noReason') }}</dd>
                </div>
                <div class="approval-meta-item">
                  <dt>{{ t('admin.sentAt') }}</dt>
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
                  <dt>{{ t('admin.reviewedBy') }}</dt>
                  <dd>{{ item.reviewed_by || '---' }}</dd>
                </div>
                <div
                  v-if="
                    item.reviewed_at || item.status === 'approved' || item.status === 'rejected'
                  "
                  class="approval-meta-item"
                >
                  <dt>{{ t('admin.reviewedAt') }}</dt>
                  <dd>{{ formatTimestamp(item.reviewed_at || item.updated_at) }}</dd>
                </div>
                <div
                  v-if="item.status === 'rejected' && item.error_detail"
                  class="approval-meta-item"
                >
                  <dt>{{ t('admin.rejectNote') }}</dt>
                  <dd>{{ item.error_detail }}</dd>
                </div>
              </dl>
            </article>
          </div>
          <AdminHistoryPager
            v-if="siteChangeSubTab !== 'pending'"
            :history="siteChangeHistory"
            :loading="loadingSiteChanges"
            @change-page="loadSiteChangeHistoryPage"
          />
        </section>

        <!-- Tab 4: Quản lý phiên bản ứng dụng Android và API tự động cập nhật -->
        <section
          v-if="activeMainTab === 'releases'"
          id="admin-releases-panel"
          class="admin-section"
          role="tabpanel"
          aria-labelledby="admin-tab-releases"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>{{ t('admin.releases.title') }}</h2>
              <p>{{ t('admin.releases.description') }}</p>
            </div>
            <button
              type="button"
              class="admin-approval-refresh"
              :title="t('admin.releases.refresh')"
              :aria-label="t('admin.releases.refresh')"
              :disabled="loadingReleases || uploadingRelease || Boolean(deletingReleaseId)"
              @click="loadAdminReleases(true)"
            >
              <LoadingIndicator
                v-if="loadingReleases && releaseHistory.length"
                class="admin-btn-icon"
              />
              <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
            </button>
          </div>

          <div v-if="releasesError" class="admin-alert is-error" role="alert">
            <UiIcon name="warning-outline" class="admin-alert-icon" />
            <span>{{ renderReleaseMessage(releasesError) }}</span>
          </div>

          <AdminReleasesPanel
            :api-endpoint="releasesApiEndpoint"
            :latest="latestRelease"
            :history="releaseHistory"
            :check-update-payload="checkUpdatePayload"
            :preview-error="renderedPreviewError"
            :loading="loadingReleases"
            :uploading="uploadingRelease"
            :upload-progress="uploadProgress"
            :upload-error="renderReleaseMessage(uploadError)"
            :deleting-id="deletingReleaseId"
            :copied="copiedApiUrl"
            :copy-error="renderReleaseMessage(copyError)"
            :reset-key="releaseFormResetKey"
            :format-timestamp="formatTimestamp"
            @upload="handleUploadRelease"
            @delete="handleDeleteRelease"
            @copy="handleCopyReleaseEndpoint"
          />
        </section>

        <section
          v-if="activeMainTab === 'incidents'"
          id="admin-incidents-panel"
          class="admin-section"
          role="tabpanel"
          aria-labelledby="admin-tab-incidents"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>{{ t('admin.incidents.tab') }}</h2>
              <p>{{ t('admin.incidents.description') }}</p>
            </div>
            <button
              type="button"
              class="admin-approval-refresh"
              :title="t('admin.incidents.refresh')"
              :aria-label="t('admin.incidents.refresh')"
              :disabled="loadingIncidents"
              @click="reloadAdminIncidents"
            >
              <LoadingIndicator v-if="loadingIncidents && incidentHistory" class="admin-btn-icon" />
              <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
            </button>
          </div>
          <AdminIncidentsPanel
            :filters="incidentFilters"
            :sites="adminSites"
            :items="incidents"
            :history="incidentHistory"
            :loading="loadingIncidents"
            :error="
              incidentError ? translateError(incidentError, 'admin.incidents.loadFailed') : ''
            "
            @apply="applyIncidentFilters"
            @change-page="loadAdminIncidents"
            @open-site-changes="selectMainTab('site-changes')"
          />
        </section>

        <section
          v-if="activeMainTab === 'statistics'"
          id="admin-statistics-panel"
          class="admin-section"
          role="tabpanel"
          aria-labelledby="admin-tab-statistics"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>{{ t('admin.statistics.tab') }}</h2>
            </div>
            <button
              type="button"
              class="admin-approval-refresh"
              :title="t('admin.statistics.refresh')"
              :aria-label="t('admin.statistics.refresh')"
              :disabled="loadingDailyStatistics"
              :aria-busy="loadingDailyStatistics"
              @click="refreshStatistics"
            >
              <LoadingIndicator v-if="loadingDailyStatistics" class="admin-btn-icon" />
              <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
            </button>
          </div>
          <AdminStatisticsPanel
            :sites="adminSites"
            :site="statisticsSite"
            :range="statisticsRange"
            :daily="dailyStatistics"
            :presence="statisticsPresence"
            :loading-daily="loadingDailyStatistics"
            :loading-presence="loadingStatisticsPresence"
            :daily-error="dailyStatisticsError"
            :presence-error="statisticsPresenceError"
            :copying="copyingStatistics"
            :copy-error="statisticsCopyError"
            @site="selectStatisticsSite"
            @apply-range="applyStatisticsRange"
            @copy="handleCopyStatistics"
          >
            <template #refresh-presence>
              <button
                type="button"
                class="admin-approval-refresh"
                :title="t('admin.statistics.refreshPresence')"
                :aria-label="t('admin.statistics.refreshPresence')"
                :disabled="loadingStatisticsPresence"
                :aria-busy="loadingStatisticsPresence"
                @click="refreshStatisticsPresence"
              >
                <LoadingIndicator v-if="loadingStatisticsPresence" class="admin-btn-icon" />
                <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
              </button>
            </template>
          </AdminStatisticsPanel>
        </section>

        <section
          v-if="activeMainTab === 'accounts' && adminUser.role === 'super_admin'"
          id="admin-accounts-panel"
          class="admin-section"
          role="tabpanel"
          aria-labelledby="admin-tab-accounts"
        >
          <div class="admin-section-header admin-section-header-row">
            <div>
              <h2>{{ t('admin.accounts.title') }}</h2>
              <p>{{ t('admin.accounts.description') }}</p>
            </div>
            <button
              type="button"
              class="admin-approval-refresh"
              :title="t('admin.accounts.refresh')"
              :aria-label="t('admin.accounts.refresh')"
              :disabled="adminAccountsBusy"
              @click="loadAdminAccounts"
            >
              <LoadingIndicator
                v-if="adminAccountsBusy && adminAccounts.length"
                class="admin-btn-icon"
              />
              <UiIcon v-else name="refresh-arrow" class="admin-btn-icon" />
            </button>
          </div>
          <div v-if="adminAccountsError" class="admin-alert is-error" role="alert">
            {{ renderAdminMessage(adminAccountsError) }}
          </div>
          <AdminAccountsPanel
            v-model:email="adminAccountEmail"
            v-model:role="adminAccountRole"
            :items="adminAccounts"
            :busy="adminAccountsBusy"
            :current-email="adminUser.email || adminUser.username"
            @add="handleCreateAdminAccount"
            @delete="handleDeleteAdminAccount"
          />
        </section>
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import '@/assets/shell-theme.css'
import AdminAccountsPanel from '@/components/common/AdminAccountsPanel.vue'
import AdminHistoryPager from '@/components/common/AdminHistoryPager.vue'
import AdminHistorySearch from '@/components/common/AdminHistorySearch.vue'
import AdminIncidentsPanel from '@/components/common/AdminIncidentsPanel.vue'
import AdminReleasesPanel from '@/components/common/AdminReleasesPanel.vue'
import AdminStatisticsPanel from '@/components/common/AdminStatisticsPanel.vue'
import LanguageSelector from '@/components/common/LanguageSelector.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import UserAvatar from '@/components/common/UserAvatar.vue'
import DirectoryPanel from '@/components/contacts/DirectoryPanel.vue'
import { useAdminStatistics } from '@/composables/useAdminStatistics.js'
import { i18n, languageTag, t, translateError } from '@/i18n/index.js'
import {
  approveAdminRegistration,
  approveAdminSiteChange,
  createAdminAccount,
  createAdminUser,
  deleteAdminAccount,
  deleteAdminRelease,
  deleteAdminUser,
  fetchAdminAccounts,
  fetchAdminApprovals,
  fetchAdminDirectoryContacts,
  fetchAdminDirectoryDepartments,
  fetchAdminIncidents,
  fetchAdminReleases,
  fetchAdminSiteChanges,
  fetchAdminSites,
  getAdminSession,
  logoutAdmin,
  rejectAdminRegistration,
  rejectAdminSiteChange,
  startAdminSingleId,
  uploadAdminRelease,
} from '@/services/auth/adminApi.js'
import { fetchLatestAppRelease } from '@/services/data/releaseService.js'
import { logger } from '@/services/common/loggerService.js'

const SITE_CHANGE_STATUS_KEYS = {
  pending: 'admin.siteChangeStatusPending',
  migration_partial: 'admin.siteChangeStatusPartial',
  approved: 'admin.siteChangeStatusApproved',
  rejected: 'admin.rejectSiteChange',
}

const SITE_CHANGE_STATUS_CLASSES = {
  pending: 'is-pending',
  migration_partial: 'is-partial',
  approved: 'is-approved',
  rejected: 'is-rejected',
}

// ==================== Trạng thái dùng chung, phiên quản trị và điều hướng ====================

const checkingSession = ref(true)
const adminUser = ref(null)

/** Lấy tên từ Single ID và dùng email cho phiên cũ chưa lưu hồ sơ hiển thị. */
const adminDisplayName = computed(function readAdminDisplayName() {
  return adminUser.value?.name || adminUser.value?.email || adminUser.value?.username || ''
})

const loggingOut = ref(false)
const loginError = ref(null)
const consoleError = ref(null)
const activeMainTab = ref('search')

/** Chỉ tải tab Thống kê trong phiên đã qua xác thực Admin. */
function isStatisticsTabActive() {
  return Boolean(adminUser.value && activeMainTab.value === 'statistics')
}

const {
  site: statisticsSite,
  range: statisticsRange,
  daily: dailyStatistics,
  presence: statisticsPresence,
  loadingDaily: loadingDailyStatistics,
  loadingPresence: loadingStatisticsPresence,
  dailyError: dailyStatisticsError,
  presenceError: statisticsPresenceError,
  copying: copyingStatistics,
  copyError: statisticsCopyError,
  refreshDaily: refreshStatistics,
  refreshPresence: refreshStatisticsPresence,
  selectSite: selectStatisticsSite,
  applyRange: applyStatisticsRange,
  copyReport: copyStatistics,
} = useAdminStatistics(isStatisticsTabActive, handleAdminUnauthorized)

/** Chỉ hiện toast sau khi trình duyệt xác nhận đã sao chép đúng báo cáo của phiên Admin. */
async function handleCopyStatistics() {
  const sessionEpoch = adminSessionEpoch
  if ((await copyStatistics()) && isCurrentAdminSession(sessionEpoch)) {
    showAdminSuccess('admin.statistics.copySuccess')
  }
}

const adminSites = ref([])
const selectedDirectorySite = ref('')
const directorySiteRefreshing = ref(false)
const adminDirectory = ref(null)
const addUserButton = ref(null)
const userDialog = ref(null)
const userDraft = ref(null)
const userToDelete = ref(null)
const userSaving = ref(false)
const userError = ref(null)

const approvalSubTab = ref('pending')
const selectedApprovalSite = ref('')
const approvals = ref([])
const approvalHistory = ref(null)
const approvalHistoryKeyword = ref('')
const loadingApprovals = ref(false)
const approvalError = ref(null)
const pendingApprovalKeys = ref({})
const confirmingRejectKey = ref('')

const siteChangeSubTab = ref('pending')
const siteChanges = ref([])
const siteChangeHistory = ref(null)
const siteChangeHistoryKeyword = ref('')
const loadingSiteChanges = ref(false)
const siteChangeError = ref(null)
const pendingSiteChangeIds = ref({})
const confirmingSiteChangeAction = ref(null)
const siteChangeRejectReason = ref('')

const DEFAULT_INCIDENT_FILTERS = { days: 7, site: '', category: '', q: '' }
const incidentFilters = ref({ ...DEFAULT_INCIDENT_FILTERS })
const incidents = ref([])
const incidentHistory = ref(null)
const loadingIncidents = ref(false)
const incidentError = ref(null)

const adminAccounts = ref([])
const adminAccountsBusy = ref(false)
const adminAccountsError = ref(null)
const adminAccountEmail = ref('')
const adminAccountRole = ref('admin')

const releasesApiEndpoint = ref('')
const latestRelease = ref(null)
const releaseHistory = ref([])
const checkUpdatePayload = ref(null)
const releasesPreviewError = ref(null)
const loadingReleases = ref(false)
const releasesError = ref(null)
const uploadingRelease = ref(false)
const uploadProgress = ref(0)
const uploadError = ref(null)
const deletingReleaseId = ref('')
const copiedApiUrl = ref(false)
const copyError = ref(null)
const releaseFormResetKey = ref(0)

let active = true
let adminSessionEpoch = 0
let approvalRequestToken = 0
let siteChangeRequestToken = 0
let directorySwitchToken = 0
let releasesRequestToken = 0
let releasesAbortController = null
let incidentsAbortController = null
let uploadAbortController = null
let copyResetTimer = null
let pendingDirectorySiteReload = false
let hasDirectoryRequestStarted = false
let redirectingToAdminSso = false

/** Kiểm tra component còn mount và vẫn ở đúng thế hệ phiên quản trị đã gửi request. */
function isCurrentAdminSession(sessionEpoch) {
  return active && sessionEpoch === adminSessionEpoch
}

/** Lấy CSRF token hiện tại của phiên quản trị để truyền xuống các thao tác ghi. */
function getAdminCsrfToken() {
  return String(adminUser.value?.csrf_token || '')
}

/** Dịch lỗi hoặc thông báo lúc hiển thị để nội dung đang mở cập nhật theo ngôn ngữ. */
function renderAdminMessage({ key, params, error }) {
  return error ? translateError(error, key) : t(key, params)
}

/** Định dạng mốc thời gian ISO từ backend để hiển thị dễ đọc trong bảng quản trị. */
function formatTimestamp(value) {
  const raw = String(value || '').trim()
  if (!raw) return '---'
  const parsed = Date.parse(raw)
  if (Number.isNaN(parsed)) return raw
  return new Intl.DateTimeFormat(languageTag.value, {
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(new Date(parsed))
}

/** Xác định loại lỗi đăng nhập để phân biệt lỗi kết nối mạng với lỗi xác thực Single ID. */
function formatAdminLoginError(error) {
  const message = String(error?.message || '')
  if (error?.name === 'TypeError' || /failed to fetch|network/i.test(message)) {
    return { key: 'admin.networkFailed' }
  }
  return { error, key: 'admin.loginFailed' }
}

/** Xóa toàn bộ dữ liệu nhạy cảm và trạng thái tạm thời của bảng điều khiển quản trị. */
function resetAdminConsoleState() {
  adminSessionEpoch += 1
  activeMainTab.value = 'search'
  cancelIncidentRequest()
  incidentFilters.value = { ...DEFAULT_INCIDENT_FILTERS }
  incidents.value = []
  incidentHistory.value = null
  incidentError.value = null
  adminAccounts.value = []
  adminAccountsBusy.value = false
  adminAccountsError.value = null
  adminAccountEmail.value = ''
  adminAccountRole.value = 'admin'
  releasesRequestToken += 1
  releasesAbortController?.abort()
  releasesAbortController = null
  uploadAbortController?.abort()
  uploadAbortController = null
  clearCopyResetTimer()
  releasesApiEndpoint.value = ''
  latestRelease.value = null
  releaseHistory.value = []
  checkUpdatePayload.value = null
  releasesPreviewError.value = null
  loadingReleases.value = false
  releasesError.value = null
  uploadingRelease.value = false
  uploadProgress.value = 0
  uploadError.value = null
  deletingReleaseId.value = ''
  copiedApiUrl.value = false
  copyError.value = null
  cancelUserAction()
  userSaving.value = false
  approvalRequestToken += 1
  siteChangeRequestToken += 1
  directorySwitchToken += 1
  pendingDirectorySiteReload = false
  hasDirectoryRequestStarted = false
  directorySiteRefreshing.value = false
  loadingApprovals.value = false
  loadingSiteChanges.value = false
  adminUser.value = null
  adminSites.value = []
  selectedDirectorySite.value = ''
  selectedApprovalSite.value = ''
  approvals.value = []
  approvalHistory.value = null
  approvalHistoryKeyword.value = ''
  approvalError.value = null
  confirmingRejectKey.value = ''
  pendingApprovalKeys.value = {}
  siteChanges.value = []
  siteChangeHistory.value = null
  siteChangeHistoryKeyword.value = ''
  siteChangeError.value = null
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
  pendingSiteChangeIds.value = {}
  consoleError.value = null
}

/** Bật trạng thái chờ và chuyển hướng sang Single ID một lần khi phiên quản trị cần xác thực lại. */
function redirectToAdminSingleId(reasonMessage) {
  checkingSession.value = true
  // Khóa chuyển hướng một lần để nhiều request song song cùng lỗi 401 không kích hoạt chuyển trang lặp lại.
  if (redirectingToAdminSso) return
  redirectingToAdminSso = true
  logger.info('AUTH', reasonMessage)
  startAdminSingleId()
}

/** Chuyển giao diện về trạng thái chưa xác thực hoặc tự điều hướng sang Single ID khi phiên hết hạn. */
function handleAdminUnauthorized(error) {
  if (error?.status !== 401 && error?.code !== 'ADMIN_ACCESS_DENIED') return false
  const requiresSingleId = error?.status === 401 && error?.code === 'ADMIN_SINGLE_ID_REQUIRED'
  const hasCallbackError = Boolean(new URLSearchParams(window.location.search).get('error'))
  resetAdminConsoleState()
  // Tự chuyển sang SSO khi phiên hết hạn giữa lúc thao tác để không dừng ở thẻ không có nút đăng nhập; dừng lại nếu không có quyền hoặc đang ở callback ?error=.
  if (requiresSingleId && !hasCallbackError) {
    redirectToAdminSingleId('Phiên Admin đã hết hạn giữa lúc thao tác, chuyển hướng sang SSO.')
    return true
  }
  loginError.value = { error, key: 'admin.sessionExpired' }
  return true
}

/** Khôi phục phiên quản trị nếu trình duyệt còn cookie hợp lệ; nếu chưa đăng nhập tự chuyển sang Single ID. */
async function initializeAdminSession() {
  let redirectingToSingleId = false
  checkingSession.value = true
  loginError.value = null
  redirectingToAdminSso = false
  // Callback lỗi phải dừng ở thông báo từ chối truy cập, không tự bật lại OIDC rồi lặp chuyển hướng.
  const callbackError = new URLSearchParams(window.location.search).get('error')
  if (callbackError) {
    logger.warn('AUTH', `Admin callback nhận mã lỗi từ IdP: ${String(callbackError)}`)
    loginError.value = { error: { code: callbackError }, key: 'admin.loginFailed' }
    checkingSession.value = false
    return
  }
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
    if (error?.code === 'ADMIN_SINGLE_ID_REQUIRED') {
      redirectingToSingleId = true
      redirectToAdminSingleId('Phiên Admin chưa đăng nhập Single ID, chuyển hướng sang SSO.')
      return
    }
    logger.error('AUTH', 'Khởi tạo phiên trang quản trị thất bại:', error)
    loginError.value = formatAdminLoginError(error)
  } finally {
    // Giữ màn hình chờ cho tới khi trình duyệt chuyển trang, tránh nháy màn hình đăng nhập.
    if (active && !redirectingToSingleId) checkingSession.value = false
  }
}

/** Nạp đồng thời danh sách site, yêu cầu phê duyệt và yêu cầu chuyển site khi vào console. */
async function loadInitialConsoleData() {
  const sessionEpoch = adminSessionEpoch
  await Promise.all([loadAdminSites(sessionEpoch), refreshApprovals(), refreshSiteChanges()])
}

/** Đăng xuất phiên quản trị và xóa toàn bộ state nhạy cảm khỏi bộ nhớ trang. */
async function handleLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  consoleError.value = null
  try {
    await logoutAdmin()
    if (!active) return
    resetAdminConsoleState()
    activeMainTab.value = 'search'
    approvalSubTab.value = 'pending'
    siteChangeSubTab.value = 'pending'
  } catch (error) {
    if (!active) return
    if (!handleAdminUnauthorized(error)) {
      logger.error('AUTH', 'Đăng xuất trang quản trị thất bại:', error)
      consoleError.value = { error, key: 'admin.logoutFailed' }
    }
  } finally {
    if (active) loggingOut.value = false
  }
}

/** Chuyển tab chính và tải đúng dữ liệu của chức năng vừa được mở. */
function selectMainTab(tab) {
  if (activeMainTab.value === 'incidents' && tab !== 'incidents') cancelIncidentRequest()
  activeMainTab.value = tab
  consoleError.value = null
  if (tab === 'approvals') {
    void refreshApprovals()
    return
  }
  if (tab === 'site-changes') {
    void refreshSiteChanges()
  } else if (tab === 'releases') {
    void loadAdminReleases()
  } else if (tab === 'incidents') {
    void reloadAdminIncidents()
  } else if (tab === 'accounts') {
    void loadAdminAccounts()
  }
}

/** Đánh dấu view đã unmount và hủy mọi request, timer đang chạy ở tab quản trị. */
function cleanupAdminView() {
  active = false
  cancelIncidentRequest()
  releasesAbortController?.abort()
  releasesAbortController = null
  uploadAbortController?.abort()
  uploadAbortController = null
  clearCopyResetTimer()
}

/** Hủy request khi bộ lọc, tab hoặc phiên thay đổi để kết quả cũ không ghi đè danh sách. */
function cancelIncidentRequest() {
  incidentsAbortController?.abort()
  incidentsAbortController = null
  loadingIncidents.value = false
}

/** Áp dụng bộ lọc nhận từ form và bắt đầu lại từ trang đầu. */
function applyIncidentFilters(filters) {
  incidentFilters.value = filters
  void loadAdminIncidents(1)
}

/** Làm mới trang đang xem mà vẫn giữ thời gian và bộ lọc đã áp dụng. */
function reloadAdminIncidents() {
  return loadAdminIncidents(incidentHistory.value?.page || 1)
}

/** Nạp danh sách đã phân trang và chỉ áp dụng phản hồi thuộc request và phiên Admin hiện tại. */
async function loadAdminIncidents(page) {
  cancelIncidentRequest()
  const controller = new AbortController()
  const sessionEpoch = adminSessionEpoch
  incidentsAbortController = controller
  loadingIncidents.value = true
  incidentError.value = null
  try {
    const result = await fetchAdminIncidents({ ...incidentFilters.value, page }, controller.signal)
    // Không áp dụng dữ liệu khi người dùng đã đổi bộ lọc, đóng tab hoặc mất quyền quản trị.
    if (controller.signal.aborted || !isCurrentAdminSession(sessionEpoch)) return
    incidents.value = result.items || []
    incidentHistory.value = {
      page: result.history_page,
      pages: result.history_pages,
      total: result.history_total,
    }
  } catch (error) {
    if (controller.signal.aborted || !isCurrentAdminSession(sessionEpoch)) return
    if (!handleAdminUnauthorized(error)) incidentError.value = error
  } finally {
    if (incidentsAbortController === controller) {
      incidentsAbortController = null
      loadingIncidents.value = false
    }
  }
}

// ==================== Cấu hình Site & Helper vòng đời request dùng chung ====================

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

/** Tải danh sách site Wazo từ backend; tự chọn site mặc định khi chưa chọn site tra cứu. */
async function loadAdminSites(sessionEpoch = adminSessionEpoch) {
  try {
    const data = await fetchAdminSites()
    // Bỏ qua phản hồi đến muộn sau khi phiên quản trị đã đăng xuất hoặc đổi sang phiên mới.
    if (!isCurrentAdminSession(sessionEpoch)) return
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
    if (!isCurrentAdminSession(sessionEpoch)) return
    if (handleAdminUnauthorized(error)) return
    logger.error('API', 'Tải danh sách site quản trị thất bại:', error)
    consoleError.value = { error, key: 'admin.sitesLoadFailed' }
  }
}

/** Điều phối tải danh sách có kiểm tra trùng lượt gọi, thế hệ phiên, mã lượt mới nhất và lỗi 401. */
async function runAdminListFetch({
  loadingRef,
  errorRef,
  errorKey,
  force = false,
  bumpToken,
  isCurrentToken,
  executeFetch,
  onSuccess,
}) {
  if (loadingRef.value && force !== true) return
  const sessionEpoch = adminSessionEpoch
  const requestToken = bumpToken()
  loadingRef.value = true
  errorRef.value = null
  try {
    const data = await executeFetch()
    // Bỏ phản hồi cũ nếu phiên Admin đã thay đổi hoặc đã có lượt tải mới hơn.
    if (!isCurrentAdminSession(sessionEpoch) || !isCurrentToken(requestToken)) return
    onSuccess(data)
  } catch (error) {
    if (!isCurrentAdminSession(sessionEpoch) || !isCurrentToken(requestToken)) return
    if (handleAdminUnauthorized(error)) return
    logger.error('API', `Tải dữ liệu quản trị (${errorKey}) thất bại:`, error)
    errorRef.value = { error, key: errorKey }
  } finally {
    if (isCurrentAdminSession(sessionEpoch) && isCurrentToken(requestToken)) {
      loadingRef.value = false
    }
  }
}

/** Điều phối thao tác ghi trên từng thẻ quản trị: khóa bấm trùng, kiểm tra phiên và xử lý 401/lỗi. */
async function runAdminItemSubmission({
  itemKey,
  isSubmitting,
  setSubmitting,
  errorRef,
  errorKey,
  executeSubmit,
  onErrorAfterUnauthorized,
}) {
  if (!itemKey || isSubmitting()) return
  const sessionEpoch = adminSessionEpoch
  setSubmitting(true)
  errorRef.value = null
  try {
    await executeSubmit(sessionEpoch)
  } catch (error) {
    if (!isCurrentAdminSession(sessionEpoch)) return
    if (handleAdminUnauthorized(error)) return
    logger.error('API', `Thao tác quản trị (${errorKey}) thất bại:`, error)
    errorRef.value = { error, key: errorKey }
    await onErrorAfterUnauthorized?.()
  } finally {
    if (isCurrentAdminSession(sessionEpoch)) setSubmitting(false)
  }
}

/** Cập nhật hoặc gỡ thẻ hàng chờ đã được backend xác nhận, kể cả khi lượt tải lại bị lỗi. */
function updateAdminListItem(itemsRef, targetKey, getItemKey, updatedItem = null) {
  /** Xác định thẻ cần cập nhật trong danh sách hiện tại, kể cả khi đã đổi bộ lọc. */
  function matchesUpdatedItem(entry) {
    return getItemKey(entry) === targetKey
  }
  const index = itemsRef.value.findIndex(matchesUpdatedItem)
  if (index < 0) return
  if (updatedItem) itemsRef.value[index] = updatedItem
  else itemsRef.value.splice(index, 1)
}

/** Dùng toast chung để thông báo thành công tự ẩn mà không đẩy vị trí các thẻ. */
function showAdminSuccess(key, params) {
  window.dispatchEvent(
    new CustomEvent('app-toast', { detail: { type: 'success', message: t(key, params) } }),
  )
}

// ==================== Tab Tìm kiếm danh bạ & Tạo/Xóa User ====================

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

/** Đổi site tra cứu ở tab Tìm kiếm và nạp lại bộ phận/liên hệ của site mới chọn. */
function selectDirectorySite(siteKey) {
  const normalized = String(siteKey || '').trim()
  if (!normalized || normalized === selectedDirectorySite.value) return
  selectedDirectorySite.value = normalized
  void triggerDirectorySiteReload()
}

/** Báo cho DirectoryPanel xóa kết quả site cũ và nạp ngay site mới khi vừa chuyển site tra cứu. */
function peekAdminContacts() {
  if (!pendingDirectorySiteReload) return null
  return { contacts: [], notice: '', fresh: false }
}

/** Tải danh bạ quản trị theo site đang chọn và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminContacts(query) {
  const sessionEpoch = adminSessionEpoch
  hasDirectoryRequestStarted = true
  try {
    return await fetchAdminDirectoryContacts({
      ...query,
      site: query?.site || selectedDirectorySite.value,
    })
  } catch (error) {
    if (isCurrentAdminSession(sessionEpoch) && error?.name !== 'AbortError') {
      handleAdminUnauthorized(error)
    }
    throw error
  }
}

/** Tải danh sách bộ phận quản trị theo site đang chọn và đưa về đăng nhập nếu phiên hết hạn (401). */
async function loadAdminDepartments(signal, force) {
  const sessionEpoch = adminSessionEpoch
  hasDirectoryRequestStarted = true
  try {
    return await fetchAdminDirectoryDepartments({
      signal,
      refresh: force === true,
      site: selectedDirectorySite.value,
    })
  } catch (error) {
    if (isCurrentAdminSession(sessionEpoch) && error?.name !== 'AbortError') {
      handleAdminUnauthorized(error)
    }
    throw error
  }
}

/** Dựng form theo site đang tra cứu rồi mở dialog để trình duyệt đặt focus vào email. */
async function openUserForm() {
  if (userSaving.value || userDraft.value) return
  cancelUserAction()
  userDraft.value = {
    site: selectedDirectorySite.value,
    email: '',
    firstname: '',
    lastname: '',
    department: '',
    employee_id: '',
  }
  const draft = userDraft.value
  await nextTick()
  // Phiên có thể đã bị xóa trong lúc chờ Vue dựng form.
  if (userDraft.value === draft) userDialog.value?.showModal()
}

/** Đóng form bằng nút Hủy, nút Đóng hoặc Escape khi chưa có yêu cầu tạo đang xử lý. */
function dismissUserForm() {
  // Giữ form trên màn hình cho đến khi backend xác nhận hoặc trả lỗi.
  if (userSaving.value) return
  cancelUserAction()
}

/** Chụp lại đúng site và UUID để đổi bộ lọc sau đó vẫn không đổi đối tượng xác nhận. */
function askToDeleteUser(contact) {
  cancelUserAction()
  const site = selectedDirectorySite.value
  userToDelete.value = {
    uuid: contact.uuid,
    site,
    siteLabel: getSiteLabel(site),
    name: contact.name || contact.number,
    email: contact.email || '—',
  }
}

/** Trả focus về nút mở form khi danh bạ vẫn hoạt động và nút đã được bật lại. */
function restoreUserFormFocus() {
  if (active && !userDraft.value && !userSaving.value && activeMainTab.value === 'search') {
    addUserButton.value?.focus()
  }
}

/** Đóng form hoặc xác nhận, trả focus và xóa lỗi của thao tác trước. */
function cancelUserAction() {
  if (userDialog.value?.open) {
    userDialog.value.close()
    void nextTick(restoreUserFormFocus)
  }
  userDraft.value = null
  userToDelete.value = null
  userError.value = null
}

/** Gửi form Admin, giữ dữ liệu đã nhập nếu thao tác cấp tài khoản thất bại. */
async function submitAdminUser() {
  if (!userDraft.value || userSaving.value) return
  const { site } = userDraft.value
  await runAdminUserAction(createAdminUser(userDraft.value), site, 'admin.users.created')
}

/** Gửi lệnh xóa đối tượng đã xác nhận, giữ thông tin để có thể thử lại nếu cần. */
async function submitAdminUserDelete() {
  if (!userToDelete.value || userSaving.value) return
  const { site, uuid } = userToDelete.value
  await runAdminUserAction(deleteAdminUser(site, uuid), site, 'admin.users.deleted')
}

/** Chỉ cập nhật giao diện khi phản hồi vẫn thuộc phiên Admin đã gửi thao tác. */
async function runAdminUserAction(request, site, successKey) {
  const sessionEpoch = adminSessionEpoch
  userSaving.value = true
  userError.value = null
  try {
    await request
    if (!isCurrentAdminSession(sessionEpoch)) return
    cancelUserAction()
    showAdminSuccess(successKey)
    if (site === selectedDirectorySite.value) adminDirectory.value?.refresh()
    void refreshApprovals(true)
    void refreshSiteChanges(true)
  } catch (error) {
    if (!isCurrentAdminSession(sessionEpoch)) return
    if (!handleAdminUnauthorized(error)) {
      logger.error('API', 'Thao tác tài khoản người dùng Admin thất bại:', error)
      userError.value = error
    }
  } finally {
    if (sessionEpoch === adminSessionEpoch) userSaving.value = false
  }
}

// ==================== Tab Phê duyệt đăng ký ====================

/** Dùng ID lịch sử khi có, còn hồ sơ đang xử lý dùng khóa theo site và email. */
function getApprovalKey(item) {
  if (item?.rejected) return item.id
  const siteScope = String(item?.site_key || item?.tenant || '').trim()
  const email = String(item?.email || '').trim()
  return `${siteScope}:${email}`
}

/** Kiểm tra bản ghi đăng ký có đang chờ phê duyệt hay không. */
function isPendingApproval(item) {
  return item?.approved !== true && item?.rejected !== true
}

/** Kiểm tra bản ghi đăng ký đã được quản trị viên phê duyệt hay không. */
function isApprovedRecord(item) {
  return item?.approved === true
}

/** Kiểm tra bản ghi lịch sử là một lần từ chối phê duyệt. */
function isRejectedApproval(item) {
  return item?.rejected === true
}

/** Hiển thị nhãn trạng thái tương ứng cho cả hồ sơ chờ và hai loại lịch sử. */
function getApprovalStatusLabel(item) {
  if (isRejectedApproval(item)) return t('admin.rejectedTab')
  return t(isApprovedRecord(item) ? 'admin.approvalApproved' : 'admin.approvalPending')
}

/** Chọn màu huy hiệu theo trạng thái hồ sơ đăng ký. */
function getApprovalStatusClass(item) {
  if (isRejectedApproval(item)) return 'is-rejected'
  return isApprovedRecord(item) ? 'is-approved' : 'is-pending'
}

/** Kiểm tra bản ghi đăng ký có thuộc site đang lọc (hoặc không bật lọc site) hay không. */
function matchesApprovalSite(item) {
  if (!selectedApprovalSite.value) return true
  if (!item?.site_key) return true
  return item.site_key === selectedApprovalSite.value
}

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
  if (approvalSubTab.value === 'pending') return pendingApprovals.value
  if (approvalSubTab.value === 'rejected')
    return siteFilteredApprovals.value.filter(isRejectedApproval)
  return approvedApprovals.value
})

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

/** Đổi loại lịch sử nếu vào hoặc rời Đã từ chối, đồng thời đóng xác nhận đang mở. */
function selectApprovalSubTab(subTab) {
  const historyChanged = (approvalSubTab.value === 'rejected') !== (subTab === 'rejected')
  approvalSubTab.value = subTab
  confirmingRejectKey.value = ''
  if (!historyChanged) return
  approvalHistoryKeyword.value = ''
  approvalHistory.value = null
  approvals.value = approvals.value.filter(isPendingApproval)
  void refreshApprovals(true, 1)
}

/** Chọn bộ lọc site cho tab Phê duyệt và tải lại danh sách theo site đã chọn. */
function selectApprovalSite(siteKey) {
  const normalized = String(siteKey || '').trim()
  if (normalized === selectedApprovalSite.value) return
  selectedApprovalSite.value = normalized
  confirmingRejectKey.value = ''
  approvals.value = []
  approvalHistory.value = null
  void refreshApprovals(true, 1)
}

/** Đổi trang lịch sử phê duyệt hoặc từ chối, giữ bộ lọc site đang chọn. */
function loadApprovalHistoryPage(page) {
  void refreshApprovals(true, page)
}

/** Đổi từ khóa lịch sử, giữ hàng chờ và quay về trang đầu của kết quả mới. */
function searchApprovalHistory(keyword) {
  if (keyword === approvalHistoryKeyword.value) return
  approvalHistoryKeyword.value = keyword
  approvalHistory.value = null
  approvals.value = approvals.value.filter(isPendingApproval)
  void refreshApprovals(true, 1)
}

/** Tải hàng chờ và trang lịch sử hiện tại theo bộ lọc site đang chọn. */
async function refreshApprovals(force = false, page = approvalHistory.value?.page || 1) {
  const requestedSite = selectedApprovalSite.value
  const keyword = approvalHistoryKeyword.value
  const historyStatus = approvalSubTab.value === 'rejected' ? 'rejected' : 'approved'
  /** Tăng token lượt tải phê duyệt để loại phản hồi cũ đến muộn. */
  function bumpApprovalToken() {
    return ++approvalRequestToken
  }
  /** Xác nhận token trả về vẫn là lượt tải phê duyệt mới nhất. */
  function isCurrentApprovalToken(token) {
    return token === approvalRequestToken
  }
  /** Gọi API đọc danh sách yêu cầu phê duyệt theo site đã chọn lúc gửi request. */
  function executeFetchApprovals() {
    return fetchAdminApprovals(requestedSite, page, keyword, historyStatus)
  }
  /** Chỉ cập nhật danh sách khi bộ lọc site chưa đổi trong lúc chờ mạng. */
  function applyApprovalsData(data) {
    if (requestedSite !== selectedApprovalSite.value) return
    approvals.value = data.items
    approvalHistory.value = data.history
  }
  await runAdminListFetch({
    loadingRef: loadingApprovals,
    errorRef: approvalError,
    errorKey: 'admin.approvalsLoadFailed',
    force,
    bumpToken: bumpApprovalToken,
    isCurrentToken: isCurrentApprovalToken,
    executeFetch: executeFetchApprovals,
    onSuccess: applyApprovalsData,
  })
}

/** Phê duyệt một yêu cầu đăng ký theo email + site và chuyển bản ghi sang danh sách Đã phê duyệt. */
async function handleApprove(item) {
  const email = item?.email
  const targetKey = email ? getApprovalKey(item) : ''
  /** Kiểm tra thẻ phê duyệt hiện tại có đang gửi yêu cầu hay không. */
  function checkApprovalBusy() {
    return isApprovalSubmitting(item)
  }
  /** Bật hoặc tắt khóa bấm trùng cho thẻ phê duyệt hiện tại. */
  function toggleApprovalBusy(value) {
    setApprovalSubmitting(item, value)
  }
  /** Gửi lệnh phê duyệt lên backend và cập nhật bản ghi trong danh sách khi đúng phiên. */
  async function executeApprove(sessionEpoch) {
    if (confirmingRejectKey.value === targetKey) confirmingRejectKey.value = ''
    await approveAdminRegistration(email, getAdminCsrfToken(), item?.site_key || '')
    if (!isCurrentAdminSession(sessionEpoch)) return
    updateAdminListItem(approvals, targetKey, getApprovalKey)
    showAdminSuccess('admin.approveSuccess', { email })
    await refreshApprovals(true)
  }
  await runAdminItemSubmission({
    itemKey: targetKey,
    isSubmitting: checkApprovalBusy,
    setSubmitting: toggleApprovalBusy,
    errorRef: approvalError,
    errorKey: 'admin.approveFailed',
    executeSubmit: executeApprove,
  })
}

/** Mở bước xác nhận xóa/từ chối ngay trên thẻ để tránh bấm nhầm thao tác xóa. */
function requestRejectConfirm(item) {
  confirmingRejectKey.value = getApprovalKey(item)
  approvalError.value = null
}

/** Đóng bước xác nhận từ chối khi quản trị viên đổi ý. */
function cancelRejectConfirm() {
  confirmingRejectKey.value = ''
}

/** Gửi lệnh từ chối yêu cầu đăng ký theo email và site sau khi đã xác nhận. */
async function handleReject(item) {
  const email = item?.email
  const targetKey = email ? getApprovalKey(item) : ''
  /** Kiểm tra thẻ phê duyệt hiện tại có đang gửi yêu cầu xóa hay không. */
  function checkApprovalBusy() {
    return isApprovalSubmitting(item)
  }
  /** Bật hoặc tắt khóa bấm trùng cho thẻ phê duyệt hiện tại. */
  function toggleApprovalBusy(value) {
    setApprovalSubmitting(item, value)
  }
  /** Gỡ hồ sơ khỏi danh sách chờ khi backend xác nhận đã lưu lần từ chối. */
  async function executeReject(sessionEpoch) {
    await rejectAdminRegistration(email, getAdminCsrfToken(), item?.site_key || '')
    if (!isCurrentAdminSession(sessionEpoch)) return
    confirmingRejectKey.value = ''
    updateAdminListItem(approvals, targetKey, getApprovalKey)
    showAdminSuccess('admin.rejectSuccess', { email })
    await refreshApprovals(true)
  }
  await runAdminItemSubmission({
    itemKey: targetKey,
    isSubmitting: checkApprovalBusy,
    setSubmitting: toggleApprovalBusy,
    errorRef: approvalError,
    errorKey: 'admin.rejectFailed',
    executeSubmit: executeReject,
  })
}

// ==================== Tab Chuyển site ====================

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

/** Kiểm tra yêu cầu chuyển site còn đang chờ xử lý hoặc đang lỗi bước đích cần thử lại. */
function isPendingSiteChange(item) {
  return item?.status === 'pending' || item?.status === 'migration_partial'
}

/** Kiểm tra yêu cầu chuyển site đã hoàn tất phê duyệt hoặc đã bị từ chối. */
function isProcessedSiteChange(item) {
  return item?.status === 'approved' || item?.status === 'rejected'
}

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
  if (siteChangeSubTab.value === 'pending') return pendingSiteChanges.value
  return processedSiteChanges.value
})

/** Dịch mã trạng thái yêu cầu chuyển site sang nhãn theo ngôn ngữ giao diện. */
function getSiteChangeStatusLabel(status) {
  const translationKey = Object.hasOwn(SITE_CHANGE_STATUS_KEYS, status)
    ? SITE_CHANGE_STATUS_KEYS[status]
    : 'admin.siteChangeStatusUnknown'
  return t(translationKey)
}

/** Chuyển mã trạng thái yêu cầu chuyển site sang lớp CSS huy hiệu tương ứng. */
function getSiteChangeStatusClass(status) {
  return SITE_CHANGE_STATUS_CLASSES[status] || 'is-pending'
}

/** Dịch mã lỗi đã lưu trong thẻ chuyển site; bản ghi cũ thiếu mã dùng thông báo bước đích. */
function formatSiteChangeFailure(detail) {
  const code = String(detail || '').match(/^([A-Z][A-Z0-9_]+):/)?.[1]
  return translateError({ code }, 'admin.siteChangePartialFailure')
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

/** Tải lại lịch sử khi vào hoặc rời Đã từ chối, đồng thời đóng xác nhận đang mở. */
function selectSiteChangeSubTab(subTab) {
  const historyChanged = (siteChangeSubTab.value === 'rejected') !== (subTab === 'rejected')
  siteChangeSubTab.value = subTab
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
  if (!historyChanged) return
  siteChangeHistoryKeyword.value = ''
  siteChangeHistory.value = null
  siteChanges.value = siteChanges.value.filter(isPendingSiteChange)
  void refreshSiteChanges(true, 1)
}

/** Đổi trang lịch sử chuyển site, giữ số yêu cầu chờ chuyển trên thanh tab. */
function loadSiteChangeHistoryPage(page) {
  void refreshSiteChanges(true, page)
}

/** Đổi từ khóa phần Đã xử lý, giữ yêu cầu đang chờ và bắt đầu lại từ trang đầu. */
function searchSiteChangeHistory(keyword) {
  if (keyword === siteChangeHistoryKeyword.value) return
  siteChangeHistoryKeyword.value = keyword
  siteChangeHistory.value = null
  siteChanges.value = siteChanges.value.filter(isPendingSiteChange)
  void refreshSiteChanges(true, 1)
}

/** Tải hàng chờ và một trang lịch sử chuyển site. */
async function refreshSiteChanges(force = false, page = siteChangeHistory.value?.page || 1) {
  const keyword = siteChangeHistoryKeyword.value
  const status = siteChangeSubTab.value === 'rejected' ? 'pending,migration_partial,rejected' : ''
  /** Tăng token lượt tải chuyển site để loại phản hồi cũ đến muộn. */
  function bumpSiteChangeToken() {
    return ++siteChangeRequestToken
  }
  /** Xác nhận token trả về vẫn là lượt tải chuyển site mới nhất. */
  function isCurrentSiteChangeToken(token) {
    return token === siteChangeRequestToken
  }
  /** Gọi API với số trang tại thời điểm gửi để lượt phản hồi khớp đúng yêu cầu. */
  function executeFetchSiteChanges() {
    return fetchAdminSiteChanges(status, page, keyword)
  }
  /** Cập nhật danh sách yêu cầu chuyển site sau khi phản hồi hợp lệ. */
  function applySiteChangesData(data) {
    siteChanges.value = data.items
    siteChangeHistory.value = data.history
  }
  await runAdminListFetch({
    loadingRef: loadingSiteChanges,
    errorRef: siteChangeError,
    errorKey: 'admin.siteChangesLoadFailed',
    force,
    bumpToken: bumpSiteChangeToken,
    isCurrentToken: isCurrentSiteChangeToken,
    executeFetch: executeFetchSiteChanges,
    onSuccess: applySiteChangesData,
  })
}

/** Mở bước xác nhận phê duyệt chuyển hoặc từ chối ngay trên thẻ yêu cầu chuyển site. */
function requestSiteChangeConfirm(requestId, action) {
  confirmingSiteChangeAction.value = { id: requestId, action }
  siteChangeRejectReason.value = ''
  siteChangeError.value = null
}

/** Đóng hộp xác nhận thao tác chuyển site khi quản trị viên hủy bỏ. */
function cancelSiteChangeConfirm() {
  confirmingSiteChangeAction.value = null
  siteChangeRejectReason.value = ''
}

/** Lấy khóa id cho thẻ yêu cầu chuyển site khi cập nhật danh sách tại chỗ. */
function getSiteChangeItemKey(entry) {
  return entry.id
}

/** Phê duyệt chuyển site (hoặc thử lại tạo tài khoản đích khi migration_partial) cho người dùng. */
async function handleApproveSiteChange(item) {
  const requestId = item?.id
  /** Kiểm tra thẻ chuyển site hiện tại có đang gửi yêu cầu hay không. */
  function checkSiteChangeBusy() {
    return isSiteChangeSubmitting(requestId)
  }
  /** Bật hoặc tắt khóa bấm trùng cho thẻ chuyển site hiện tại. */
  function toggleSiteChangeBusy(value) {
    setSiteChangeSubmitting(requestId, value)
  }
  /** Gửi lệnh phê duyệt/thử lại chuyển site và cập nhật thẻ sang trạng thái mới. */
  async function executeApproveSiteChange(sessionEpoch) {
    const result = await approveAdminSiteChange(requestId, getAdminCsrfToken())
    if (!isCurrentAdminSession(sessionEpoch)) return
    confirmingSiteChangeAction.value = null
    const updated = result?.item
    if (updated)
      updateAdminListItem(
        siteChanges,
        requestId,
        getSiteChangeItemKey,
        isPendingSiteChange(updated) ? updated : null,
      )
    showAdminSuccess('admin.siteChangeSuccess', { email: item.email, route: formatSiteRoute(item) })
    await refreshSiteChanges(true)
  }
  /** Đóng hộp xác nhận và nạp lại danh sách để hiển thị trạng thái migration_partial kèm nút thử lại. */
  async function recoverPartialMigrationView() {
    confirmingSiteChangeAction.value = null
    await refreshSiteChanges(true)
  }
  await runAdminItemSubmission({
    itemKey: requestId,
    isSubmitting: checkSiteChangeBusy,
    setSubmitting: toggleSiteChangeBusy,
    errorRef: siteChangeError,
    errorKey: 'admin.siteChangeFailed',
    executeSubmit: executeApproveSiteChange,
    onErrorAfterUnauthorized: recoverPartialMigrationView,
  })
}

/** Từ chối yêu cầu chuyển site đang chờ duyệt và cập nhật bản ghi sang danh sách Đã xử lý. */
async function handleRejectSiteChange(item) {
  const requestId = item?.id
  const reason = siteChangeRejectReason.value.trim()
  /** Kiểm tra thẻ chuyển site hiện tại có đang gửi yêu cầu hay không. */
  function checkSiteChangeBusy() {
    return isSiteChangeSubmitting(requestId)
  }
  /** Bật hoặc tắt khóa bấm trùng cho thẻ chuyển site hiện tại. */
  function toggleSiteChangeBusy(value) {
    setSiteChangeSubmitting(requestId, value)
  }
  /** Gửi lệnh từ chối chuyển site kèm lý do và cập nhật thẻ sang Đã xử lý. */
  async function executeRejectSiteChange(sessionEpoch) {
    await rejectAdminSiteChange(requestId, getAdminCsrfToken(), reason)
    if (!isCurrentAdminSession(sessionEpoch)) return
    confirmingSiteChangeAction.value = null
    siteChangeRejectReason.value = ''
    updateAdminListItem(siteChanges, requestId, getSiteChangeItemKey)
    showAdminSuccess('admin.siteChangeRejectSuccess', { email: item.email })
    await refreshSiteChanges(true)
  }
  await runAdminItemSubmission({
    itemKey: requestId,
    isSubmitting: checkSiteChangeBusy,
    setSubmitting: toggleSiteChangeBusy,
    errorRef: siteChangeError,
    errorKey: 'admin.siteChangeRejectFailed',
    executeSubmit: executeRejectSiteChange,
  })
}

// ==================== Tab Quản lý tài khoản Admin ====================

/** Chỉ nhận phản hồi từ yêu cầu được tạo trong đúng phiên super admin đang mở. */
function isCurrentAdminAccountsSession(sessionEpoch) {
  return isCurrentAdminSession(sessionEpoch) && adminUser.value?.role === 'super_admin'
}

/** Hiển thị lỗi trong tab hoặc kết thúc phiên nếu backend báo quyền quản trị đã hết hiệu lực. */
function showAdminAccountsError(error) {
  if (!handleAdminUnauthorized(error)) {
    logger.error('API', 'Thao tác danh sách quyền Admin thất bại:', error)
    adminAccountsError.value = { error, key: 'admin.accounts.requestFailed' }
  }
}

/** So sánh email để danh sách giữ thứ tự dễ tìm sau khi thêm tài khoản. */
function compareAdminAccounts(first, second) {
  return first.email.localeCompare(second.email)
}

/** Khóa nút thao tác trong tab tài khoản Admin, dọn lỗi cũ và kiểm tra phiên trước khi áp dụng kết quả. */
async function runAdminAccountsRequest(sessionEpoch, executeRequest) {
  // Chỉ cho phép một request tài khoản Admin chạy tại một thời điểm trong đúng phiên super_admin.
  if (adminAccountsBusy.value || !isCurrentAdminAccountsSession(sessionEpoch)) return
  adminAccountsBusy.value = true
  adminAccountsError.value = null
  try {
    await executeRequest()
  } catch (error) {
    if (isCurrentAdminAccountsSession(sessionEpoch)) showAdminAccountsError(error)
  } finally {
    if (isCurrentAdminAccountsSession(sessionEpoch)) adminAccountsBusy.value = false
  }
}

/** Tải danh sách quyền khi mở tab hoặc bấm làm mới, mỗi lần chỉ gửi một yêu cầu. */
async function loadAdminAccounts() {
  const sessionEpoch = adminSessionEpoch
  /** Nạp danh sách quản trị viên từ backend và cập nhật khi vẫn cùng phiên super_admin. */
  async function executeFetchAdminAccounts() {
    const data = await fetchAdminAccounts()
    // Khi đăng xuất hoặc đổi phiên trong lúc tải, không áp dụng danh sách cũ lên phiên mới.
    if (isCurrentAdminAccountsSession(sessionEpoch)) adminAccounts.value = data.items
  }
  await runAdminAccountsRequest(sessionEpoch, executeFetchAdminAccounts)
}

/** Thêm quản trị viên vào PostgreSQL rồi cập nhật danh sách khi backend xác nhận. */
async function handleCreateAdminAccount() {
  const sessionEpoch = adminSessionEpoch
  const email = adminAccountEmail.value.trim()
  if (!email) return
  /** Gửi yêu cầu cấp quyền Admin lên backend và chỉ thêm vào danh sách khi có email xác nhận. */
  async function executeCreateAdminAccount() {
    const saved = await createAdminAccount({ email, role: adminAccountRole.value })
    // Khi đăng xuất hoặc đổi phiên trong lúc ghi, không áp dụng kết quả lên tài khoản mới.
    if (!isCurrentAdminAccountsSession(sessionEpoch)) return
    // Không thêm vào UI hoặc báo thành công khi backend không trả bản ghi đã lưu hợp lệ.
    if (!saved?.email) {
      adminAccountsError.value = { key: 'admin.accounts.requestFailed' }
      return
    }
    /** Loại bản ghi trùng email trước khi chèn tài khoản vừa được backend xác nhận. */
    function isDifferentAccount(account) {
      return account.email !== saved.email
    }
    adminAccounts.value = [...adminAccounts.value.filter(isDifferentAccount), saved].sort(
      compareAdminAccounts,
    )
    showAdminSuccess('admin.accounts.created', { email: saved.email })
    adminAccountEmail.value = ''
    adminAccountRole.value = 'admin'
  }
  await runAdminAccountsRequest(sessionEpoch, executeCreateAdminAccount)
}

/** Xóa hẳn tài khoản quản trị khỏi PostgreSQL và gỡ khỏi danh sách sau khi backend xác nhận. */
async function handleDeleteAdminAccount(email) {
  const sessionEpoch = adminSessionEpoch
  const targetEmail = String(email || '')
    .trim()
    .toLowerCase()
  if (!targetEmail) return
  /** Gửi yêu cầu xóa Admin lên backend và chỉ xóa trên UI khi API xác nhận deleted: true. */
  async function executeDeleteAdminAccount() {
    const result = await deleteAdminAccount(targetEmail)
    // Khi đăng xuất hoặc đổi phiên trong lúc xóa, không áp dụng kết quả lên phiên mới.
    if (!isCurrentAdminAccountsSession(sessionEpoch)) return
    // Bảo vệ nguyên tắc không báo thành công nếu API chưa xác nhận rõ deleted: true.
    if (result?.deleted !== true) {
      adminAccountsError.value = { key: 'admin.accounts.requestFailed' }
      return
    }
    const removedEmail = String(result.email || targetEmail).toLowerCase()
    /** Giữ lại các tài khoản không trùng email vừa bị xóa. */
    function keepRemainingAccounts(account) {
      return account.email.toLowerCase() !== removedEmail
    }
    adminAccounts.value = adminAccounts.value.filter(keepRemainingAccounts)
    showAdminSuccess('admin.accounts.deleted', { email: removedEmail })
  }
  await runAdminAccountsRequest(sessionEpoch, executeDeleteAdminAccount)
}

// ==================== Tab Quản lý phiên bản App (APK Releases) ====================

/** Dọn bộ đếm thời gian hoàn nguyên nhãn nút Copy khi khởi tạo lượt mới hoặc rời màn hình. */
function clearCopyResetTimer() {
  if (copyResetTimer) {
    clearTimeout(copyResetTimer)
    copyResetTimer = null
  }
}

/** Dịch thông báo tab phát hành App; ưu tiên mã lỗi chuẩn, thông điệp backend rồi khóa dự phòng. */
function renderReleaseMessage(descriptor) {
  if (!descriptor) return ''
  const { key, params, error } = descriptor
  if (!error) return t(key, params)
  if (error.code && i18n.global.te(`errors.backend.${error.code}`)) {
    return translateError(error, key)
  }
  if (error.messageKey && error.messageKey !== 'logic.admin.requestFailed') {
    return translateError(error, key)
  }
  if (error.serverMessage) return error.serverMessage
  return t(key, params)
}

/** Chuyển lỗi tải JSON preview sang chuỗi đã dịch cho card API Check Update. */
function formatPreviewError() {
  return releasesPreviewError.value ? renderReleaseMessage(releasesPreviewError.value) : ''
}
/** Thông báo lỗi tải JSON thực tế từ /api/v1/check-update nếu endpoint công khai gặp sự cố. */
const renderedPreviewError = computed(formatPreviewError)

/** Tải song song danh sách phiên bản quản trị và dữ liệu JSON thực tế từ /api/v1/check-update. */
async function loadAdminReleases(force = false) {
  if (loadingReleases.value && force !== true) return
  if (force === true) {
    releasesAbortController?.abort()
  }
  const sessionEpoch = adminSessionEpoch
  const requestToken = ++releasesRequestToken
  const controller = new AbortController()
  releasesAbortController = controller
  loadingReleases.value = true
  releasesError.value = null
  releasesPreviewError.value = null
  try {
    const [adminResult, previewResult] = await Promise.allSettled([
      fetchAdminReleases({ signal: controller.signal }),
      fetchLatestAppRelease({ signal: controller.signal }),
    ])
    // Bỏ qua phản hồi nếu phiên quản trị đã kết thúc hoặc đã có lượt làm mới khác mới hơn.
    if (!isCurrentAdminSession(sessionEpoch) || requestToken !== releasesRequestToken) return

    if (adminResult.status === 'fulfilled') {
      releasesApiEndpoint.value = adminResult.value.apiEndpoint
      latestRelease.value = adminResult.value.latest
      releaseHistory.value = adminResult.value.history
    } else if (adminResult.reason?.name !== 'AbortError') {
      if (handleAdminUnauthorized(adminResult.reason)) return
      releasesError.value = { error: adminResult.reason, key: 'admin.releases.loadFailed' }
    }

    if (previewResult.status === 'fulfilled') {
      checkUpdatePayload.value = previewResult.value
      releasesPreviewError.value = null
    } else if (previewResult.reason?.name !== 'AbortError') {
      checkUpdatePayload.value = null
      releasesPreviewError.value = {
        error: previewResult.reason,
        key: 'admin.releases.jsonPreviewFailed',
      }
    }
  } finally {
    if (releasesAbortController === controller) {
      releasesAbortController = null
    }
    if (isCurrentAdminSession(sessionEpoch) && requestToken === releasesRequestToken) {
      loadingReleases.value = false
    }
  }
}

/** Tải lên bản phát hành APK mới qua XMLHttpRequest, theo dõi tiến độ và nạp lại danh sách sau ACK. */
async function handleUploadRelease(payload) {
  // Chặn gửi đồng thời nhiều file APK khi một lượt tải lên vẫn đang thực thi.
  if (uploadingRelease.value) return
  const sessionEpoch = adminSessionEpoch
  const controller = new AbortController()
  uploadAbortController = controller
  uploadingRelease.value = true
  uploadProgress.value = 0
  uploadError.value = null
  releasesError.value = null

  /** Cập nhật phần trăm tiến trình chỉ khi phiên quản trị khởi tạo upload vẫn còn hiệu lực. */
  function handleUploadProgress(percent) {
    if (isCurrentAdminSession(sessionEpoch)) {
      uploadProgress.value = percent
    }
  }

  try {
    const result = await uploadAdminRelease({
      ...payload,
      csrfToken: getAdminCsrfToken(),
      onProgress: handleUploadProgress,
      signal: controller.signal,
    })
    if (!isCurrentAdminSession(sessionEpoch)) return
    // Bảo vệ nguyên tắc chỉ báo thành công và reset biểu mẫu khi backend xác nhận bản ghi đã lưu.
    if (!result?.release?.id) {
      uploadError.value = { key: 'admin.releases.uploadFailed' }
      return
    }
    uploadProgress.value = 100
    releaseFormResetKey.value += 1
    showAdminSuccess('admin.releases.uploadSuccess')
    await loadAdminReleases(true)
  } catch (error) {
    if (!isCurrentAdminSession(sessionEpoch)) return
    if (error?.name === 'AbortError' || error?.messageKey === 'logic.common.operationCanceled') {
      return
    }
    if (handleAdminUnauthorized(error)) return
    logger.error('API', 'Tải lên file APK phát hành thất bại:', error)
    uploadError.value = { error, key: 'admin.releases.uploadFailed' }
  } finally {
    if (uploadAbortController === controller) {
      uploadAbortController = null
    }
    if (isCurrentAdminSession(sessionEpoch)) {
      uploadingRelease.value = false
    }
  }
}

/** Xóa một phiên bản APK đã xác nhận khỏi server và cập nhật lại lịch sử cùng JSON preview. */
async function handleDeleteRelease(releaseId) {
  // Khóa thao tác trùng lặp trong lúc backend đang xóa bản ghi và file APK vật lý.
  if (!releaseId || deletingReleaseId.value) return
  const sessionEpoch = adminSessionEpoch
  deletingReleaseId.value = releaseId
  releasesError.value = null
  try {
    const result = await deleteAdminRelease(releaseId, getAdminCsrfToken())
    if (!isCurrentAdminSession(sessionEpoch)) return
    // Chỉ coi thao tác xóa thành công khi API trả về xác nhận tường minh deleted: true.
    if (result?.deleted !== true) {
      releasesError.value = { key: 'admin.releases.deleteFailed' }
      return
    }
    const removedId = String(result.removedId || releaseId)
    /** Giữ lại các phiên bản không trùng mã bản ghi mà máy chủ vừa xác nhận đã xóa. */
    function keepRemainingReleases(entry) {
      return entry?.id !== removedId
    }
    releaseHistory.value = releaseHistory.value.filter(keepRemainingReleases)
    latestRelease.value = releaseHistory.value[0] || null
    await loadAdminReleases(true)
    if (!isCurrentAdminSession(sessionEpoch)) return
    showAdminSuccess('admin.releases.deleteSuccess')
  } catch (error) {
    if (!isCurrentAdminSession(sessionEpoch)) return
    if (handleAdminUnauthorized(error)) return
    logger.error('API', 'Xóa phiên bản APK phát hành thất bại:', error)
    releasesError.value = { error, key: 'admin.releases.deleteFailed' }
  } finally {
    if (isCurrentAdminSession(sessionEpoch)) {
      deletingReleaseId.value = ''
    }
  }
}

/** Hoàn nguyên nhãn nút Copy sau khi thông báo đã chép hiển thị xong. */
function resetCopiedIndicator() {
  copiedApiUrl.value = false
  copyResetTimer = null
}

/** Sao chép đường dẫn API check-update vào clipboard và hiển thị thông báo gọn trên giao diện. */
async function handleCopyReleaseEndpoint(endpointUrl) {
  const targetUrl = String(endpointUrl || '').trim()
  if (!targetUrl) return
  const sessionEpoch = adminSessionEpoch
  clearCopyResetTimer()
  try {
    if (!globalThis.navigator?.clipboard?.writeText) {
      throw new Error('Clipboard unavailable')
    }
    await globalThis.navigator.clipboard.writeText(targetUrl)
    // Clipboard có thể trả kết quả sau khi phiên Admin đã đóng.
    if (!isCurrentAdminSession(sessionEpoch)) return
    copiedApiUrl.value = true
    copyError.value = null
    showAdminSuccess('admin.releases.copySuccess', { url: targetUrl })
    copyResetTimer = setTimeout(resetCopiedIndicator, 2500)
  } catch {
    if (!isCurrentAdminSession(sessionEpoch)) return
    copiedApiUrl.value = false
    copyError.value = { key: 'admin.releases.copyFailed' }
  }
}

onMounted(initializeAdminSession)
onUnmounted(cleanupAdminView)
</script>

<style scoped>
.admin-user-confirm {
  display: grid;
  gap: 12px;
  margin: 0 0 16px;
  padding: 16px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #f8fafc;
}

.admin-user-confirm p {
  margin: 0;
}

.admin-user-dialog {
  position: fixed;
  top: 50%;
  left: 50%;
  right: auto;
  bottom: auto;
  transform: translate(-50%, -50%);
  box-sizing: border-box;
  width: min(560px, calc(100vw - 32px));
  height: fit-content;
  max-width: none;
  max-height: calc(100dvh - 32px);
  margin: 0;
  padding: 0;
  overflow: auto;
  border: 1px solid #dbe5f1;
  border-radius: 18px;
  background: #fff;
  color: #0f172a;
  box-shadow: 0 24px 66px #0f172a3d;
}

.admin-user-dialog::backdrop {
  background: #0f172a75;
}

.admin-user-dialog-header {
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 19px 22px;
  border-bottom: 1px solid #e2e8f0;
}

.admin-user-dialog-header h3 {
  flex: 1;
  margin: 0;
  font-size: 1.16rem;
  font-weight: 700;
  line-height: 1.35;
}

.admin-user-emblem,
.admin-user-close {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  border: 0;
}

.admin-user-emblem {
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 20px;
}

.admin-user-close {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: transparent;
  color: #475569;
  font-size: 19px;
  cursor: pointer;
}

.admin-user-close:hover:not(:disabled) {
  background: #f1f5f9;
  color: #0f172a;
}

.admin-user-fields {
  display: grid;
  gap: 16px;
  padding: 20px 22px;
}

.admin-user-form fieldset {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 14px;
  min-width: 0;
  padding: 0;
  margin: 0;
  border: 0;
}

.admin-user-form label {
  display: grid;
  align-content: end;
  gap: 6px;
  min-width: 0;
  color: #334155;
  font-size: 0.86rem;
  font-weight: 600;
}

.admin-user-form label small {
  color: #64748b;
  font-size: 0.76rem;
  font-weight: 400;
}

.admin-user-form input,
.admin-user-form select {
  box-sizing: border-box;
  width: 100%;
  min-height: 42px;
  padding: 9px 11px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #0f172a;
  font: inherit;
  font-weight: 400;
}

.admin-user-form :is(input, select):focus {
  border-color: #2563eb;
  outline: 2px solid #bfdbfe;
  outline-offset: 1px;
}

.admin-user-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}

.admin-user-dialog-footer {
  padding: 14px 22px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}

.admin-user-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 40px;
  padding: 8px 14px;
  border: 0;
  border-radius: 9px;
  background: #1d4ed8;
  color: #fff;
  font: inherit;
  font-size: 0.86rem;
  font-weight: 650;
  cursor: pointer;
}

.admin-user-primary .ui-icon {
  width: 17px;
  height: 17px;
}

.admin-user-primary:hover:not(:disabled) {
  background: #1e40af;
}

.admin-user-primary:disabled,
.admin-user-close:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

@media (max-width: 480px) {
  .admin-user-dialog-header,
  .admin-user-fields,
  .admin-user-dialog-footer {
    padding-inline: 16px;
  }

  .admin-user-form fieldset {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }

  .admin-user-form :is(input, select) {
    font-size: 1rem;
  }
}

.admin-user-delete {
  flex: 0 0 auto;
}

.admin-view {
  min-height: 100vh;
  background: #f4f7f9;
  color: #1e293b;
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
  background: var(--shell-header-bg);
  color: var(--shell-text);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid var(--shell-divider);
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
  min-width: 0;
}

.admin-user-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 4px 12px 4px 4px;
  border-radius: 999px;
  background: var(--shell-control-hover-bg);
  color: var(--shell-text);
  font-size: 0.84rem;
  font-weight: 600;
  line-height: 1.2;
  min-width: 0;
  max-width: 260px;
  white-space: nowrap;
}

.admin-user-avatar {
  flex: none;
  width: 32px;
  height: 32px;
}

.admin-user-details {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.admin-user-name,
.admin-user-department {
  overflow: hidden;
  text-overflow: ellipsis;
}

.admin-user-department {
  color: #cbd5e1;
  font-size: 0.75rem;
  font-weight: 400;
}

.admin-btn-icon,
.admin-tab-icon {
  width: 15px;
  height: 15px;
  flex-shrink: 0;
}

.admin-btn-icon.loading-indicator {
  font-size: 15px;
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

.admin-card-header {
  margin-bottom: 0;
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
  margin-bottom: 14px;
}

.admin-card-header p:last-child {
  margin-bottom: 0;
}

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
  padding: 6px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafc;
  align-self: flex-start;
  max-width: 100%;
}

.admin-main-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  padding: 9px 16px;
  background: #fff;
  color: #334155;
  font-size: 0.9rem;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.admin-main-tab:hover,
.admin-sub-tab:hover,
.admin-site-pill:hover,
.admin-site-filter-btn:hover {
  border-color: #a9bdd7;
  background: #f0f6fd;
}

.admin-main-tab:focus-visible,
.admin-sub-tab:focus-visible,
.admin-site-pill:focus-visible,
.admin-site-filter-btn:focus-visible {
  outline: 2px solid #327fdb;
  outline-offset: 2px;
}

.admin-main-tab.active,
.admin-sub-tab.active,
.admin-site-pill.active,
.admin-site-filter-btn.active {
  border-color: #93baf0;
  background: #eaf3ff;
  color: #1d62b2;
}

.admin-tab-count {
  flex: 0 0 auto;
  min-width: 22px;
  height: 22px;
  padding: 0 6px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #52647b;
  font-size: 0.76rem;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.admin-tab-count.has-pending {
  background: #fef3c7;
  color: #92400e;
}

.admin-section {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  box-shadow: 0 2px 8px rgb(15 23 42 / 6%);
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
  min-width: 0;
  max-width: 100%;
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
  min-width: 0;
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
  border: 1px solid transparent;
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

.admin-site-digits {
  font-size: 0.74rem;
  font-weight: 500;
  color: #64748b;
}

.admin-site-pill.active .admin-site-digits {
  color: #1d62b2;
}

.admin-directory-wrap {
  display: flex;
  justify-content: center;
}

.admin-directory-wrap :deep(.contacts-col) {
  max-width: 100%;
  flex-basis: 100%;
}

.admin-directory-wrap :deep(.directory-panel) {
  height: auto;
  max-height: 580px;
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
    width: 100%;
  }

  .admin-user-pill {
    flex: 1;
    max-width: none;
  }

  .admin-main {
    width: calc(100% - 20px);
    margin: 14px auto;
  }

  .admin-main-tabs {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-self: stretch;
  }

  .admin-main-tab {
    min-width: 0;
    min-height: 40px;
    padding: 8px;
    gap: 6px;
    text-align: left;
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .admin-section {
    padding: 14px;
  }

  .admin-section-header-row > div:first-child {
    flex-basis: 100%;
  }

  .admin-site-selector {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    width: 100%;
  }

  .admin-site-pills {
    justify-self: start;
  }

  .admin-site-selector > .admin-user-primary {
    grid-column: 1 / -1;
    justify-self: start;
    max-width: 100%;
    white-space: normal;
    text-align: left;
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
