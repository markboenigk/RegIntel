import { createRouter, createWebHistory } from 'vue-router'
import { trackPageVisit } from '../composables/useAnalytics'
import AppLayout from '../layouts/AppLayout.vue'
import LandingView from '../views/LandingView.vue'
import DashboardView from '../views/DashboardView.vue'
import LetterDetailView from '../views/LetterDetailView.vue'
import AnalyticsView from '../views/AnalyticsView.vue'
import ChatBotView from '../views/ChatBotView.vue'

const routes = [
  {
    path: '/',
    name: 'landing',
    component: LandingView
  },
  {
    path: '/app',
    component: AppLayout,
    children: [
      {
        path: '',
        name: 'dashboard',
        component: DashboardView
      },
      {
        path: '/letters/:id',
        name: 'letter-detail',
        component: LetterDetailView
      },
      {
        path: '/analytics',
        name: 'analytics',
        component: AnalyticsView
      },
      {
        path: '/chat',
        name: 'chat',
        component: ChatBotView
      }
    ]
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.afterEach((to) => {
  trackPageVisit(to.fullPath)
})

export default router
