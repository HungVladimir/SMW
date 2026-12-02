import { createRouter, createWebHistory } from 'vue-router'

/** Chọn trang mặc định của ứng dụng khi vào đường dẫn gốc. */
const getFirstAvailableRoute = () => '/calls'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/logout', name: 'SingleIdLoggedOut', redirect: '/calls' },
    {
      path: '/callback',
      name: 'SingleIdCallback',
      component: () => import('../views/CallbackView.vue'),
      meta: { title: 'Đăng nhập Single ID' },
    },
    { path: '/login', redirect: '/calls' },
    {
      path: '/',
      redirect: getFirstAvailableRoute,
    },
    {
      path: '/calls',
      name: 'Calls',
      component: () => import('../views/CallsView.vue'),
      meta: { requiresAuth: true, title: 'Gọi điện & Danh bạ' },
    },
    { path: '/messages', redirect: '/calls' },
    {
      path: '/call-groups',
      name: 'CallGroups',
      component: () => import('../views/CallGroupsView.vue'),
      meta: { requiresAuth: true, title: 'Gọi nhóm' },
    },
    {
      path: '/history',
      name: 'History',
      component: () => import('../views/HistoryView.vue'),
      meta: { requiresAuth: true, title: 'Lịch sử gọi' },
    },
    {
      path: '/admin',
      name: 'Admin',
      component: () => import('../views/AdminView.vue'),
      meta: { title: 'Quản trị SmartCall' },
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/calls',
    },
  ],
})

/** Cập nhật tiêu đề tab theo route; App.vue đảm nhiệm khóa layout riêng tư và khởi chạy Single ID. */
function guardRouteNavigation(to) {
  if (to.meta.title) {
    document.title = `${to.meta.title} - SmartCall Web`
  }
}

router.beforeEach(guardRouteNavigation)

export default router
