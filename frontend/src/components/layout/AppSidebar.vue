<template>
  <aside class="app-sidebar">
    <ul class="sidebar-menu">
      <li>
        <router-link to="/calls" class="nav-btn" active-class="active">
          <UiIcon name="phone-text" class="icon" />
          <span>{{ t('navigationUi.calls') }}</span>
        </router-link>
      </li>

      <li>
        <router-link to="/call-groups" class="nav-btn" active-class="active">
          <UiIcon name="users-text" class="icon" />
          <span>{{ t('navigationUi.groups') }}</span>
        </router-link>
      </li>

      <li>
        <router-link to="/history" class="nav-btn" active-class="active">
          <UiIcon name="history" class="icon" />
          <span>{{ t('navigationUi.history') }}</span>
        </router-link>
      </li>
    </ul>

    <div class="sidebar-footer">
      <div class="dev-credits">
        <div class="dept-line">{{ t('navigationUi.credits') }}</div>
      </div>
    </div>
  </aside>
</template>

<script setup>
import '@/assets/shell-theme.css'
import { t } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
</script>

<style scoped>
.app-sidebar {
  width: 220px;
  background: var(--shell-sidebar-bg);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  border-right: 1px solid var(--shell-divider);
  user-select: none;
  height: 100%;
}

.sidebar-menu {
  list-style: none;
  padding: 15px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1;
  margin: 0;
}

.nav-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  color: var(--shell-muted-text);
  border-radius: 8px;
  text-decoration: none;
  cursor: pointer;
  font-size: 0.92rem;
  font-weight: 500;
  transition: all 0.2s;
}

.nav-btn:hover {
  background: var(--shell-control-hover-bg);
  color: white;
}

.nav-btn:focus-visible {
  outline: 2px solid var(--shell-accent);
  outline-offset: 2px;
}

.nav-btn.active {
  background: var(--shell-nav-selected-bg);
  color: white;
  font-weight: 600;
}

.nav-btn .icon {
  font-size: 1.15rem;
  width: 22px;
  text-align: center;
}

.sidebar-footer {
  padding: 10px 12px;
  border-top: 1px solid var(--shell-divider);
  font-size: 0.72rem;
  background: var(--shell-header-bg);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.dev-credits {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.dept-line {
  color: var(--shell-accent);
  font-size: 0.69rem;
  font-weight: 600;
  margin-top: 1px;
  letter-spacing: 0.2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 768px) {
  .app-sidebar {
    width: 100%;
    height: 56px;
    flex-direction: row;
    border-right: none;
    border-top: 1px solid var(--shell-divider);
    box-shadow: 0 -2px 10px rgba(0, 0, 0, 0.2);
    z-index: 100;
  }

  .sidebar-menu {
    flex-direction: row;
    padding: 4px 6px;
    align-items: center;
    justify-content: space-around;
    gap: 4px;
  }

  .nav-btn {
    padding: 6px 8px;
    font-size: 0.76rem;
    gap: 6px;
    flex: 1;
    justify-content: center;
  }

  .nav-btn .icon {
    font-size: 1rem;
    width: auto;
  }

  .sidebar-footer {
    display: none;
  }
}
</style>
