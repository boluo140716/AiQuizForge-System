import { createRouter, createWebHistory } from 'vue-router'
import { ensureAuthReady } from '@/auth'

const routes = [
  {
    path: '/',
    name: 'Home',
    component: () => import('@/views/Home.vue'),
    meta: { requiresAuth: true },
    redirect: '/notes',
    children: [
      {
        path: 'notes',
        name: 'NoteList',
        component: () => import('@/views/NoteList.vue'),
      },
      {
        path: 'notes/new',
        name: 'NoteCreate',
        component: () => import('@/views/NoteEdit.vue'),
      },
      {
        path: 'notes/:id/edit',
        name: 'NoteEdit',
        component: () => import('@/views/NoteEdit.vue'),
      },
      {
        path: 'profile',
        name: 'Profile',
        component: () => import('@/views/Profile.vue'),
      },
      {
        path: 'learning',
        name: 'Learning',
        component: () => import('@/views/Learning.vue'),
      },
      {
        path: 'wrong-questions',
        name: 'WrongQuestions',
        component: () => import('@/views/WrongQuestions.vue'),
      },
      {
        path: 'trash',
        name: 'Trash',
        component: () => import('@/views/Trash.vue'),
      },
      {
        path: 'quiz-history',
        name: 'QuizHistory',
        component: () => import('@/views/QuizHistory.vue'),
      },
      {
        path: 'quiz/:id',
        name: 'Quiz',
        component: () => import('@/views/Quiz.vue'),
      },
      {
        path: 'quiz/:id/review',
        name: 'QuizReview',
        component: () => import('@/views/QuizReview.vue'),
      },
    ]
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/login.vue'),
    meta: { guest: true }
  },
  {
    path: '/register',
    name: 'Register',
    component: () => import('@/views/Register.vue'),
    meta: { guest: true }
  },
  {
    path: '/reset-password',
    name: 'ResetPassword',
    component: () => import('@/views/ResetPassword.vue'),
    meta: { guest: true }
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach(async (to, from, next) => {
  // 首次进入或刷新页面时用 httpOnly Cookie 恢复会话
  const loggedIn = await ensureAuthReady()
  if (to.meta.requiresAuth && !loggedIn) {
    next('/login')
  } else if (to.meta.guest && loggedIn) {
    next('/')
  } else {
    next()
  }
})

export default router
