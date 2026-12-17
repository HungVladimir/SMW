<template>
  <div class="admin-accounts">
    <form class="account-form" @submit.prevent="$emit('add')">
      <label class="account-field">
        <span>{{ t('admin.accounts.identifier') }}</span>
        <input
          v-model="email"
          type="text"
          inputmode="email"
          :placeholder="t('admin.accounts.identifierPlaceholder')"
          autocomplete="off"
          maxlength="254"
          required
          :disabled="busy"
        />
      </label>
      <label class="account-field">
        <span>{{ t('admin.accounts.role') }}</span>
        <select v-model="role" :disabled="busy">
          <option value="admin">{{ t('admin.accounts.adminRole') }}</option>
          <option value="super_admin">{{ t('admin.accounts.superRole') }}</option>
        </select>
      </label>
      <button class="account-button account-button--primary" type="submit" :disabled="busy">
        <UiIcon name="user-plus" />
        {{ t('admin.accounts.add') }}
      </button>
    </form>

    <p v-if="busy && !items.length" role="status">
      <LoadingIndicator>{{ t('admin.accounts.loading') }}</LoadingIndicator>
    </p>
    <p v-else-if="!items.length" class="account-empty">{{ t('admin.accounts.empty') }}</p>
    <ul v-else class="account-list">
      <li v-for="account in items" :key="account.email" class="account-row">
        <div class="account-identity">
          <strong>{{ account.email }}</strong>
          <div class="account-meta">
            <span>{{
              t(
                account.role === 'super_admin'
                  ? 'admin.accounts.superRole'
                  : 'admin.accounts.adminRole',
              )
            }}</span>
          </div>
        </div>
        <div v-if="confirmation === account.email" class="account-confirm">
          <span>{{ t('admin.accounts.confirmDelete', { email: account.email }) }}</span>
          <button type="button" class="account-button" :disabled="busy" @click="cancelDelete">
            {{ t('common.cancel') }}
          </button>
          <button
            type="button"
            class="account-button account-button--danger"
            :disabled="busy"
            @click="confirmDelete(account.email)"
          >
            {{ t('admin.accounts.delete') }}
          </button>
        </div>
        <button
          v-else-if="account.email !== currentEmail"
          type="button"
          class="account-button account-button--danger"
          :disabled="busy"
          @click="requestDeleteConfirm(account.email)"
        >
          {{ t('admin.accounts.delete') }}
        </button>
        <span v-else class="account-current">{{ t('admin.accounts.current') }}</span>
      </li>
    </ul>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import { t } from '@/i18n/index.js'

defineProps({ items: { type: Array, required: true }, currentEmail: String, busy: Boolean })
const emit = defineEmits(['add', 'delete'])
const email = defineModel('email', { type: String, required: true })
const role = defineModel('role', { type: String, required: true })
const confirmation = ref('')

/** Mở bước xác nhận ngay tại dòng tài khoản trước khi xóa khỏi PostgreSQL. */
function requestDeleteConfirm(accountEmail) {
  confirmation.value = accountEmail
}

/** Đóng hộp xác nhận xóa khi quản trị viên hủy thao tác. */
function cancelDelete() {
  confirmation.value = ''
}

/** Gửi đúng email đã xác nhận cho view gọi API xóa tài khoản Admin. */
function confirmDelete(accountEmail) {
  cancelDelete()
  emit('delete', accountEmail)
}
</script>

<style scoped>
.admin-accounts,
.account-list,
.account-field,
.account-identity {
  display: grid;
  gap: 8px;
}

.admin-accounts {
  gap: 16px;
}

.account-form {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) minmax(130px, auto) auto;
  gap: 12px;
  align-items: end;
  padding: 14px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
}

.account-field {
  color: #334155;
  font-size: 0.875rem;
  font-weight: 650;
}

.account-field input,
.account-field select {
  width: 100%;
  min-height: 40px;
  padding: 0 10px;
  color: #0f172a;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font: inherit;
}

.account-button {
  display: inline-flex;
  min-height: 40px;
  padding: 6px 12px;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: #fff;
  color: #334155;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font: inherit;
  font-weight: 650;
  cursor: pointer;
}

.account-button svg {
  width: 16px;
  height: 16px;
}
.account-button--primary {
  background: #1d4ed8;
  color: #fff;
  border-color: #1d4ed8;
}
.account-button--danger {
  color: #b91c1c;
  border-color: #fecaca;
}
.account-button:disabled {
  opacity: 0.6;
  cursor: default;
}
.account-button:focus-visible,
.account-field :focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}
.account-list {
  list-style: none;
  padding: 0;
  margin: 0;
}

.account-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.account-identity {
  min-width: 0;
  gap: 5px;
  overflow-wrap: anywhere;
}
.account-meta,
.account-confirm {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.account-meta span,
.account-current {
  padding: 3px 8px;
  color: #475569;
  background: #f1f5f9;
  border-radius: 6px;
  font-size: 0.8rem;
}
.account-meta .account-active {
  color: #166534;
  background: #dcfce7;
}
.account-confirm {
  color: #991b1b;
  font-size: 0.875rem;
  overflow-wrap: anywhere;
}
.account-confirm span {
  width: 100%;
}
.account-empty {
  color: #475569;
}

@media (max-width: 640px) {
  .account-form {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
