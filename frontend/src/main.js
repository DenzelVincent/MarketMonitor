import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import MarketView from './views/MarketView.vue'
import SectorsView from './views/SectorsView.vue'
import StrategiesView from './views/StrategiesView.vue'
import CandidatesView from './views/CandidatesView.vue'
import TrackingView from './views/TrackingView.vue'
import SettingsView from './views/SettingsView.vue'

const routes = [
  { path: '/', redirect: '/market' },
  { path: '/market', name: 'market', component: MarketView, meta: { title: '市场总览' } },
  { path: '/sectors', name: 'sectors', component: SectorsView, meta: { title: '行业与概念板块' } },
  { path: '/strategies', name: 'strategies', component: StrategiesView, meta: { title: '策略管理与会话' } },
  { path: '/candidates', name: 'candidates', component: CandidatesView, meta: { title: '候选与报告' } },
  { path: '/tracking', name: 'tracking', component: TrackingView, meta: { title: '胜率统计' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '配置' } },
  { path: '/:pathMatch(.*)*', redirect: '/market' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

createApp(App).use(router).mount('#app')
