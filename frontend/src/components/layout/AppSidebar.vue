<template>
  <aside class="app-sidebar">
    <ul class="sidebar-menu">
      <li>
        <router-link to="/calls" class="nav-btn" active-class="active">
          <UiIcon name="phone" class="icon" />
          <span>{{ t('navigationUi.calls') }}</span>
        </router-link>
      </li>

      <li>
        <router-link to="/history" class="nav-btn" active-class="active">
          <UiIcon name="history-outline" class="icon" />
          <span>{{ t('navigationUi.history') }}</span>
        </router-link>
      </li>

      <li v-if="showAdminShortcut">
        <router-link
          to="/admin"
          class="nav-btn"
          target="_blank"
          rel="noopener noreferrer"
          :aria-label="t('navigationUi.openAdmin')"
          :title="t('navigationUi.openAdmin')"
        >
          <UiIcon name="lock" class="icon" />
          <span>{{ t('navigationUi.admin') }}</span>
        </router-link>
      </li>
    </ul>

    <div class="sidebar-footer">
      <div class="dev-credits">
        <span class="credits-label">{{ t('navigationUi.creditsLabel') }}</span>
        <div class="credits-team">
          <strong class="dept-line">{{ APP_BRAND.developmentTeam }}</strong>
          <span class="credits-unit">{{ APP_BRAND.developmentUnit }}</span>
        </div>
      </div>
    </div>
  </aside>
</template>

<script setup>
import '@/assets/shell-theme.css'
import { APP_BRAND, t } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'

defineProps({ showAdminShortcut: Boolean })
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
  width: 20px;
  height: 20px;
}

.sidebar-footer {
  padding: 14px 12px;
  border-top: 1px solid var(--shell-divider);
  font-size: 0.72rem;
}

.dev-credits {
  display: grid;
  gap: 5px;
  padding-inline-start: 9px;
  border-inline-start: 3px solid var(--shell-accent);
}

.credits-team {
  display: flex;
  align-items: center;
  gap: 6px;
}

.credits-label {
  color: var(--shell-muted-text);
  line-height: 1.3;
}

.credits-unit {
  flex: none;
  padding: 2px 5px;
  border: 1px solid #6388bc;
  border-radius: 4px;
  background: #2c4567;
  color: #bfdbfe;
  font-size: 0.62rem;
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: 0.04em;
}

.dept-line {
  color: var(--shell-text);
  font-size: 0.75rem;
  font-weight: 650;
  line-height: 1.35;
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
    width: 18px;
    height: 18px;
  }

  .sidebar-footer {
    display: none;
  }
}
</style>
