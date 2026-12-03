import { createRouter, createWebHistory } from 'vue-router'
import { watchEffect } from 'vue'
import { t } from '@/i18n/index.js'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/logout', redirect: '/calls' },
    {
      path: '/callback',
      name: 'SingleIdCallback',
      component: () => import('../views/CallbackView.vue'),
      meta: { titleKey: 'route.singleId' },
    },
    { path: '/login', redirect: '/calls' },
    { path: '/', redirect: '/calls' },
    {
      path: '/calls',
      name: 'Calls',
      component: () => import('../views/CallsView.vue'),
      meta: { titleKey: 'route.calls' },
    },
    { path: '/messages', redirect: '/calls' },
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
      path: '/:pathMatch(.*)*',
      redirect: '/calls',
    },
  ],
})

/** Cập nhật tiêu đề tab khi route hoặc ngôn ngữ giao diện đổi. */
function updatePageTitle() {
  const titleKey = router.currentRoute.value.meta.titleKey
  document.title = titleKey ? `${t(titleKey)} - SmartCall Web` : 'SmartCall Web'
}

watchEffect(updatePageTitle)

export default router
