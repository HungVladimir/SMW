import { createRouter, createWebHistory } from 'vue-router'
import { watchEffect } from 'vue'
import { APP_BRAND, t } from '@/i18n/index.js'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/callback',
      name: 'SingleIdCallback',
      component: () => import('../views/CallbackView.vue'),
      meta: { titleKey: 'route.singleId' },
    },
    { path: '/', redirect: '/calls' },
    {
      path: '/calls',
      name: 'Calls',
      component: () => import('../views/CallsView.vue'),
      meta: { titleKey: 'route.calls' },
    },
    {
      path: '/call-groups',
      name: 'CallGroups',
      component: () => import('../views/CallGroupsView.vue'),
      meta: { titleKey: 'route.groups' },
    },
    {
      path: '/history',
      name: 'History',
      component: () => import('../views/HistoryView.vue'),
      meta: { titleKey: 'route.history' },
    },
    {
      path: '/admin',
      name: 'Admin',
      component: () => import('../views/AdminView.vue'),
      meta: { titleKey: 'route.admin' },
    },
    {
      path: '/download',
      name: 'Download',
      component: () => import('../views/DownloadView.vue'),
      meta: { titleKey: 'route.download' },
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/calls',
    },
  ],
})

/** Cập nhật tiêu đề tab khi route hoặc ngôn ngữ giao diện đổi. */
function updatePageTitle() {
  const titleKey = router.currentRoute.value.meta.titleKey
  document.title = titleKey ? `${t(titleKey)} - ${APP_BRAND.webTitle}` : APP_BRAND.webTitle
}

watchEffect(updatePageTitle)

export default router
