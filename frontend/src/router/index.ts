import { createRouter, createWebHistory } from 'vue-router'
import DefaultLayout from '../layouts/DefaultLayout.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      component: DefaultLayout,
      redirect: '/dashboard',
      children: [
        {
          path: 'dashboard',
          name: 'dashboard',
          component: () => import('../views/DashboardView.vue'),
          meta: { title: '工作台' }
        },
        {
          path: 'tasks',
          name: 'tasks',
          component: () => import('../views/TaskListView.vue'),
          meta: { title: '任务中心' }
        },
        {
          path: 'tasks/:id',
          name: 'task-detail',
          component: () => import('../views/TaskDetailView.vue'),
          meta: { title: '任务详情' }
        },
        {
          path: 'comments',
          name: 'comments',
          component: () => import('../views/CommentView.vue'),
          meta: { title: '评论库' }
        },
        {
          path: 'accounts',
          name: 'accounts',
          component: () => import('../views/AccountView.vue'),
          meta: { title: '账号池' }
        }
      ]
    },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' }
  ]
})

export default router
