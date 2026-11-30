import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import WorkbenchLayout from '../layouts/WorkbenchLayout.vue'

// 单工作台（#47）：全站只有一个页面，历史 / 知识库 / 模型配置都收进工作台的抽屉与弹窗。
const routes: RouteRecordRaw[] = [
  {
    path: '/',
    component: WorkbenchLayout,
    children: [
      {
        path: '',
        name: 'workbench',
        component: () => import('../views/CreationView.vue'),
        meta: { title: '工作台' }
      }
    ]
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/'
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

export default router